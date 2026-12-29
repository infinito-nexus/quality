import re

from quality.adapters.builtfiles import reads_built
from quality.adapters.builthooks import built_groups, within
from quality.adapters.textfacts import CANDIDATE, FACT, proven
from quality.adapters.textpaths import Spelling
from quality.gate import code_hit

SUPPRESSION = re.compile(rb"ast-grep-ignore")
NEUTRAL = b"ast_grep_ignore"
SHEBANG = re.compile(rb"\A#!(?!\[)[^\r\n]*")


def prepared(data: bytes) -> bytes:
    return SUPPRESSION.sub(NEUTRAL, SHEBANG.sub(b"", data, count=1)).replace(b"\r\n", b"\n")


def over_built(match: dict, snapshot, path: str) -> bool:
    """
    Args:
        match: A JavaScript or TypeScript test that only looks for a text.
        snapshot: Snapshot holding the file.
        path: The file.

    Returns:
        True where the test reads what its build made: reads_built(), or a
        hook of its group builds. The groups of a file are found once.
    """
    if path not in snapshot.built_cache:
        snapshot.built_cache[path] = built_groups(prepared(snapshot.data(path)).decode("latin-1"))
    if within(snapshot.built_cache[path], match["range"]["byteOffset"]["start"]):
        return True
    return reads_built(match["text"], path, snapshot)


def suspected(rule, path: str, facts: dict, snapshot, hits: list) -> list:
    """
    Args:
        rule: The catalogue rule the facts belong to.
        path: The file they come from.
        facts: Name of each fact to its matches.
        snapshot: Snapshot, whose `suspects` take the lines of the candidate
            tests without a finding.
        hits: The findings of the first run.

    Returns:
        No finding yet, a second run over the file decides.
    """
    rows = {found.row for found in facts[CANDIDATE]}
    snapshot.suspects[path] = rows - {hit.line for hit in hits if (hit.path, hit.rule.id) == (path, rule.id)}
    return []


def proven_hits(rule, path: str, facts: dict, snapshot, _hits: list) -> list:
    """
    Args:
        rule: The catalogue rule the facts belong to.
        path: The file they come from.
        facts: Name of each fact to its matches.
        snapshot: Snapshot, whose `suspects` hold the lines to decide.
        _hits: The other findings of the run.

    Returns:
        One finding per line of a test the facts prove.
    """
    rows = {found.row for found in proven(facts, Spelling(path, prepared(snapshot.data(path)), snapshot.files))} & snapshot.suspects[path]
    return [code_hit(rule, path, row, f"{rule.id}{FACT}{CANDIDATE}", snapshot) for row in sorted(rows)]
