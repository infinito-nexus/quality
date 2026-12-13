import hashlib
import json
from collections import Counter
from pathlib import Path

from quality.agent import nofollow, state

REACH = 2
WINDOW = 10
Key = tuple


def digest(text: str) -> str:
    return hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()


def fingerprint(text: str, line: int | None) -> tuple[str | None, str | None]:
    """
    Args:
        text: Content of the finding's file.
        line: The finding's line, or None for a file-level finding.

    Returns:
        (sha1 of the stripped line, or of the whole text without a line,
        sha1 of the stripped lines up to REACH around it or None), the
        fingerprint an accepted row names; (None, None) for a line outside
        the text.
    """
    if line is None:
        return digest(text), None
    lines = text.splitlines()
    if not 1 <= line <= len(lines):
        return None, None
    around = lines[max(0, line - 1 - REACH) : line + REACH]
    return digest(lines[line - 1].strip()), digest("\n".join(row.strip() for row in around))


def neighbours(text: str, line: int | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """
    Args:
        text: Content of the finding's file.
        line: The finding's line, or None for a file-level finding.

    Returns:
        (sha1 of each stripped line before the finding, nearest first, sha1
        of each one after it, nearest first), up to WINDOW lines each; two
        empty tuples for a line outside the text.
    """
    lines = text.splitlines()
    if line is None or not 1 <= line <= len(lines):
        return (), ()
    before = [digest(row.strip()) for row in reversed(lines[max(0, line - 1 - WINDOW) : line - 1])]
    return tuple(before), tuple(digest(row.strip()) for row in lines[line : line + WINDOW])


def inside(window: tuple[str, ...], wanted: tuple[str, ...]) -> bool:
    """
    Returns:
        Whether the hashes of wanted occur in window in that order.
    """
    rest = iter(window)
    return all(name in rest for name in wanted)


def readable(path: Path) -> str:
    """
    Returns:
        The text of path, empty for an unreadable file.
    """
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def refusal(text: str, path: str, line: int | None, sha1: str) -> str | None:
    """
    Args:
        text: Content of the reviewed file, empty when it cannot be read.
        path: Its repository path, for the message.
        line: The reviewed line, or None.
        sha1: The sha1 an accepted row would name.

    Returns:
        Why an acceptance of sha1 at path and line is refused: not that
        line's sha1, or, without a line, a line text recurring in the file
        or a sha1 naming neither a line nor the whole file; None when it
        fits.
    """
    if line is not None:
        return None if fingerprint(text, line)[0] == sha1 else f"--sha1 is not the sha1 of line {line} of {path}"
    twins = sum(digest(row.strip()) == sha1 for row in text.splitlines())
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
        (rule, path, sha1, context or None) of every row, extended by its
        before and after hashes as tuples when it has them.

    Raises:
        ValueError: naming source and line, for a row without rule, path and
            sha1, or whose before or after is not a list of strings or
            comes without a context.
    """
    keys = set()
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            key = (row["rule"], row["path"], row["sha1"], row.get("context"))
            hash(key)
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ValueError(f"{source}:{number}: want a JSON row with rule, path and sha1") from None
        keys.add(key + recorded_neighbours(row, key[3], f"{source}:{number}"))
    return keys


def recorded_neighbours(row: dict, context: str | None, where: str) -> tuple:
    """
    Args:
        row: One parsed ledger row.
        context: The row's context, None without one.
        where: source:line for the error message.

    Returns:
        (before, after) as tuples of hashes, or () for a row without both.

    Raises:
        ValueError: naming where, for a before or after that is not a list
            of strings or comes without a context.
    """
    around = [row.get("before"), row.get("after")]
    if around == [None, None]:
        return ()
    if context is None or not all(isinstance(names, list) and all(isinstance(name, str) for name in names) for names in around):
        raise ValueError(f"{where}: before and after must be lists of strings beside a context")
    return tuple(tuple(names) for names in around)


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
        keys: (rule, path, sha1, context) per finding of one scan, extended
            by neighbours() windows (before, after); None for a finding
            without a fingerprint.
        reviewed: The ledger's rows: (rule, path, sha1, context), extended
            by the row's before and after hashes.

    Returns:
        A flag per key, True when a row accepts it: any row with the key's
        exact context; while no other key of the scan shares its rule, path
        and sha1, also a row without context, or a row with before and
        after whose hashes occur in order within the key's windows, so
        inserted lines keep it accepted and an edited or removed neighbour
        brings the finding back. A twin sharing those neighbours, or an
        empty window at a file's edge, never rides on one row.
    """
    shared = Counter(key[:3] for key in keys if key is not None)
    exact = {row[:4] for row in reviewed}
    around: dict[tuple, list[tuple]] = {}
    for row in reviewed:
        if len(row) > 4:
            around.setdefault(row[:3], []).append(row[4:])
    return [key is not None and match(key, exact, shared[key[:3]] == 1, around.get(key[:3], [])) for key in keys]


def match(key: Key, exact: set[Key], alone: bool, around: list[tuple]) -> bool:
    """
    Args:
        key: One finding's key, as accepted() takes it.
        exact: (rule, path, sha1, context) of every row.
        alone: Whether no other key of the scan shares the key's rule, path
            and sha1.
        around: (before, after) of every row with the key's rule, path and
            sha1 that records its neighbours.

    Returns:
        Whether a row accepts the key, by the rules of accepted().
    """
    if key[:4] in exact or (alone and (*key[:3], None) in exact):
        return True
    return alone and len(key) > 4 and any(inside(key[4], before) and inside(key[5], after) for before, after in around)
