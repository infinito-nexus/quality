import fcntl
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from scope import Usage, git, held


@contextmanager
def alone(folder: Path) -> Iterator[None]:
    """
    Args:
        folder: The directory output_dir() returned.

    Raises:
        Usage when another run holds it. The block keeps every other run out,
        so the files of one tree in it come from one run. The lock lies on
        the directory itself and ends with the process.
    """
    with held(folder, None) as directory:
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Usage(f"another audit writes to --out {folder}: run this one again once it ended") from None
        yield


def aimed_at(root: Path, option: str | None) -> str:
    """
    Args:
        root: The target's work tree.
        option: The --range value.

    Returns:
        The tree of the commit the range ends at, known before its start is
        resolved; empty when it names no such commit.
    """
    end = "HEAD" if option is None else option.partition("..")[2]
    if not end or end.startswith("-"):
        return ""
    try:
        return git(root, "rev-parse", "--verify", "--quiet", f"{end}^{{commit}}^{{tree}}").strip()
    except Usage:
        return ""
