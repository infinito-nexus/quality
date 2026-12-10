import hashlib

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


@pytest.mark.parametrize("separator", ["\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"])
def test_lf_only_fingerprints_the_lf_line_a_scanner_numbers(separator):
    text = f"a{separator}password:{separator}b\nx: 1\ndb_password:\n"
    lf = ledger.lf_only(text)
    assert lf.splitlines() == ["a\ufffdpassword:\ufffdb", "x: 1", "db_password:"]
    assert ledger.fingerprint(lf, 3)[0] == sha1("db_password:")
    assert ledger.refusal(lf, "infer.yml", 3, sha1("password:")) is not None
