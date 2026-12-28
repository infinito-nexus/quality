import hashlib
from collections.abc import Iterator
from pathlib import Path

from scope import Usage, git, ran

HASHES = {40: "sha1", 64: "sha256"}
READ_AT_ONCE = 1000


def stored(root: Path, names: list[str]) -> Iterator[tuple[str, bytes, bytes]]:
    """
    Args:
        root: The repository.
        names: Object ids.

    Returns:
        Each id with the kind and the bytes git reads under it.

    Raises:
        Usage: The repository lacks one, or git cannot read it.
    """
    result = ran(root, "cat-file", "--batch", input="".join(f"{name}\n" for name in names).encode())
    if result.returncode != 0:
        raise Usage(f"git cat-file --batch exited {result.returncode}: {result.stderr.decode('utf-8', 'replace').strip()}")
    place = 0
    for name in names:
        begin = result.stdout.index(b"\n", place) + 1
        _, kind, *size = result.stdout[place:begin].split()
        if not size:
            raise Usage(f"the repository lacks the object {name}")
        end = begin + int(size[0])
        yield name, kind, result.stdout[begin:end]
        place = end + 1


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
    listed = git(root, "rev-list", "--objects", "--no-object-names", "--no-walk", *ends).split()
    for first in range(0, len(listed), READ_AT_ONCE):
        for name, kind, data in stored(root, listed[first : first + READ_AT_ONCE]):
            digest = hashlib.new(HASHES[len(name)], b"%s %d\0" % (kind, len(data)), usedforsecurity=False)
            digest.update(data)
            if digest.hexdigest() != name:
                raise Usage(f"the object {name} holds other bytes than its id stands for: audit a fresh clone")
