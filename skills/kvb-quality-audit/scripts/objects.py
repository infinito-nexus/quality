import hashlib
import tempfile
from pathlib import Path
from typing import IO

from scope import Usage, audit_env, git

from quality.agent.diff import DiffError, streamed

HASHES = {40: "sha1", 64: "sha256"}
HEADER_FIELDS = 3
READ_AT_ONCE = 1 << 20


def digested(printed: IO[bytes], name: str) -> str:
    """
    Args:
        printed: What `git cat-file --batch` prints, at the header of an object.
        name: The id asked for.

    Returns:
        The id the kind and the bytes of that object make, read in parts of
        READ_AT_ONCE.

    Raises:
        Usage: git printed no such object, or stopped before its end.
    """
    header = printed.readline().split()
    if len(header) != HEADER_FIELDS:
        raise Usage(f"git reads no object {name}: audit a fresh clone")
    _, kind, size = header
    digest = hashlib.new(HASHES[len(name)], b"%s %s\0" % (kind, size), usedforsecurity=False)
    left = int(size)
    while left:
        data = printed.read(min(left, READ_AT_ONCE))
        if not data:
            raise Usage(f"git stopped inside the object {name}: audit a fresh clone")
        digest.update(data)
        left -= len(data)
    printed.read(1)
    return digest.hexdigest()


def genuine(root: Path, ends: list[str]) -> None:
    """
    Args:
        root: The repository.
        ends: The commit and tree ids the audit reads.

    Raises:
        Usage: An object below them holds other bytes than its id stands
            for. git does not compare every object it reads, so a repository
            that came with its git directory could show the audit other
            files than a clone of the commit holds.
    """
    listed = git(root, "rev-list", "--objects", "--no-object-names", "--no-walk", *ends)
    with tempfile.TemporaryFile() as names:
        names.write(listed.encode())
        names.seek(0)
        try:
            with streamed(root, ("cat-file", "--batch"), audit_env(), names) as printed:
                for name in listed.split():
                    if digested(printed, name) != name:
                        raise Usage(f"the object {name} holds other bytes than its id stands for: audit a fresh clone")
        except DiffError as error:
            raise Usage(str(error)) from None
