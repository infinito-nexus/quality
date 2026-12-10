import hashlib
import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from quality.agent import nofollow, state

REACH = 2
Key = tuple[str, str, str, str | None]
Split = Callable[[str], list[str]]


def digest(text: str) -> str:
    return hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()


def lf_lines(text: str) -> list[str]:
    """
    Args:
        text: Content of a file read with universal newlines.

    Returns:
        Its LF lines, the lines a scanner such as MEDUSA numbers. Every other
        break str.splitlines() honours (VT, FF, FS, GS, RS, NEL, LS, PS)
        stays in its line's text, so a change among them changes the line's
        fingerprint; for text without them this equals str.splitlines().
    """
    return text.removesuffix("\n").split("\n") if text else []


def fingerprint(text: str, line: int | None, split: Split) -> tuple[str | None, str | None]:
    """
    Args:
        text: Content of the finding's file.
        line: The finding's line, or None for a file-level finding.
        split: How the finding's tool numbers lines: lf_lines or
            str.splitlines.

    Returns:
        (sha1 of the stripped line, or of the whole text without a line,
        sha1 of the stripped lines up to REACH around it or None), the
        fingerprint an accepted row names; (None, None) for a line outside
        the text.
    """
    if line is None:
        return digest(text), None
    lines = split(text)
    if not 1 <= line <= len(lines):
        return None, None
    around = lines[max(0, line - 1 - REACH) : line + REACH]
    return digest(lines[line - 1].strip()), digest("\n".join(row.strip() for row in around))


def readable(path: Path) -> str:
    """
    Returns:
        The text of path, empty for an unreadable file.
    """
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def refusal(text: str, path: str, line: int | None, sha1: str, split: Split) -> str | None:
    """
    Args:
        text: Content of the reviewed file, empty when it cannot be read.
        path: Its repository path, for the message.
        line: The reviewed line, or None.
        sha1: The sha1 an accepted row would name.
        split: How the finding's tool numbers lines, as for fingerprint().

    Returns:
        Why an acceptance of sha1 at path and line is refused: not that
        line's sha1, or, without a line, a line text recurring in the file
        or a sha1 naming neither a line nor the whole file; None when it
        fits.
    """
    if line is not None:
        return None if fingerprint(text, line, split)[0] == sha1 else f"--sha1 is not the sha1 of line {line} of {path}"
    twins = sum(digest(row.strip()) == sha1 for row in split(text))
    if twins > 1:
        return f"the line occurs {twins} times in {path}; name the reviewed one with --line"
    if twins == 0 and digest(text) != sha1:
        return f"--sha1 names no line of {path} and is not the sha1 of the whole file"
    return None


def parse(text: str, source: str) -> set[Key]:
    """
    Args:
        text: Content of an accepted-findings ledger, one JSON row per line.
        source: The ledger's name for the error message.

    Returns:
        (rule, path, sha1, context or None) of every row; ValueError naming
        source and line for a row without rule, path and sha1.
    """
    keys = set()
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            keys.add((row["rule"], row["path"], row["sha1"], row.get("context")))
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ValueError(f"{source}:{number}: want a JSON row with rule, path and sha1") from None
    return keys


def listing(root: Path) -> set[Key]:
    """
    Args:
        root: A state root holding the ledger under state.ACCEPTED.

    Returns:
        parse() of that ledger, read without following a link; a missing one
        holds none; OSError when it is unreadable.
    """
    path = root / state.ACCEPTED
    try:
        text = nofollow.read_text(root, path)
    except FileNotFoundError:
        return set()
    return parse(text, str(path))


def rows() -> set[Key]:
    """
    Returns:
        The rows of the shared ledger under the council root and of its kept
        copy under the host-only root.
    """
    return listing(state.root()) | listing(state.durable())


def accepted(keys: list[Key | None], reviewed: set[Key]) -> list[bool]:
    """
    Args:
        keys: (rule, path, sha1, context) per finding of one scan, None for
            a finding without a fingerprint.
        reviewed: The ledger's rows.

    Returns:
        A flag per key, True when a row accepts it: a row with context
        accepts that exact key, one without only while no other key of the
        scan shares its rule, path and sha1, so one row never hides a twin.
    """
    shared = Counter(key[:3] for key in keys if key is not None)
    return [
        key is not None and (key in reviewed or (shared[key[:3]] == 1 and (*key[:3], None) in reviewed))
        for key in keys
    ]
