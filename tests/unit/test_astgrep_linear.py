from pathlib import Path

import pytest
import yaml

from quality import QualityError
from quality.adapters import astgrep
from quality.snapshot import Snapshot
from quality.suppress import declaration, language_patterns, with_declaration
from tests.unit.deep.support import DATA

COMMENTS = DATA.tools["ast-grep"]["comments"]
CAP = COMMENTS["pattern_steps"]
NAMES = ["coding"]
BASH = Path(__file__).resolve().parents[2] / "rules" / "ast-grep" / "script" / "bash.yml"
RUN = 2000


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
        astgrep.stands({"metadata": {}, "text": rows[row - 1], "metaVariables": {"single": {"ABOVE": above}}}, found, "f.py", row)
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


def test_a_declared_directive_never_runs_in_the_backtracking_engine(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("re.fullmatch reached a declared spelling")

    monkeypatch.setattr(astgrep.re, "fullmatch", refuse)
    entry = language_patterns(declared("(?:a+)+"), NAMES, "python")["@positional"][-1]
    text = "# " + "a" * 40 + "!"
    match = {"text": text, "range": {"start": {"line": 0, "column": 5}}}
    assert astgrep.placed(entry, match, ["x = 1  " + text]) is False
    ok = {"text": "# aaa", "range": {"start": {"line": 0, "column": 5}}}
    assert astgrep.placed(entry, ok, ["x = 1  # aaa"]) is True


def test_a_declared_positional_spelling_without_a_linear_match_is_refused():
    with pytest.raises(QualityError, match="without a linear-time match"):
        declared("(a)\\1")
