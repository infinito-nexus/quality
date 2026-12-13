import hashlib
import json

import pytest

from quality.agent import ledger

RULE = "clean.function-length"
TEXT = "import os\n\ndef long():\n    return 1\n\nx = 2\n"
LINE = 3
SHA = "1" * 40


def sha1(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def test_a_line_fingerprint_is_its_stripped_text_and_neighbourhood():
    lines = TEXT.splitlines()
    assert ledger.fingerprint(TEXT, LINE) == (sha1("def long():"), sha1("\n".join(row.strip() for row in lines[0:5])))


def test_a_file_fingerprint_is_the_whole_text():
    assert ledger.fingerprint(TEXT, None) == (sha1(TEXT), None)


def test_a_line_outside_the_text_has_no_fingerprint():
    assert ledger.fingerprint(TEXT, 99) == (None, None)


def test_a_row_without_context_accepts_only_a_key_without_a_twin():
    key, twin = (RULE, "a.py", SHA, "2" * 40), (RULE, "a.py", SHA, "3" * 40)
    reviewed = {(RULE, "a.py", SHA, None)}
    assert ledger.accepted([key, None], reviewed) == [True, False]
    assert ledger.accepted([key, twin], reviewed) == [False, False]
    assert ledger.accepted([key, twin], reviewed | {key}) == [True, False]


SOURCE = ["a1", "a2", "def long():", "b1", "b2"]


def listed(lines: list[str], line: int) -> tuple:
    text = "\n".join(lines) + "\n"
    return (RULE, "a.py", *ledger.fingerprint(text, line), *ledger.neighbours(text, line))


def row_of(lines: list[str], line: int) -> tuple:
    key = listed(lines, line)
    return (*key[:4], key[4][: ledger.REACH], key[5][: ledger.REACH])


def accepts(lines: list[str], line: int, reviewed: set) -> bool:
    return ledger.accepted([listed(lines, line)], reviewed) == [True]


@pytest.mark.parametrize("above", [0, 1, 8])
@pytest.mark.parametrize("below", [0, 1, 8])
def test_inserted_lines_keep_a_row_with_neighbours_accepted(above, below):
    reviewed = {row_of(SOURCE, 3)}
    shifted = SOURCE[:3] + [f"new{n}" for n in range(below)] + SOURCE[3:]
    shifted = shifted[:2] + [f"top{n}" for n in range(above)] + shifted[2:]
    assert accepts(shifted, 3 + above, reviewed)


@pytest.mark.parametrize("where", ["above", "below"])
def test_nine_inserted_lines_between_the_finding_and_a_neighbour_bring_it_back(where):
    reviewed = {row_of(SOURCE, 3)}
    new = [f"new{n}" for n in range(9)]
    shifted = SOURCE[:2] + new + SOURCE[2:] if where == "above" else SOURCE[:3] + new + SOURCE[3:]
    assert not accepts(shifted, 3 + (9 if where == "above" else 0), reviewed)


@pytest.mark.parametrize("index", [0, 1, 3, 4])
def test_an_edited_or_removed_neighbour_brings_the_finding_back(index):
    reviewed = {row_of(SOURCE, 3)}
    edited = [f"{row}!" if n == index else row for n, row in enumerate(SOURCE)]
    removed = [row for n, row in enumerate(SOURCE) if n != index]
    assert not accepts(edited, 3, reviewed)
    assert not accepts(removed, 3 - (index < 2), reviewed)


def test_a_twin_is_accepted_only_where_its_own_neighbours_match():
    other = ["c1", "c2", "def long():", "d1", "d2"]
    both = SOURCE + other
    first, second = listed(both, 3), listed(both, 8)
    assert first[2] == second[2]
    reviewed = {row_of(SOURCE, 3)}
    assert ledger.accepted([first, second], reviewed) == [True, False]
    assert ledger.accepted([first, second], reviewed | {row_of(other, 3)}) == [True, True]


@pytest.mark.parametrize(
    ("accepted", "line"),
    [(SOURCE[:3], 3), (SOURCE, 3)],
    ids=["edge-of-file", "inside-the-file"],
)
def test_a_twin_added_next_to_an_accepted_line_rides_on_no_neighbour_row(accepted, line):
    grown = accepted[:line] + [accepted[line - 1]] + accepted[line:]
    keys = [listed(grown, line), listed(grown, line + 1)]
    assert keys[0][2] == keys[1][2]
    assert ledger.accepted(keys, {row_of(accepted, line)}) == [False, False]


def test_a_row_with_neighbours_never_accepts_another_rule_or_path():
    key = listed(SOURCE, 3)
    row = row_of(SOURCE, 3)
    assert ledger.accepted([(RULE, "b.py", *key[2:])], {row}) == [False]
    assert ledger.accepted([("other.rule", *key[1:])], {row}) == [False]


def test_blank_lines_count_as_neighbours():
    blanks = ["", "", "def long():", "", "z"]
    assert ledger.neighbours("\n".join(blanks), 3) == ((sha1(""),) * 2, (sha1(""), sha1("z")))
    assert accepts(["", "x", "", "", "def long():", "", "z"], 5, {row_of(blanks, 3)})
    assert not accepts(["", "x", "y", "z", "def long():", "", "z"], 5, {row_of(blanks, 3)})


def test_neighbours_are_the_stripped_hashes_nearest_first_up_to_the_window():
    lines = [f"  l{n}  " for n in range(30)]
    before, after = ledger.neighbours("\n".join(lines), 15)
    assert before == tuple(sha1(f"l{n}") for n in range(13, 3, -1))
    assert after == tuple(sha1(f"l{n}") for n in range(15, 25))
    assert ledger.neighbours("a\nb\n", 1) == ((), (sha1("b"),))
    assert ledger.neighbours("a\nb\n", 99) == ledger.neighbours("a\nb\n", None) == ((), ())


def test_a_row_with_context_only_stays_exact_and_ignores_the_neighbours():
    key = listed(SOURCE, 3)
    exact = {key[:4]}
    shifted = listed([SOURCE[0], "new", *SOURCE[1:]], 4)
    assert ledger.accepted([key], exact) == [True]
    assert ledger.accepted([shifted], exact) == [False]


def test_parse_reads_before_and_after_when_a_row_has_them():
    plain = {"rule": RULE, "path": "a.py", "sha1": SHA}
    both = {**plain, "context": "2" * 40, "before": ["3" * 40], "after": []}
    text = "\n".join(json.dumps(row) for row in (plain, both))
    assert ledger.parse(text, "l") == {(RULE, "a.py", SHA, None), (RULE, "a.py", SHA, "2" * 40, ("3" * 40,), ())}


@pytest.mark.parametrize(
    "around",
    [
        {"before": "x", "after": []},
        {"before": [1], "after": []},
        {"before": [], "after": None},
        {"before": []},
        {"after": {}},
        {"context": None, "before": [], "after": []},
    ],
    ids=["string", "number", "null-after", "no-after", "dict", "no-context"],
)
def test_a_malformed_before_or_after_names_its_source_and_line(around):
    good = json.dumps({"rule": RULE, "path": "a.py", "sha1": SHA}) + "\n"
    bad = json.dumps({"rule": RULE, "path": "a.py", "sha1": SHA, "context": "2" * 40, **around})
    with pytest.raises(ValueError, match="ledger.jsonl:2: before and after must be lists of strings"):
        ledger.parse(good + bad, "ledger.jsonl")


def test_a_row_with_another_context_accepts_no_twin():
    key, twin = (RULE, "a.py", SHA, "2" * 40), (RULE, "a.py", SHA, "3" * 40)
    reviewed = {(RULE, "a.py", SHA, "4" * 40)}
    assert ledger.accepted([key, twin], reviewed) == [False, False]
    assert ledger.accepted([key, twin], {key}) == [True, False]
    assert ledger.accepted([(RULE, "b.py", SHA, "2" * 40)], reviewed) == [False]


@pytest.mark.parametrize(
    "line",
    ["not json", '{"rule": "x", "path": "a.py"}', "[1, 2]", '{"rule": [], "path": "a.py", "sha1": "x"}', '{"rule": "x", "path": "a.py", "sha1": "x", "context": {}}'],
    ids=["text", "no-sha1", "list", "unhashable-rule", "unhashable-context"],
)
def test_a_malformed_row_names_its_source_and_line(line):
    good = f'{{"rule": "{RULE}", "path": "a.py", "sha1": "{SHA}"}}\n\n'
    with pytest.raises(ValueError, match="ledger.jsonl:3: want a JSON row"):
        ledger.parse(good + line, "ledger.jsonl")


def test_a_missing_ledger_holds_no_rows(tmp_path):
    assert ledger.listing(tmp_path) == set()


@pytest.mark.parametrize(
    ("text", "line", "digest", "refused"),
    [
        (TEXT, LINE, sha1("def long():"), None),
        (TEXT, LINE, SHA, "not the sha1 of line"),
        ("", LINE, sha1("def long():"), "not the sha1 of line"),
        (TEXT, None, sha1("def long():"), None),
        (TEXT, None, sha1(TEXT), None),
        (TEXT + "def long():\n", None, sha1("def long():"), "occurs 2 times"),
        (TEXT, None, SHA, "names no line"),
    ],
    ids=["line", "stale-line", "unreadable", "unique-text", "whole-file", "twin", "stale-file"],
)
def test_a_refusal_names_why_accept_would_reject_the_sha1(text, line, digest, refused):
    problem = ledger.refusal(text, "a.py", line, digest)
    assert problem is None if refused is None else refused in problem


def test_an_unreadable_path_reads_as_empty(tmp_path):
    assert ledger.readable(tmp_path / "missing") == ""
