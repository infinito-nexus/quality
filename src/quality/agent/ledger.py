import functools
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from quality.agent import nofollow, state
from quality.agent.repository import Repository, holds, identity, named_folders

REACH = 2
EDGE = " \t\r"
WINDOW = 10
Key = tuple
Entry = tuple[Key, dict]
BREAK = re.compile(r"\r\n|\r|\n")


def digest(text: str) -> str:
    return hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()


@functools.lru_cache(maxsize=4)
def split_lf(text: str) -> tuple[str, ...]:
    """
    Args:
        text: Content of a file.

    Returns:
        Its lines as lf_lines() numbers them, split once per text for the
        last few texts.
    """
    lines = BREAK.split(text) if text else []
    return tuple(lines[:-1] if lines and lines[-1] == "" else lines)


def lf_lines(text: str) -> list[str]:
    """
    Args:
        text: Content of a file.

    Returns:
        Its lines, numbered as MEDUSA and quality number them: CR, CRLF and
        LF each end a line. Every other break str.splitlines() honours (VT,
        FF, FS, GS, RS, NEL, LS, PS) stays in its line's text, so a change
        among them changes the line's fingerprint; for text without them
        this equals str.splitlines().
    """
    return list(split_lf(text))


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
    lines = split_lf(text)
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


def neighbours(text: str, line: int | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """
    Args:
        text: Content of the finding's file.
        line: The finding's LF line, or None for a file-level finding.

    Returns:
        (sha1 of each LF line before the finding without the EDGE characters
        at its ends, nearest first, sha1 of each one after it, nearest
        first), up to WINDOW lines each; two empty tuples for a line outside
        the text.
    """
    lines = split_lf(text)
    if line is None or not 1 <= line <= len(lines):
        return (), ()
    before = [digest(row.strip(EDGE)) for row in reversed(lines[max(0, line - 1 - WINDOW) : line - 1])]
    return tuple(before), tuple(digest(row.strip(EDGE)) for row in lines[line : line + WINDOW])


def inside(window: tuple[str, ...], wanted: tuple[str, ...]) -> bool:
    """
    Returns:
        Whether the hashes of wanted occur in window in that order; for an
        empty wanted, whether window is empty too, since a row records no
        neighbour on a side only where its line stood at the file's edge.
    """
    if not wanted:
        return not window
    rest = iter(window)
    return all(name in rest for name in wanted)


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


def subject(here: Repository) -> str:
    """
    Returns:
        The sha1 a scan names its repository by, which holds neither its
        address nor its folder in clear.
    """
    return digest(f"{here.roots} {here.origin}")


def parse(text: str, source: str) -> list[Entry]:
    """
    Args:
        text: Content of an accepted-findings ledger, one JSON row per line.
        source: The ledger's name for the error message.

    Returns:
        The key and the parsed row of every line, in order: (rule, path,
        sha1, context or None), extended by its before and after hashes as
        tuples when it has them.

    Raises:
        ValueError: naming source and line, for a row without rule, path and
            sha1, whose repo_id, origin or repo is not a string, or whose
            before or after is not a list of strings or comes without a
            context.
    """
    entries = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            key = (row["rule"], row["path"], row["sha1"], row.get("context"))
            hash(key)
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ValueError(f"{source}:{number}: want a JSON row with rule, path and sha1") from None
        around = recorded_neighbours(row, key[3], f"{source}:{number}")
        if not all(row.get(field) is None or isinstance(row[field], str) for field in ("repo_id", "origin", "repo")):
            raise ValueError(f"{source}:{number}: repo_id, origin and repo must be strings")
        entries.append((key + around, row))
    return entries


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


def listing(root: Path) -> list[Entry]:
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
        return []
    return parse(text, str(path))


def recorded() -> list[Entry]:
    """
    Returns:
        The rows of the shared ledger under the council root and of its kept
        copy under the host-only root, a row both hold once; those of the
        kept copy first, since they outlive the council root.
    """
    every = listing(state.durable()) + listing(state.root())
    return list({json.dumps(row, sort_keys=True): (key, row) for key, row in every}.values())


def divided(entries: list[Entry], here: Repository) -> tuple[list[Entry], list[Entry]]:
    """
    Args:
        entries: The rows of the ledger, oldest first.
        here: The scanned repository.

    Returns:
        The rows recorded for here, whichever checkout of it they were
        recorded in, and those of every other repository or of none that can
        be identified: an acceptance holds per repository.
    """
    named = named_folders([row for _key, row in entries])
    live = functools.cache(functools.partial(identity, revision="HEAD"))
    own, others = [], []
    for entry in entries:
        (own if holds(entry[1], here, named, live) else others).append(entry)
    return own, others


def rows(repo: str, revision: str) -> set[Key]:
    """
    Args:
        repo: The root of the repository being scanned.
        revision: The commit the scanned findings come from.

    Returns:
        The keys of recorded() that hold for the repository revision belongs
        to; none when it cannot be identified.
    """
    here = identity(repo, revision)
    return set() if here is None else {key for key, _row in divided(recorded(), here)[0]}


def accepted(keys: list[Key | None], reviewed: set[Key]) -> list[bool]:
    """
    Args:
        keys: (rule, path, sha1, context) per finding of one scan, extended
            by neighbours() windows (before, after); None for a finding
            without a fingerprint.
        reviewed: The ledger's rows: (rule, path, sha1, context), extended
            by the row's before and after hashes.

    Returns:
        A flag per key, True when a row accepts it: a row with the key's
        exact context, a row without context only for a file-level finding;
        while no other key of the scan shares its rule, path and sha1, also
        a row with before and after whose hashes occur in order within the
        key's windows, so inserted lines keep it accepted and an edited or
        removed neighbour brings the finding back. A twin sharing those
        neighbours, or an empty window at a file's edge, never rides on one
        row.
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
    if key[:4] in exact:
        return True
    return alone and len(key) > 4 and any(inside(key[4], before) and inside(key[5], after) for before, after in around)
