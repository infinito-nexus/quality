from pathlib import Path

import pytest
import yaml

from quality import QualityError
from quality.adapters import astgrep
from quality.directives import Directives
from quality.snapshot import Snapshot
from quality.suppress import declaration, language_patterns, with_declaration
from tests.unit.deep.support import DATA

COMMENTS = DATA.tools["ast-grep"]["comments"]
CAP = COMMENTS["pattern_steps"]
NAMES = ["coding"]
BASH = Path(__file__).resolve().parents[2] / "rules" / "ast-grep" / "script" / "bash.yml"
RUN = 2000
NO_DIRECTIVES = Directives([], COMMENTS)


class Reads(list):
    reads = 0

    def __getitem__(self, index):
        Reads.reads += 1
        return super().__getitem__(index)


class Counted(Snapshot):
    def lines(self, path):
        return self.rows


class Text(str):
    work = 0

    def __getitem__(self, key):
        Text.work += len(self)
        return str.__getitem__(self, key)

    def count(self, sub, start, end):
        Text.work += end - start
        return str.count(self, sub, start, end)


def followed(rows: list, row: int, above: dict) -> dict:
    start = {"line": row - 1, "column": 0}
    return {"metadata": {}, "text": rows[row - 1], "range": {"start": start}, "metaVariables": {"single": {"ABOVE": above}}}


def snapshot_of(rows):
    found = Counted(None, {}, [], set(), None, set(), {}, None, {})
    found.rows = Reads(rows)
    return found


def test_a_run_of_comments_under_one_opener_reads_each_line_a_bounded_number_of_times():
    rows = ["# Exception: opener"] + ["# x"] * (RUN - 1)
    above = {"range": {"start": {"line": 0, "column": 0}, "end": {"line": 0, "column": len(rows[0])}}}
    found = snapshot_of(rows)
    Reads.reads = 0
    standing = [
        astgrep.stands(followed(rows, row, above), NO_DIRECTIVES, found, "f.py", row)
        for row in range(2, RUN + 1)
    ]
    assert not any(standing)
    assert Reads.reads <= 4 * RUN


def test_a_blank_line_between_opener_and_match_still_breaks_the_run():
    rows = ["# Exception: opener", "# x", "", "# y"]
    above = {"range": {"start": {"line": 0, "column": 0}, "end": {"line": 0, "column": 19}}}
    found = snapshot_of(rows)
    assert not astgrep.broken(found, "f.py", above, 2)
    assert astgrep.broken(found, "f.py", above, 4)


def test_reported_rows_count_newlines_once_over_the_text():
    text = Text("x\n" * RUN)
    Text.work = 0
    assert astgrep.pattern_rows(text, "x", 10) == list(range(10, 10 + RUN))
    assert Text.work <= 4 * len(text)


def test_the_default_value_rows_pattern_reports_each_empty_default_once():
    rule = next(
        document
        for document in yaml.safe_load_all(BASH.read_text(encoding="utf-8"))
        if document and document.get("id") == "clean.default-value/embedded"
    )
    text = "echo ${A:-x}\necho ${B:- }\necho ${C:-  \"\" }\necho ${D:-" + " " * 50 + "x\n"
    assert astgrep.pattern_rows(text, rule["metadata"]["rows"], 1) == [1, 4]


def declared(spelling: str) -> dict:
    found = declaration(f"directives:\n  - position: trailing\n    spellings: ['{spelling}']\n".encode(), {"python"}, CAP)
    return with_declaration(COMMENTS, found)


def python_directives(comments: dict) -> Directives:
    return Directives(language_patterns(comments, NAMES, "python")["@positional"], comments)


def standing(directives: Directives, row: str, column: int) -> bool:
    match = {"metadata": {"positional": True}, "text": row[column:], "range": {"start": {"line": 9, "column": column}}}
    return astgrep.stands(match, directives, snapshot_of([""] * 9 + [row] + [""] * 9), "f.py", 10)


@pytest.mark.parametrize(
    ("spelling", "comment", "finding"),
    [("(?:a+)+", "# " + "a" * 40 + "!", True), ("(?:a+)+", "# aaa", False), ("b", "# type: x" + " " * 5000 + "y", True), ("b", "# type: x", False)],
)
def test_no_positional_directive_runs_in_the_backtracking_engine(monkeypatch, spelling, comment, finding):
    def refuse(*_args, **_kwargs):
        raise AssertionError("re.fullmatch reached a directive spelling")

    monkeypatch.setattr(astgrep.re, "fullmatch", refuse)
    assert standing(python_directives(declared(spelling)), "x = 1  " + comment, 7) is finding


def test_a_trailing_directive_on_a_line_of_its_own_stays_a_finding():
    directives = python_directives(COMMENTS)
    assert standing(directives, "   # type: x", 3)
    assert not standing(directives, "a  # type: x", 3)


def test_a_declared_positional_spelling_without_a_linear_match_is_refused():
    with pytest.raises(QualityError, match="without a linear-time match"):
        declared("(a)\\1")
