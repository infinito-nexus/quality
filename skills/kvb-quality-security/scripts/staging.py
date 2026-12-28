#!/usr/bin/env kvb-quality-python
from __future__ import annotations

import hashlib
import itertools
import os
import re
import shutil
import stat
import sys
from pathlib import Path, PurePosixPath
from typing import NamedTuple, NoReturn

from confine import FULL, configures
from rulebook import Rules, file_dropped, path_dropped, taken

from quality import QualityError
from quality.agent import diff
from quality.snapshot import safe_path

SKIPPED = (".mjs", ".cjs")
ALIAS = ".js"
NAME_MAX = 255
NEUTRAL = "kvb-scan"
FLAGGED = re.compile(rb"[a-zS] ")
BATCH = 1000
OWN = 0o600


class Copied(NamedTuple):
    """
    Attributes:
        names: the tree path of every copied file to its repository path.
        unread: the changed regular files that could not be read.
        unfollowed: the changed links, submodules and nested repositories.
    """

    names: dict
    unread: list
    unfollowed: list


def fail(message: str) -> NoReturn:
    print(f"security: {message}", file=sys.stderr)
    sys.exit(2)


def git(repo: Path, *args: str) -> str:
    try:
        return diff.isolated_git(repo, *args)
    except diff.DiffError as failure:
        fail(str(failure))


def toplevel(folder: Path) -> Path:
    """Returns:
        the top level of the git work tree that holds folder; exit 2 when
        it lies in none or the repository names another one.
    """
    try:
        return diff.toplevel(folder, diff.isolated_git(folder, "rev-parse", "--show-toplevel"))
    except diff.DiffError as failure:
        fail(str(failure))


def read(repo: Path, args: tuple, index: Path | None) -> list[bytes]:
    """Returns:
        the names git prints for args, separated by NUL, with index in place
        of the repository's own index unless it is None.
    """
    try:
        printed = diff.isolated(repo, args, {"GIT_INDEX_FILE": str(index)} if index else {})
    except diff.DiffError as failure:
        fail(str(failure))
    return [name for name in printed.split(b"\0") if name]


def digest(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def missing(root: Path, name: bytes) -> bool:
    """Returns:
        whether root holds no file at name itself: nothing, a folder or
        what lies behind a link; a folder nobody may enter hides what it
        holds and does not count.
    """
    top, (folder, _) = os.path.realpath(os.fsencode(root)), os.path.split(name)
    if folder and os.path.realpath(os.path.join(top, folder)) != os.path.join(top, folder):
        return True
    try:
        return stat.S_ISDIR(os.lstat(os.path.join(top, name)).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False


def unflagged(root: Path, scratch: Path) -> Path | None:
    """
    Args:
        root: the top level of the repository.
        scratch: a file to write that is not there.

    Returns:
        scratch, a copy of the repository's index without the flags that keep
        git from looking at a file on disk, None when it has no such flag.
    """
    entries = read(root, ("ls-files", "-v", "-z"), None)
    flagged = [FLAGGED.sub(b"", entry, count=1) for entry in entries if FLAGGED.match(entry)]
    if not flagged:
        return None
    shutil.copyfile(root / git(root, "rev-parse", "--git-path", "index").removesuffix("\n"), scratch)
    names = [os.fsdecode(name) for name in flagged if not missing(root, name)]
    for start in range(0, len(names), BATCH):
        for flag in ("--no-assume-unchanged", "--no-skip-worktree"):
            read(root, ("update-index", flag, "--", *names[start:start + BATCH]), scratch)
    return scratch


def changed(root: Path, base: str, scratch: Path) -> list[str]:
    """
    Args:
        root: the top level of the repository.
        base: the ref the change starts from.
        scratch: a file to write that is not there.

    Returns:
        the paths the work tree holds other than base does, untracked ones
        included and deleted ones left out. A flag of the index hides none,
        nor does an index that no longer holds a file still on disk. A path
        safe_path() refuses, as one with a `..` part, stops the scan.
    """
    compare = ("diff", "--no-renames", "-z", "--name-only")
    listed = read(root, ("ls-files", "-z", "--others", "--exclude-standard"), None)
    for index in {None, unflagged(root, scratch)}:
        listed += read(root, (*compare, "--diff-filter=d", base, "--"), index)
    gone = read(root, (*compare, "--diff-filter=D", base, "--"), None)
    listed += [name for name in gone if not missing(root, name)]
    try:
        names = sorted({diff.named(name) for name in listed})
        for name in names:
            safe_path(name.removesuffix("/"))
        return names
    except (diff.DiffError, QualityError) as failure:
        fail(str(failure))


def alias(name: str, occupied: set[str]) -> str:
    """Returns:
        the tree path of name, whose suffix medusa skips: its file name with
        ALIAS appended, again while occupied holds that path, or the sha1 of
        name treated the same way when that file name would pass NAME_MAX bytes.
    """
    folder = Path(name).parent
    for stem in (Path(name).name, digest(name)):
        scratch = stem + ALIAS
        while (folder / scratch).as_posix() in occupied:
            scratch += ALIAS
        if len(os.fsencode(scratch)) <= NAME_MAX:
            break
    return (folder / scratch).as_posix()


def followed(source: Path, top: Path) -> bool:
    """
    Args:
        source: a path git lists as changed.
        top: the resolved top level of the repository.

    Returns:
        whether source is a file of the repository itself, not a link, a
        folder git keeps as a submodule or lists as a nested repository, or
        anything behind a linked folder that leads out of top.

    Raises:
        OSError: source is not on disk or cannot be looked at.
    """
    mode = source.lstat().st_mode
    return not stat.S_ISLNK(mode) and not stat.S_ISDIR(mode) and source.resolve().is_relative_to(top)


def taken_over(source: Path, target: Path) -> None:
    """Raises:
        OSError: source is no regular file or cannot be read, or target is
            the copy of another file.
    """
    if not source.is_file():
        raise OSError(f"{source} is no regular file")
    if target.exists():
        raise OSError(f"{target} is taken, as by a name of other case")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        target.chmod(target.stat().st_mode | OWN)
    except OSError:
        target.unlink(missing_ok=True)
        raise


def copy(root: Path, paths: list[str], tree: Path) -> Copied:
    """
    Args:
        root: the top level of the repository.
        paths: changed() of it.
        tree: the folder the files are copied to.

    Returns:
        which of paths is copied, and which one is not and why.

    Raises:
        OSError: the file system of tree is full.
    """
    copied = Copied({}, [], [])
    top = root.resolve()
    occupied = set(paths) | {parent.as_posix() for name in paths for parent in Path(name).parents}
    for name in paths:
        scratch = name
        if Path(name).suffix.lower() in SKIPPED:
            scratch = alias(name, occupied)
        try:
            if not followed(root / name, top):
                copied.unfollowed.append(name.rstrip("/"))
                continue
            taken_over(root / name, tree / scratch)
        except OSError as error:
            if error.errno in FULL:
                raise
            copied.unread.append(name)
            continue
        occupied.add(scratch)
        copied.names[scratch] = name
    return copied


def located(name: str, tree: Path) -> str:
    path = Path(name)
    if not path.is_absolute():
        path = tree / path if (tree / path).exists() else tree.parent / path
    try:
        return path.resolve().relative_to(tree.resolve()).as_posix()
    except ValueError:
        return name


def apart(names: dict[str, str]) -> str:
    """
    Args:
        names: the tree path of every copied file to its repository path.

    Returns:
        NEUTRAL, with a number behind it while a path of the change starts
        with that folder, in any case.
    """
    tops = {PurePosixPath(path).parts[0].casefold() for path in (*names, *names.values())}
    return next(top for top in itertools.chain([NEUTRAL], (f"{NEUTRAL}-{number}" for number in itertools.count(1))) if top not in tops)


def place(scratch: str, name: str, top: str, found: Rules) -> str | None:
    """
    Args:
        scratch: the tree path copy() gave a file.
        name: its repository path.
        top: the folder apart() finds.
        found: medusa's rules.

    Returns:
        the tree path it is scanned at: for a file a path exclusion drops
        <top>/<sha1 of name>/<its name>, or <top>/<that sha1><its suffix>
        where medusa takes up only that; for one a linter reads as its
        configuration that second path, None when medusa does not take it up
        there; for every other file, as one a file pattern drops, scratch.
    """
    path = PurePosixPath(scratch)
    setting, dropped = configures(scratch), file_dropped(path, found)
    if dropped or not setting and not path_dropped(scratch, found):
        return None if setting else scratch
    key = digest(name)
    candidates = (f"{top}/{key}/{path.name}", f"{top}/{key}{path.suffix}")[setting:]
    return next((candidate for candidate in candidates if taken(candidate, found)), None if setting else scratch)


def relocated(names: dict[str, str], tree: Path, found: Rules) -> tuple[dict[str, str], int]:
    """
    Args:
        names: the names of copy(), tree path to repository path.
        tree: the temporary tree medusa scans.
        found: medusa's rules.

    Returns:
        names after each file moved in tree to its place(), without those
        that have none and left it, and the count of these.
    """
    moved, withdrawn, top = {}, 0, apart(names)
    for scratch, name in names.items():
        target = place(scratch, name, top, found)
        if target is None:
            (tree / scratch).unlink()
            withdrawn += 1
            continue
        if target != scratch:
            (tree / target).parent.mkdir(parents=True, exist_ok=True)
            (tree / scratch).rename(tree / target)
        moved[target] = name
    return moved, withdrawn


def sized(tree: Path) -> dict[str, tuple[int, int, int]]:
    """Returns:
        of every file in the tree by its tree path: its bytes, its LF bytes
        plus one as medusa's `lines_scanned` counts them, and its lines with
        CR, CRLF and LF as breaks, as medusa's scanners read them in text mode.
    """
    sizes = {}
    for path in sorted(p for p in tree.rglob("*") if p.is_file()):
        data = path.read_bytes()
        breaks = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n").count(b"\n")
        sizes[path.relative_to(tree).as_posix()] = (len(data), data.count(b"\n") + 1, breaks + 1)
    return sizes


def oversized(sizes: dict[str, tuple[int, int, int]], found: Rules) -> str | None:
    """Returns:
        the first file over medusa's file or line limit with the limit it breaks, else None.
    """
    for name, (size, _, lines) in sizes.items():
        if size > found.file_limit:
            return f"{name} has {size} bytes, over medusa's {found.file_limit} byte file limit"
        if lines > found.line_limit:
            return f"{name} has {lines} lines, over medusa's {found.line_limit} line regex limit"
    return None
