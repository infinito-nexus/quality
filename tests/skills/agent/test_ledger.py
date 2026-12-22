import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from quality.agent import ledger
from tests.skills.gitcase import committed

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
    plain = {"rule": RULE, "path": "a.py", "sha1": SHA, "repo_id": "/r"}
    both = {**plain, "context": "2" * 40, "before": ["3" * 40], "after": []}
    text = "\n".join(json.dumps(row) for row in (plain, both))
    assert ledger.parse(text, "l") == [((RULE, "a.py", SHA, None), plain), ((RULE, "a.py", SHA, "2" * 40, ("3" * 40,), ()), both)]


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
    good = json.dumps({"rule": RULE, "path": "a.py", "sha1": SHA, "repo_id": "/r"}) + "\n"
    bad = json.dumps({"rule": RULE, "path": "a.py", "sha1": SHA, "repo_id": "/r", "context": "2" * 40, **around})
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
    assert ledger.listing(tmp_path) == []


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


def held(rows: list[dict], repo: str) -> set:
    """
    Args:
        rows: Ledger rows, oldest first.
        repo: The scanned repository's root.

    Returns:
        The keys of the rows that hold for it.
    """
    entries = ledger.parse("\n".join(json.dumps(row) for row in rows), "l")
    return {key for key, _row in ledger.divided(entries, ledger.identity(repo, "HEAD"))[0]}


def test_a_row_holds_only_for_the_repository_it_names(tmp_path):
    here = committed(tmp_path / "a", "one")
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", here, str(clone)], check=True)
    other = committed(tmp_path / "b", "two")
    assert ledger.identity(here, "HEAD") == ledger.identity(str(clone), "HEAD") != ledger.identity(other, "HEAD")
    rows = [
        {"rule": RULE, "path": "a.py", "sha1": SHA, "repo_id": ledger.identity(here, "HEAD").roots},
        {"rule": RULE, "path": "b.py", "sha1": SHA, "repo_id": "unrelated"},
        {"rule": RULE, "path": "c.py", "sha1": SHA, "repo": other},
        {"rule": RULE, "path": "d.py", "sha1": SHA, "repo": str(tmp_path / "gone")},
        {"rule": RULE, "path": "e.py", "sha1": SHA},
    ]
    assert held(rows, str(clone)) == {(RULE, "a.py", SHA, None)}
    assert held(rows, other) == {(RULE, "c.py", SHA, None)}


def test_an_inherited_git_dir_never_lends_another_repository_its_identity(tmp_path, monkeypatch):
    here = committed(tmp_path / "a", "one")
    other = committed(tmp_path / "b", "two")
    own = ledger.identity(here, "HEAD")
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "b" / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", other)
    assert ledger.identity(here, "HEAD") == own != ledger.identity(other, "HEAD")


@pytest.mark.parametrize("field", ["repo", "repo_id", "origin"])
@pytest.mark.parametrize("value", [["a"], {"a": 1}, 7])
def test_a_repository_that_is_no_string_is_a_malformed_row(field, value):
    row = json.dumps({"rule": RULE, "path": "a.py", "sha1": SHA, field: value})
    with pytest.raises(ValueError, match="^l:1: repo_id, origin and repo must be strings$"):
        ledger.parse(row, "l")


def test_a_revision_names_the_repository_of_its_own_history(tmp_path):
    here = committed(tmp_path / "a", "one")
    tip = subprocess.run(["git", "rev-parse", "HEAD"], cwd=here, capture_output=True, text=True, check=True).stdout.strip()
    author = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e"}
    subprocess.run(["git", "checkout", "-q", "--orphan", "fresh"], cwd=here, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "fresh"], cwd=here, check=True, env={**os.environ, **author})
    assert ledger.identity(here, tip) != ledger.identity(here, "HEAD")
    assert ledger.identity(here, "--all") is None


def test_a_replace_object_never_lends_a_repository_another_history(tmp_path):
    here = committed(tmp_path / "a", "one")
    other = committed(tmp_path / "b", "two")
    own = ledger.identity(other, "HEAD")
    tip = subprocess.run(["git", "rev-parse", "HEAD"], cwd=other, capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run(["git", "fetch", "-q", here, "HEAD:refs/foreign"], cwd=other, check=True)
    author = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e"}
    grafted = subprocess.run(
        ["git", "commit-tree", f"{tip}^{{tree}}", "-p", "refs/foreign", "-m", "graft"],
        cwd=other, capture_output=True, text=True, check=True, env={**os.environ, **author},
    ).stdout.strip()
    subprocess.run(["git", "replace", tip, grafted], cwd=other, check=True)
    assert ledger.identity(other, "HEAD") == own != ledger.identity(here, "HEAD")


def test_a_directory_that_lost_its_repository_borrows_no_enclosing_identity(tmp_path):
    outer = committed(tmp_path / "outer", "one")
    inner = committed(tmp_path / "outer" / "inner", "two")
    assert ledger.identity(inner, "HEAD") not in (None, ledger.identity(outer, "HEAD"))
    shutil.rmtree(Path(inner) / ".git")
    assert ledger.identity(inner, "HEAD") is None
    assert held([{"rule": RULE, "path": "a.py", "sha1": SHA, "repo": inner}], outer) == set()


def test_an_unreadable_legacy_path_skips_its_row(tmp_path):
    here = committed(tmp_path / "a", "one")
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        assert held([{"rule": RULE, "path": "a.py", "sha1": SHA, "repo": str(locked / "repo")}], here) == set()
    finally:
        locked.chmod(0o700)


def test_a_root_whose_name_ends_in_a_space_keeps_its_identity(tmp_path):
    here = committed(tmp_path / "repo ", "one")
    assert ledger.identity(here, "HEAD") not in (None, ledger.identity(committed(tmp_path / "repo", "two"), "HEAD"))


def test_another_users_work_tree_keeps_its_identity_at_its_exact_root(tmp_path, monkeypatch):
    here = committed(tmp_path / "a", "one")
    own = ledger.identity(here, "HEAD")
    wrapper = tmp_path / "bin" / "git"
    wrapper.parent.mkdir()
    wrapper.write_text(f'#!/bin/sh\nGIT_TEST_ASSUME_DIFFERENT_OWNER=1 exec {shutil.which("git")} "$@"\n')
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", f"{wrapper.parent}{os.pathsep}{os.environ['PATH']}")
    assert ledger.identity(here, "HEAD") == own


def test_a_directory_outside_a_repository_has_no_identity(tmp_path):
    assert ledger.identity(str(tmp_path), "HEAD") is None
    assert ledger.identity(str(tmp_path / "gone"), "HEAD") is None
    assert ledger.identity(None, "HEAD") is None


def test_a_row_from_a_one_line_file_never_accepts_the_line_inside_new_code():
    reviewed = {row_of(["x = 1"], 1)}
    assert reviewed == {(RULE, "a.py", *listed(["x = 1"], 1)[2:4], (), ())}
    assert accepts(["x = 1"], 1, reviewed)
    assert not accepts(["a", "b", "c", "x = 1", "d"], 4, reviewed)
    assert not accepts(["x = 1", "d"], 1, reviewed)
    assert not accepts(["a", "x = 1"], 2, reviewed)


@pytest.mark.parametrize(("side", "lines", "line"), [("top", ["x = 1", "b1", "b2"], 1), ("bottom", ["a1", "a2", "x = 1"], 3)])
def test_a_row_at_a_file_edge_stays_bound_to_that_edge(side, lines, line):
    reviewed = {row_of(lines, line)}
    assert accepts(lines, line, reviewed)
    grown = ["new", *lines] if side == "top" else [*lines, "new"]
    assert not accepts(grown, line + 1 if side == "top" else line, reviewed)


@pytest.mark.parametrize("text", ["a\rb\r", "a\rb", "\r\r", "a\r\nb\rc\n"])
def test_lf_lines_end_a_line_at_every_cr_crlf_and_lf(text):
    assert ledger.lf_lines(text) == text.splitlines()


def test_a_lone_cr_before_the_finding_does_not_shift_its_line():
    text = "x\n\r\r\ry = 1  # MARK-CRITICAL\na\nb\nc\nd\ne\nf\n"
    assert ledger.lf_lines(text)[4] == "y = 1  # MARK-CRITICAL"
    assert ledger.fingerprint(text, 5)[0] == sha1("y = 1  # MARK-CRITICAL")
    assert ledger.refusal(text, "app.py", 5, sha1("c")) is not None
