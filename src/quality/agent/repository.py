from __future__ import annotations

import datetime
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote, urlsplit

from quality.agent import diff

HOPS = 8
FILE_URL = "file://"
GIT_FOLDER = ".git"


class Repository(NamedTuple):
    """
    Attributes:
        roots: The sorted root commit ids of its history, joined by commas.
        origin: The place that governs it, as origin_of() names it.
        began: Committer time of its oldest root commit, in epoch seconds.
    """

    roots: str
    origin: str
    began: int


def place(url: str) -> str:
    """
    Args:
        url: A remote's URL, `<scheme>://[<user>@]<host>[:<port>]/<path>` or
            `[<user>@]<host>:<path>`.

    Returns:
        `<host>/<path>` with the host in lower case and without a trailing
        `.git`, so each way to reach one repository names one place and no
        credential of the URL is kept.

    Raises:
        ValueError: The URL is malformed.
    """
    if "://" not in url:
        host, _colon, path = url.partition(":")
        url = f"ssh://{host}/{path}"
    parts = urlsplit(url)
    return f"{parts.hostname}/{parts.path.strip('/').removesuffix(GIT_FOLDER)}"


def local(url: str, base: Path) -> Path | None:
    """
    Args:
        url: A remote's URL as git reads it.
        base: The folder a relative path starts from.

    Returns:
        The path of a remote on this machine, None for one on another host.
    """
    if url.startswith(FILE_URL):
        return Path("/", unquote(url.removeprefix(FILE_URL)))
    head, colon, _rest = url.partition(":")
    return None if colon and "/" not in head else base / url


def remote(folder: Path) -> str | None:
    """
    Returns:
        The URL of the origin remote of the repository at folder, None
        without one or for a folder git cannot read.
    """
    try:
        return diff.isolated_git(folder, "remote", "get-url", "origin").removesuffix("\n")
    except (OSError, diff.DiffError):
        return None


def shared_folder(folder: Path) -> Path:
    """
    Returns:
        The folder every work tree of the repository at folder shares: the
        one that holds its .git, or a bare repository itself; folder for one
        git cannot read.
    """
    try:
        named = diff.isolated_git(folder, "rev-parse", "--git-common-dir").removesuffix("\n")
    except (OSError, diff.DiffError):
        named = "."
    common = (folder / named).resolve()
    return common.parent if common.name == GIT_FOLDER else common


def origin_of(top: Path) -> str:
    """
    Args:
        top: The top level of a work tree.

    Returns:
        The place() its origin remote names; for an origin on this machine
        that of the repository there, up to HOPS clones deep; for a
        repository without one its shared_folder(), an absolute path.

    Raises:
        ValueError: The remote's URL is malformed.
    """
    here = top
    for _hop in range(HOPS):
        url = remote(here)
        if url is None:
            break
        path = local(url, here)
        if path is None:
            return place(url)
        here = path.resolve()
    return str(shared_folder(here))


def identity(root: str | None, revision: str) -> Repository | None:
    """
    Args:
        root: A directory, or None.
        revision: The commit whose history names the repository.

    Returns:
        The git repository whose top level root is, with the root commits of
        revision's history; None for no directory, one that cannot be read,
        one that is not a repository's top level, a revision that does not
        resolve or a malformed remote.
    """
    if not isinstance(root, str):
        return None
    try:
        if not Path(root).is_dir():
            return None
        top = diff.isolated_git(Path(root), "rev-parse", "--show-toplevel").removesuffix("\n")
        if Path(top).resolve() != Path(root).resolve():
            return None
        listed = diff.isolated_git(Path(root), "rev-list", "--timestamp", "--max-parents=0", "--end-of-options", revision)
        origin = origin_of(Path(root))
    except (OSError, ValueError, diff.DiffError):
        return None
    commits = [line.split() for line in listed.splitlines()]
    if not commits:
        return None
    return Repository(",".join(sorted(name for _time, name in commits)), origin, min(int(time) for time, _name in commits))


def shallow(root: Path) -> bool:
    """
    Returns:
        Whether the repository at root is a shallow clone, whose root commits
        are the cut of its history and change once it is deepened.
    """
    return diff.isolated_git(root, "rev-parse", "--is-shallow-repository").strip() == "true"


def named_folders(rows: list[dict]) -> dict[str, str]:
    """
    Args:
        rows: The ledger's rows, oldest first.

    Returns:
        Each `repo` folder to the `repo_id` of the first row that names both.
    """
    named: dict[str, str] = {}
    for row in rows:
        folder, roots = row.get("repo"), row.get("repo_id")
        if folder is not None and roots is not None:
            named.setdefault(folder, roots)
    return named


def written(row: dict) -> float | None:
    """
    Returns:
        The row's date in epoch seconds, None for one that is no ISO date.
    """
    try:
        return datetime.datetime.fromisoformat(row["date"]).timestamp()
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def forked(there: Repository | None, here: Repository) -> bool:
    """
    Args:
        there: The repository now at the folder a row was recorded in.
        here: The scanned repository.

    Returns:
        Whether both share their root commits while their remotes name two
        places; False when one of them has no remote, whose origin is an
        absolute path.
    """
    if there is None or there.roots != here.roots or there.origin == here.origin:
        return False
    return not there.origin.startswith("/") and not here.origin.startswith("/")


def holds(row: dict, here: Repository, named: dict[str, str], live: Callable[[str | None], Repository | None]) -> bool:
    """
    Args:
        row: One row of the ledger.
        here: The scanned repository.
        named: named_folders() of the ledger.
        live: The repository now at a folder.

    Returns:
        Whether the row was recorded for here. A row with an origin names it
        together with root commits that are still among here's. An older one
        names its root commits, or through its folder those later rows name,
        and holds unless the folder's repository is forked() from here. One
        with a folder nothing names follows the repository there, unless that
        began after the row was written.
    """
    roots, origin, folder = row.get("repo_id"), row.get("origin"), row.get("repo")
    if origin is not None:
        return roots is not None and origin == here.origin and set(roots.split(",")) <= set(here.roots.split(","))
    known = named.get(folder) if roots is None else roots
    if known is not None and known != here.roots:
        return False
    there = live(folder)
    if known is None and not founded(there, here, written(row)):
        return False
    return not forked(there, here)


def founded(there: Repository | None, here: Repository, date: float | None) -> bool:
    """
    Args:
        there: The repository now at the folder of a row without repo_id.
        here: The scanned repository.
        date: When the row was written, None when unknown.

    Returns:
        Whether there is here and did not begin after date.
    """
    return there is not None and there.roots == here.roots and (date is None or there.began <= date)
