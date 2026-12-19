import os
import re

from quality import QualityError

ESCAPE = re.compile(rb"\\([0-7]{3}|.)", re.DOTALL)
ESCAPED = {
    b"a": b"\a",
    b"b": b"\b",
    b"t": b"\t",
    b"n": b"\n",
    b"v": b"\v",
    b"f": b"\f",
    b"r": b"\r",
    b'"': b'"',
    b"\\": b"\\",
}


class EveryLine:
    def __contains__(self, line: object) -> bool:
        return True


ALL_LINES = EveryLine()


def parse_added_lines(raw: bytes) -> dict:
    """
    Args:
        raw: `git diff-* -p -U0` output.

    Returns:
        Per new-side path the line numbers the patch adds. The lines a hunk
        header counts are content, never a header, and a `+++ ` line counts
        as a file header only right after a `--- ` line; the tab git appends
        to a name holding a space is dropped and a name git quotes is
        unquoted. A deleted file is left out.

    Raises:
        QualityError: A quoted name holds an escape git does not write.
    """
    added = {}
    lines = None
    previous = b""
    content = 0
    for line in raw.split(b"\n"):
        if content:
            content -= not line.startswith(b"\\")
        elif line.startswith(b"+++ ") and previous.startswith(b"--- "):
            path = new_side(line[4:].removesuffix(b"\t"))
            lines = None if path is None else added.setdefault(path, set())
        elif line.startswith(b"@@ "):
            (_, removed), (start, count) = (hunk_range(field) for field in line.split(b" ")[1:3])
            content = removed + count
            if lines is not None:
                lines.update(range(start, start + count))
        previous = line
    return added


def new_side(name: bytes) -> str | None:
    plain = unquoted(name) if name.startswith(b'"') else name
    return os.fsdecode(plain[2:]) if plain.startswith(b"b/") else None


def unquoted(name: bytes) -> bytes:
    """
    Args:
        name: A path git wrote C-quoted, quotes included.

    Returns:
        The path's bytes.

    Raises:
        QualityError: The name lacks its closing quote or holds an escape
            git does not write.
    """
    if len(name) < 2 or not name.endswith(b'"'):
        raise QualityError("git wrote a diff header with an unterminated quoted name")
    return ESCAPE.sub(escaped, name[1:-1])


def escaped(match: re.Match) -> bytes:
    code = match[1]
    if len(code) == 3 and int(code, 8) < 256:
        return bytes([int(code, 8)])
    if code not in ESCAPED:
        raise QualityError("git wrote a diff header with an unknown escape")
    return ESCAPED[code]


def hunk_range(field: bytes) -> tuple:
    start, _, count = field[1:].partition(b",")
    return int(start), int(count or b"1")  # nocheck: clean.default-value -- git omits the count of a one-line hunk
