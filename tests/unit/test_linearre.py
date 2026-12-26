import itertools
import re

import pytest

from quality import QualityError, linearre
from quality.adapters import rg
from quality.suppress import DECLARATION_FILE, PATTERN_STEPS
from tests.unit.deep.support import DATA, snapshot_of

SETTINGS = next(rule for rule in DATA.rules if rule.id == "clean.tool-pragma").enforcer["dockerfile"]
CAP = SETTINGS[PATTERN_STEPS]
WORK = SETTINGS[rg.PRAGMA_WORK]
WHERE = "enforcer of clean.tool-pragma"
BACKTRACKING = "(a|a)+$"
PATTERNS = [
    r"noqa:\s*[A-Z]+\d+(?:,\s*[A-Z]+\d+)*",
    BACKTRACKING,
    r"^# @pragma",
    r"\bfoo\b",
    r"(?i)NOQA",
    r"(?i)a(?-i:b)",
    r"a{2,3}b?",
    r"x*?y",
    r"[^a-c]+$",
    r"(?s)a.b",
    r"\Aab\Z",
    r"(ab|a)(bc|c)?$",
    r"(a*)*b",
    r"",
    r"(?m)^b",
]
TEXTS = ["", "a", "ab", "abc", "aab", "a\nb", "foo bar", "xfoo", "NoQa: E501, W1", "noqa:E1,F2", "# @pragma aaaa!", "xxy", "aB", "ab\n"]


@pytest.mark.parametrize(("pattern", "text"), list(itertools.product(PATTERNS, TEXTS)))
def test_the_linear_search_finds_what_re_search_finds(pattern, text):
    found = linearre.Automaton((pattern,), CAP, WORK).matches(text)
    assert found == (frozenset({0}) if re.search(pattern, text) else frozenset())


def declared(root, pattern: str):
    return snapshot_of(root, {"Dockerfile": "FROM scratch\n", DECLARATION_FILE: f"pragmas_allowed: ['{pattern}']\n"})


def test_an_allowed_pragma_past_the_configured_cap_is_refused(tmp_path):
    at_cap, past_cap = "a" * CAP, "a" * (CAP + 1)
    assert rg.allowed_pragmas(SETTINGS, declared(tmp_path / "at", at_cap), WHERE) == [(at_cap, CAP)]
    with pytest.raises(QualityError, match=f"expands to more than {CAP} steps"):
        rg.allowed_pragmas(SETTINGS, declared(tmp_path / "past", past_cap), WHERE)


def test_declared_pragmas_without_a_cap_name_the_missing_key(tmp_path):
    with pytest.raises(QualityError, match=f"{WHERE} is missing key 'pattern_steps'"):
        rg.allowed_pragmas({"declared_pragmas": True}, declared(tmp_path, "noqa"), WHERE)


@pytest.mark.parametrize("pattern", ["(?:a{2000}){0}", "(?:a{2000}){0}?b", "(?:(?:a{2000}){0}){0}"])
def test_a_body_repeated_zero_times_counts_against_the_cap(pattern):
    with pytest.raises(linearre.Unsupported, match=f"expands to more than {CAP} steps"):
        linearre.program(pattern, CAP)


class Counted:
    def __init__(self, pattern: re.Pattern, calls: list):
        self.pattern = pattern
        self.calls = calls

    def match(self, text: str, index: int):
        self.calls.append(index)
        return self.pattern.match(text, index)


def excuse_tests(root, monkeypatch, count: int) -> int:
    """
    Args:
        root: Folder the snapshot is written to.
        monkeypatch: Fixture counting every character and anchor test.
        count: Characters the crafted pragma comment repeats.

    Returns:
        The character and anchor tests excused() runs on that comment
        under the declared BACKTRACKING regex.
    """
    calls = []
    real = linearre.single
    monkeypatch.setattr(linearre, "single", lambda *args: Counted(real(*args), calls))
    linearre.program.cache_clear()
    files = {"Dockerfile": f"FROM scratch\n# @pragma {'a' * count}!\n", DECLARATION_FILE: f"pragmas_allowed: ['{BACKTRACKING}']\n"}
    snapshot = snapshot_of(root / str(count), files)
    allowed = rg.pragma_automaton(SETTINGS, snapshot, WHERE)
    assert rg.excused(allowed, snapshot, "Dockerfile", 2) is False
    linearre.program.cache_clear()
    return len(calls)


def test_a_backtracking_allowed_pragma_costs_tests_linear_in_the_comment(tmp_path, monkeypatch):
    short, long = excuse_tests(tmp_path, monkeypatch, 40), excuse_tests(tmp_path, monkeypatch, 80)
    assert long <= 2 * short
    assert short <= 10 * (len("# @pragma ") + 40 + 2)


class Reads(bytes):
    work = 0

    def __getitem__(self, index):
        if isinstance(index, slice):
            Reads.work += len(super().__getitem__(index))
        return super().__getitem__(index)

    def count(self, sub, *span):
        Reads.work += len(self[slice(*span, None)]) if span else len(self)
        return super().count(sub, *span)


def test_match_rows_reads_a_line_of_many_matches_once(monkeypatch):
    size = 400
    line = ("x" * 5 + "\n") * 3 + "-" * size
    monkeypatch.setattr(rg, "reported_bytes", lambda field: Reads(field["text"].encode()))
    data = {"lines": {"text": line}, "line_number": 7, "submatches": [{"start": start} for start in range(len(line) - size, len(line))]}
    Reads.work = 0
    assert rg.match_rows(data) == [10]
    assert Reads.work <= 4 * len(line)


def test_match_rows_names_each_line_a_match_starts_on():
    data = {"lines": {"text": "a\nbb\nc"}, "line_number": 3, "submatches": [{"start": 5}, {"start": 0}, {"start": 3}]}
    assert rg.match_rows(data) == [3, 4, 5]
    assert rg.match_rows({"lines": {"text": "a"}, "line_number": 3, "submatches": []}) == [3]


def test_the_steps_of_the_allowed_pragmas_are_counted_over_the_comments_of_a_run(tmp_path):
    never_twice_the_same = "a[ab]{450}c"
    rows = [f"# @pragma {3 ** (300 + number):b}".replace("0", "a").replace("1", "b") for number in range(100)]
    files = {"Dockerfile": "\n".join(rows), DECLARATION_FILE: f"pragmas_allowed: ['{never_twice_the_same}']\n"}
    snapshot = snapshot_of(tmp_path, files)
    allowed = rg.pragma_automaton(SETTINGS, snapshot, WHERE)
    assert rg.excused(allowed, snapshot, "Dockerfile", 1) is False
    with pytest.raises(QualityError, match="exceed pragma_work"):
        for row in range(1, len(rows) + 1):
            rg.excused(rg.pragma_automaton(SETTINGS, snapshot, WHERE), snapshot, "Dockerfile", row)


def test_allowed_pragmas_that_alone_expand_past_the_work_are_refused(tmp_path):
    many = [f"a{{{CAP // 3}}}{number}" for number in range(4)]
    snapshot = snapshot_of(tmp_path, {"Dockerfile": "FROM scratch\n", DECLARATION_FILE: f"pragmas_allowed: {many}\n"})
    with pytest.raises(QualityError, match="exceed pragma_work"):
        rg.pragma_automaton({**SETTINGS, rg.PRAGMA_WORK: CAP}, snapshot, WHERE)
