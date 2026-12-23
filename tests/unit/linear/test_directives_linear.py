import json
from pathlib import Path

import pytest

from quality import linearre
from quality.adapters import astgrep
from quality.directives import Directives
from quality.snapshot import Snapshot
from quality.suppress import declaration, language_patterns, with_declaration
from tests.unit.deep.support import DATA, RULES
from tests.unit.test_shell_linear import CPU_FLOOR, TIMED_GROWTH_LIMIT, cpu_seconds

SIZE = 10
GROWTH_LIMIT = 8
SETTINGS = {**DATA.tools["ast-grep"], "rule_dir": str(RULES / "ast-grep")}
COMMENTS = SETTINGS["comments"]
LANGUAGES = {"python"}


class Rows(Snapshot):
    def lines(self, _path):
        return self.rows


def snapshot_of(rows: list) -> Rows:
    found = Rows(Path(), {}, [], set(), None, set(), {}, None, {})
    found.rows = rows
    return found


def declared(count: int) -> dict:
    groups = "".join(f"  - position: trailing\n    spellings: ['(?:a|b{number})+c']\n" for number in range(count))
    found = declaration(f"directives:\n{groups}".encode(), LANGUAGES, COMMENTS["pattern_steps"])
    return with_declaration(COMMENTS, found)


def directive_steps(size: int) -> int:
    comments = declared(size)
    entries = language_patterns(comments, ["coding"], "python")["@positional"]
    directives = Directives(entries, comments)
    before = directives.automaton.left
    text = "# " + "a" * size
    snapshot = snapshot_of([f"x  {text}"])
    assert not any(directives.placed(text, (0, 3), snapshot, "f.py") for _ in range(size))
    assert len(directives.placed(f"{text}c", (0, 3), snapshot, "f.py")) == size
    return before - directives.automaton.left


def compilations(monkeypatch, pattern: str) -> int:
    calls = []
    real = linearre.single
    with monkeypatch.context() as patch:
        patch.setattr(linearre, "single", lambda *args: calls.append(args) or real(*args))
        linearre.program.cache_clear()
        linearre.program(pattern, COMMENTS["pattern_steps"])
    return len(calls)


def test_directive_groups_and_comments_together_cost_less_than_eight_times_the_steps():
    assert directive_steps(4 * SIZE) < GROWTH_LIMIT * directive_steps(SIZE)


@pytest.mark.parametrize("pattern", ["a{%d}", "(?:ab){0,%d}", "(?:a|b){%d,}"])
def test_a_counted_repeat_compiles_its_item_once(monkeypatch, pattern):
    assert compilations(monkeypatch, pattern % (4 * SIZE)) == compilations(monkeypatch, pattern % SIZE)


def test_positional_groups_stay_out_of_the_rules_whose_metadata_every_match_repeats():
    def size(comments: dict) -> int:
        settings = {**SETTINGS, "comments": comments, "nocheck_names": ["coding"], "placeholders": {}}
        return len(json.dumps(astgrep.composed(RULES / "ast-grep", "python", settings)))

    assert size(declared(4 * SIZE)) == size(COMMENTS)


def test_an_opener_behind_a_long_indentation_is_read_once_for_its_comments():
    def follow(size: int) -> list:
        snapshot = snapshot_of([" " * (20 * size) + "# opener", *["# x"] * size])
        above = {"range": {"start": {"line": 0, "column": 20 * size}, "end": {"line": 0, "column": 20 * size + 8}}}
        return [astgrep.broken(snapshot, "f.py", above, row) for row in range(2, size + 2)]

    assert not any(follow(SIZE))
    small = cpu_seconds(lambda: follow(1000))
    assert cpu_seconds(lambda: follow(4000)) < max(small, CPU_FLOOR) * TIMED_GROWTH_LIMIT
