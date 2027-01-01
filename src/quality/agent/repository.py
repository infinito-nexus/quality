from __future__ import annotations

import datetime
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote, urlsplit

from quality.agent import diff
from quality.environment import enclosing_roots

HOPS = 8
FILE_URL = "file://"
GIT_FOLDER = ".git"
GIT_LINK = "gitdir: "
WORK_TREE = "worktree "
HELPER = re.compile(r"[\w+.-]+::")
SCP = re.compile(r"(?P<host>[^:/\[]*(?:\[[^\]]*\])?):(?P<path>.*)")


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
        url: A remote's URL, `<scheme>://[<user>@]<host>[:<port>]/<path>`,
            `[<user>@]<host>:<path>` or `<helper>::` before the first form.

    Returns:
        `<host>/<path>` with the host in lower case and without a trailing
        `.git`, so each way to reach one repository names one place and no
        credential of the URL is kept.

    Raises:
        ValueError: The URL has none of these forms or no host.
    """
    url = HELPER.sub("", url, count=1) if HELPER.match(url) and "://" in url else url
    if "://" not in url:
        short = SCP.fullmatch(url)
        if short is None or HELPER.match(url):
            raise ValueError("a remote without a host")
        url = f"ssh://{short['host']}/{short['path']}"
    parts = urlsplit(url)
    if not parts.hostname:
        raise ValueError("a remote without a host")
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
        return diff.origin_git(folder, "remote", "get-url", "origin").removesuffix("\n")
    except (OSError, diff.DiffError):
        return None


def shared_folder(folder: Path) -> Path:
    """
    Returns:
        The folder every work tree of the repository at folder shares: the
        one that holds its .git, or a bare repository itself; folder for one
        git cannot read.
    """
    common = common_folder(folder)
    return common.parent if common.name == GIT_FOLDER else common


def common_folder(folder: Path) -> Path:
    """
    Returns:
        The git folder every work tree of the repository at folder shares,
        folder for one git cannot read.
    """
    try:
        named = diff.origin_git(folder, "rev-parse", "--git-common-dir").removesuffix("\n")
    except (OSError, diff.DiffError):
        named = "."
    return (folder / named).resolve()


def leads_back(tree: Path, common: Path) -> bool:
    """
    Args:
        tree: A folder the repository names as its work tree.
        common: The common_folder() of the repository.

    Returns:
        Whether the .git file of tree names a folder in common. A repository
        may name any folder, such as that of a scanner.
    """
    link = tree / GIT_FOLDER
    try:
        text = link.read_text(encoding="utf-8") if link.is_file() else ""
        named = os.path.realpath(tree / text.removeprefix(GIT_LINK).removesuffix("\n"))
    except (OSError, ValueError):
        return False
    return text.startswith(GIT_LINK) and Path(named).is_relative_to(common)


def linked_trees(folder: Path) -> list[Path]:
    """
    Returns:
        Every work tree git knows of the repository at folder that leads
        back to it, none for one git cannot read.
    """
    try:
        listed = diff.origin_git(folder, "worktree", "list", "--porcelain", "-z")
    except (OSError, diff.DiffError):
        return []
    common = common_folder(folder)
    trees = [Path(os.path.realpath(line.removeprefix(WORK_TREE))) for line in listed.split("\0") if line.startswith(WORK_TREE)]
    return [tree for tree in trees if leads_back(tree, common)]


def own_roots(folder: Path) -> list[Path]:
    """
    Returns:
        The folders that belong to the repository at folder, from which no
        program is started that examines it: folder with the work tree
        around it, what its work trees share and each other one.
    """
    return [*enclosing_roots(str(folder)), shared_folder(folder), *linked_trees(folder)]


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


def newer(here: Repository, row: dict) -> bool:
    return here.began > (written(row) or here.began)


def forked(there: Repository | None, here: Repository) -> bool:
    """
    Args:
        there: The repository now at the folder a row was recorded in.
        here: The scanned repository.

    Returns:
        Whether both share a root commit while their remotes name two
        places; False when one of them has no remote, whose origin is an
        absolute path.
    """
    if there is None or there.origin == here.origin or not shared_roots(there.roots, here.roots):
        return False
    return not there.origin.startswith("/") and not here.origin.startswith("/")


def shared_roots(first: str, second: str) -> set[str]:
    return set(first.split(",")) & set(second.split(","))


def at(there: Repository | None, here: Repository) -> bool:
    return there is not None and there.origin == here.origin


def within(roots: str, here: Repository) -> bool:
    return shared_roots(roots, here.roots) == set(roots.split(","))


def holds(row: dict, here: Repository, named: dict[str, str], live: Callable[[str | None], Repository | None]) -> bool:
    """
    Args:
        row: One row of the ledger.
        here: The scanned repository.
        named: named_folders() of the ledger.
        live: The repository now at a folder.

    Returns:
        Whether the row was recorded for here. A row with an origin names it
        together with root commits that are still among here's; one recorded
        before its repository had a remote names a folder, and follows the
        repository there to its remote. One without an origin holds() by
        followed(), and its folder is asked only where the root commits known
        for it are all among here's.
    """
    roots, origin, folder = row.get("repo_id"), row.get("origin"), row.get("repo")
    if origin is None:
        known = roots or named.get(folder)
        return (known is None or within(known, here)) and followed(row, here, named.get(folder), live(folder))
    if roots is None or not within(roots, here):
        return False
    return origin == here.origin or origin.startswith("/") and at(live(origin), here)


def followed(row: dict, here: Repository, named: str | None, there: Repository | None) -> bool:
    """
    Args:
        row: A row without an origin.
        here: The scanned repository.
        named: The root commits later rows name for the row's folder.
        there: The repository now at that folder.

    Returns:
        Whether the row belongs to here: by the root commits it names, else
        by named, else by those of there, and never when here is forked()
        from there or, for a row without root commits, began after it was
        written. In here's own checkout they may be among here's, elsewhere
        they must be all of them, since a merge also brings in the root
        commits of a repository of its own.
    """
    roots = row.get("repo_id")
    known = roots or named or (there.roots if there else None)
    if known is None or forked(there, here) or roots is None and newer(here, row):
        return False
    return known == here.roots or at(there, here) and within(known, here)
