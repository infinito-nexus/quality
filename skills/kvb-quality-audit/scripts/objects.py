import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import IO

from scope import (
    ALTERNATES,
    OBJECTS,
    PRIVATE,
    STORE,
    Usage,
    audit_env,
    git,
    held,
    ran,
)

from quality.agent.diff import DiffError, quiet, streamed

PACKED = ("pack-objects", "--stdout", "--quiet", "--window=0", "--compression=1")
INDEXED = ("index-pack", "--stdin")
OPEN_FILES = Path("/proc/self/fd")
WHOLE = "--no-walk"
EARLIER = "--filter=tree:0"
MISSING = " missing"


def store(folder: Path, tree: str) -> Path:
    return folder / f"objects-{tree}"


def dropped(folder: Path, tree: str) -> None:
    """
    Args:
        folder: The output directory.
        tree: The tree of the plan.

    Raises:
        Usage: Its store is there and cannot be removed, or the output
            directory is none of the caller's any more, as held() tells.
    """
    try:
        with held(folder, None) as directory, suppress(FileNotFoundError):
            shutil.rmtree(store(folder, tree).name, dir_fd=directory)
    except OSError as error:
        raise Usage(f"{store(folder, tree)} cannot be removed ({error.strerror or error}): remove it") from None


@contextmanager
def filling(folder: Path, tree: str) -> Iterator[Path]:
    """
    Args:
        folder: The output directory.
        tree: The tree of the plan.

    Yields:
        The path of its store, which holds nothing yet.

    Raises:
        Usage: As dropped(), and the one of the block, once the store is
            gone.
    """
    dropped(folder, tree)
    try:
        yield store(folder, tree)
    except Usage:
        dropped(folder, tree)
        raise


@contextmanager
def anchored(kept: Path) -> Iterator[int]:
    """
    Args:
        kept: The object store, made in the output directory when missing.

    Yields:
        A descriptor of the store.

    Raises:
        Usage: The output directory or the store is a link or not the
            caller's, or another directory stands at the path of the store
            after the block, so the audit would read that one.
    """
    with held(kept.parent, None) as above:
        with suppress(FileExistsError):
            os.mkdir(kept.name, PRIVATE, dir_fd=above)
        with held(kept, above) as directory:
            yield directory
            if not kept.exists() or not os.path.samestat(os.fstat(directory), kept.stat()):
                raise Usage(f"{kept} was replaced while git filled it: run it again")


def below(root: Path, ends: list[str], part: str) -> str:
    """
    Args:
        root: The repository.
        ends: The commit and tree ids the audit reads.
        part: WHOLE for every object below them, EARLIER for the commits
            before them.

    Returns:
        A line with the id of each.

    Raises:
        Usage: git cannot read one, or a blob is missing.
    """
    return git(root, "rev-list", "--objects", "--no-object-names", part, *ends)


def indexing(root: Path, directory: int, packed: IO[bytes]) -> subprocess.CompletedProcess:
    """
    Args:
        root: The repository.
        directory: Descriptor of the object store.
        packed: The pack git reads.

    Returns:
        What git index-pack gives, which writes through the descriptor where
        the system names one below OPEN_FILES, so whatever stands at the path
        of the store meanwhile gets nothing.
    """
    there = OPEN_FILES / str(directory)
    place = {STORE: str(there)} if there.exists() else {}
    return quiet(root, INDEXED, audit_env() | place, stdin=packed, pass_fds=(directory,))


def genuine(root: Path, ends: list[str], kept: Path) -> None:
    """
    Args:
        root: The repository.
        ends: The commit and tree ids the audit reads.
        kept: The object store that gets every object below them and every
            earlier commit, whose first ones tell the ledger which repository
            it is, each under the id git makes of its bytes there; ran() and
            agent_git() read from it alone afterwards.

    Raises:
        Usage: An object below them holds other bytes than its id stands
            for, or one the kept objects name is not among them, or as
            anchored() tells. git does not compare every object it reads and may hold two
            copies of one, so a repository that came with its git directory
            could show the audit other files than a clone of the commit
            holds.
    """
    OBJECTS.clear()
    listed = (below(root, ends, WHOLE) + below(root, ends, EARLIER)).encode()
    source = audit_env()
    OBJECTS.update({STORE: str(kept), ALTERNATES: ""})
    with anchored(kept) as directory, tempfile.TemporaryFile() as names:
        names.write(listed)
        names.seek(0)
        try:
            with streamed(root, PACKED, source, names) as packed:
                indexed = indexing(root, directory, packed)
        except DiffError as error:
            raise Usage(f"{error}: audit a fresh clone") from None
    if indexed.returncode != 0:
        raise Usage(f"git index-pack exited {indexed.returncode}: {indexed.stderr.decode('utf-8', 'replace').strip()}")
    for row in ran(root, "cat-file", "--batch-check", input=listed).stdout.decode().splitlines():
        if row.endswith(MISSING):
            raise Usage(f"the object {row.removesuffix(MISSING)} holds other bytes than its id stands for: audit a fresh clone")
    try:
        below(root, ends, WHOLE)
    except Usage as error:
        raise Usage(f"{error}: audit a fresh clone") from None
