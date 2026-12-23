import ctypes
import fcntl
import os
from pathlib import Path

from quality import QualityError
from quality.agent.scratch import Scratch, writable

MANIFEST = "manifest.json"
UPDATE_HINT = "run `quality db update`"
AT_FDCWD = -100
RENAME_EXCHANGE = 2


def staging(root: Path) -> Scratch:
    """
    Args:
        root: Bundle directory.

    Returns:
        A folder beside it, from which one rename puts a bundle in place.
    """
    return Scratch(f".{root.name}.", root.parent)


def refuse_foreign(root: Path) -> None:
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise QualityError(f"{root} is not a directory, refusing to replace it")
    if root.is_dir() and any(root.iterdir()) and not (root / MANIFEST).is_file():
        raise QualityError(f"{root} holds no vulnerability database, refusing to replace it")


def exclusive_manifest(root: Path):
    """
    Args:
        root: Bundle directory about to be replaced.

    Returns:
        Its manifest, open and exclusively locked, still the one at root.

    Raises:
        QualityError: A running check or update holds the bundle open, or
            another update replaced it before it was locked.
    """
    handle = (root / MANIFEST).open("rb")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise QualityError(
            f"vulnerability database at {root} is in use by a running check or update: {UPDATE_HINT} when it ends"
        ) from None
    if not os.path.samestat(os.fstat(handle.fileno()), (root / MANIFEST).stat()):
        handle.close()
        raise QualityError(f"{root} was replaced during the update, keeping what is there now")
    return handle


def replace_bundle(work: Path, root: Path) -> None:
    """
    Args:
        work: The new bundle in its staging() folder, where a bundle that was
            at root ends up.
        root: Bundle directory.

    Raises:
        QualityError: A running check holds the bundle open, or what stands
            at root by now is another one, no bundle or not of this user.
    """
    refuse_foreign(root)
    try:
        if (root / MANIFEST).is_file():
            with exclusive_manifest(root):
                writable(root, None)
                exchange(work, root)
        else:
            work.rename(root)
    except OSError as error:
        raise QualityError(f"cannot replace {root}: {error.strerror}") from None


def exchange(first: Path, second: Path) -> None:
    """
    Args:
        first: A directory.
        second: A directory of the same file system. The two change places,
            in one step where the system can. Elsewhere it takes three: a
            failure puts second back, a kill leaves it beside first.
    """
    if exchanged(first, second):
        return
    spare = first.with_name("spare")
    try:
        second.rename(spare)
        first.rename(second)
    except BaseException:
        if not second.exists():
            spare.rename(second)
        raise
    spare.rename(first)


def exchanged(first: Path, second: Path) -> bool:
    """
    Args:
        first: As in exchange().
        second: As in exchange().

    Returns:
        Whether they changed places. Only Linux has the call, and not on
        every file system.
    """
    call = getattr(ctypes.CDLL(None), "renameat2", None)
    return call is not None and call(AT_FDCWD, os.fsencode(first), AT_FDCWD, os.fsencode(second), RENAME_EXCHANGE) == 0
