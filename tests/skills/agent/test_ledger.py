import hashlib

import pytest

from quality.agent import ledger

RULE = "clean.function-length"
TEXT = "import os\n\ndef long():\n    return 1\n\nx = 2\n"
LINE = 3
SHA = "1" * 40


def sha1(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def test_a_line_fingerprint_is_its_trimmed_text_and_neighbourhood():
    lines = TEXT.splitlines()
    assert ledger.fingerprint(TEXT, LINE) == (
        sha1("def long():"),
        sha1("\n".join(row.strip() for row in lines[0:5])),
    )


def test_a_file_fingerprint_is_the_whole_text():
    assert ledger.fingerprint(TEXT, None) == (sha1(TEXT), None)


def test_a_line_outside_the_text_has_no_fingerprint():
    assert ledger.fingerprint(TEXT, 99) == (None, None)


def test_a_row_without_context_accepts_only_a_file_level_finding():
    line, other, whole = (RULE, "a.py", SHA, "2" * 40), (RULE, "a.py", SHA, "3" * 40), (RULE, "a.py", SHA, None)
    assert ledger.accepted([line, whole, None], {whole}) == [False, True, False]
    assert ledger.accepted([line, other], {whole, line}) == [True, False]


@pytest.mark.parametrize("line", ["not json", '{"rule": "x", "path": "a.py"}', "[1, 2]"], ids=["text", "no-sha1", "list"])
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
        (TEXT, None, sha1("def long():"), "name it with --line"),
        (TEXT, None, sha1(TEXT), None),
        (TEXT, None, SHA, "names no line"),
    ],
    ids=["line", "stale-line", "unreadable", "line-without-line", "whole-file", "stale-file"],
)
def test_a_refusal_names_why_accept_would_reject_the_sha1(text, line, digest, refused):
    problem = ledger.refusal(text, "a.py", line, digest)
    assert problem is None if refused is None else refused in problem


def test_an_unreadable_path_reads_as_empty(tmp_path):
    assert ledger.readable(tmp_path / "missing") == ""


SEPARATORS = ["\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"]


@pytest.mark.parametrize("separator", SEPARATORS)
def test_lf_lines_number_the_lf_lines_a_scanner_numbers(separator):
    text = f"a{separator}password:{separator}b\nx: 1\ndb_password:\n"
    assert ledger.lf_lines(text) == [f"a{separator}password:{separator}b", "x: 1", "db_password:"]
    assert ledger.fingerprint(text, 3)[0] == sha1("db_password:")
    assert ledger.refusal(text, "infer.yml", 3, sha1("password:")) is not None


@pytest.mark.parametrize("separator", SEPARATORS)
def test_a_break_swapped_for_a_replacement_character_changes_the_fingerprint(separator):
    before = "model: m\npassword:\n#\ufffdname: |\n  - y\n"
    after = before.replace("\ufffd", separator)
    assert ledger.fingerprint(before, 3)[0] != ledger.fingerprint(after, 3)[0]
    assert ledger.fingerprint(before, 2)[1] != ledger.fingerprint(after, 2)[1]


@pytest.mark.parametrize(("first", "second"), [("\x85", "\u2028"), ("\u2029", ""), ("", "\v")])
def test_a_break_at_a_line_edge_stays_in_the_fingerprint(first, second):
    assert ledger.fingerprint(f"password:{first}\n", 1) != ledger.fingerprint(f"password:{second}\n", 1)
    assert ledger.fingerprint(f"{first}password:\n", 1) != ledger.fingerprint(f"{second}password:\n", 1)


def test_a_cr_before_lf_leaves_the_fingerprint_alone():
    assert ledger.fingerprint("a\r\npassword:\r\nb\r\n", 2) == ledger.fingerprint("a\npassword:\nb\n", 2)


@pytest.mark.parametrize("text", ["", "\n", "a", "a\n", "a\n\n", TEXT])
def test_lf_lines_split_text_without_other_breaks_as_splitlines_does(text):
    assert ledger.lf_lines(text) == text.splitlines()
