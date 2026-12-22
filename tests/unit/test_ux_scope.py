from pathlib import Path
from types import SimpleNamespace

import pytest

from quality.report import ux_of
from quality.ux.speech import skill_rows, speaking_rows

FIXTURES = Path(__file__).with_name("fixtures") / "ux"


@pytest.mark.parametrize(
    ("name", "kind", "rows"),
    [
        ("change/tool.py", "python", {6, 7, 13}),
        ("speech/block.py", "python", {8, 11, 12, 14}),
        ("change/hook.sh", "shell", {5}),
        ("speech/push.sh", "shell", {2, 4, 5, 6, 12, 13, 14, 15}),
        ("change/load.js", "javascript", {6}),
        ("speech/read.js", "javascript", {4, 5, 6, 7}),
        ("change/toggle.js", "javascript", set()),
    ],
)
def test_only_the_lines_that_speak_to_a_person_count(name: str, kind: str, rows: set):
    assert speaking_rows(frozenset({kind}), (FIXTURES / name).read_text(encoding="utf-8")) == rows


def test_python_that_does_not_parse_speaks_to_nobody():
    assert speaking_rows(frozenset({"python"}), "def (:\n") == set()


def test_the_front_matter_of_a_skill_speaks_and_its_body_does_not():
    assert skill_rows((FIXTURES / "change" / "skill.md").read_text(encoding="utf-8")) == {1, 2, 3, 4}
    assert skill_rows("# No front matter\n\n---\n") == set()


def weighed(path: str, ux: int | None) -> SimpleNamespace:
    return SimpleNamespace(rule=SimpleNamespace(ux=ux), path=path)


def test_ux_subtracts_the_weights_inside_the_scope_and_stops_at_zero():
    scope = frozenset({"a.html"})
    assert ux_of([], scope) == 100
    assert ux_of([weighed("a.html", 10), weighed("a.html", None), weighed("tests/b.html", 5)], scope) == 90
    assert ux_of([weighed("a.html", 40)] * 3, scope) == 0


def test_ux_has_no_value_outside_the_scope():
    assert ux_of([weighed("tests/b.html", 5)], frozenset()) is None
    assert ux_of([], None) is None
