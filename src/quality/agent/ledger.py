import hashlib
import json
from pathlib import Path

from quality.agent import nofollow, state

REACH = 2
EDGE = " \t\r"
Key = tuple[str, str, str, str | None]


def digest(text: str) -> str:
    return hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()


def lf_lines(text: str) -> list[str]:
    """
    Args:
        text: Content of a file.

    Returns:
        Its LF lines, the lines MEDUSA and quality number. Every other break
        str.splitlines() honours (VT, FF, FS, GS, RS, NEL, LS, PS) stays in
        its line's text, so a change among them changes the line's
        fingerprint; for text without them this equals str.splitlines().
    """
    return text.removesuffix("\n").split("\n") if text else []


def fingerprint(text: str, line: int | None) -> tuple[str | None, str | None]:
    """
    Args:
        text: Content of the finding's file.
        line: The finding's LF line, or None for a file-level finding.

    Returns:
        (sha1 of the line without the EDGE characters at its ends, or of the
        whole text without a line, sha1 of the lines up to REACH around it so
        trimmed or None), the fingerprint an accepted row names; (None, None)
        for a line outside the text.
    """
    if line is None:
        return digest(text), None
    lines = lf_lines(text)
    if not 1 <= line <= len(lines):
        return None, None
    around = lines[max(0, line - 1 - REACH) : line + REACH]
    return digest(lines[line - 1].strip(EDGE)), digest("\n".join(row.strip(EDGE) for row in around))


def text_of(path: Path) -> str:
    """
    Returns:
        The text of path decoded like the review's git blob: UTF-8,
        undecodable bytes replaced, every line break kept as written.

    Raises:
        OSError: path cannot be read.
    """
    return path.read_bytes().decode("utf-8", errors="replace")


def readable(path: Path) -> str:
    """
    Returns:
        text_of(path), empty for an unreadable file.
    """
    try:
        return text_of(path)
    except OSError:
        return ""


def refusal(text: str, path: str, line: int | None, sha1: str) -> str | None:
    """
    Args:
        text: Content of the reviewed file, empty when it cannot be read.
        path: Its repository path, for the message.
        line: The reviewed LF line, or None.
        sha1: The sha1 an accepted row would name.

    Returns:
        Why an acceptance of sha1 at path and line is refused: not that
        line's sha1, or, without a line, a sha1 other than the whole file's,
        since a row without a line accepts only a file-level finding; None
        when it fits.
    """
    if line is not None:
        return None if fingerprint(text, line)[0] == sha1 else f"--sha1 is not the sha1 of line {line} of {path}"
    if digest(text) == sha1:
        return None
    if any(digest(row.strip(EDGE)) == sha1 for row in lf_lines(text)):
        return f"--sha1 names a line of {path}; name it with --line, a row without one accepts only the whole file"
    return f"--sha1 names no line of {path} and is not the sha1 of the whole file"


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
        A flag per key, True when a row names that exact key: a line finding
        only through a row with its context, so an edit around the line voids
        the acceptance, and a row without context only a file-level finding.
    """
    return [key is not None and key in reviewed for key in keys]
