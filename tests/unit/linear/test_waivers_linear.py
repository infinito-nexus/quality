import pytest

from quality.gate import Hit
from quality.ignorefile import folder_entries, parse, split_ignored
from quality.linearglob import glob_spec
from tests.unit.deep.support import DATA
from tests.unit.test_shell_linear import lines_run

SIZE = 25
GROWTH_LIMIT = 8
RULE = "coding.unused-import"


def hit(path: str) -> Hit:
    return hit_of(RULE, path)


def hit_of(rule_id: str, path: str) -> Hit:
    rule = next(rule for rule in DATA.rules if rule.id == rule_id)
    return Hit(rule, path, 1, "", "", None, "", None, False, frozenset(), ())


def folder_waivers(size: int):
    files = {f"waived{number}": f"# nocheck: {RULE} -- why\n".encode() for number in range(size)}
    entries = folder_entries(files, DATA)
    hits = [hit(f"other{number}/a.py") for number in range(size)]
    return lambda: split_ignored(hits, entries, [])


def deep_glob(size: int):
    spec = glob_spec(["**/" + "x/**/" * size + "y"])
    path = "/".join(["x"] * size) + "/z"
    return lambda: spec.match_file(path)


def starred_name(size: int):
    spec = glob_spec(["*" + "a" * size + "b"])
    return lambda: spec.match_file("a" * 2 * size)


def open_brackets(size: int):
    return lambda: glob_spec(["[" * size])


def trailing_blanks(size: int):
    return lambda: glob_spec(["a" + " " * size])


@pytest.mark.parametrize("build", [folder_waivers, deep_glob, starred_name, open_brackets, trailing_blanks])
def test_four_times_the_waivers_and_paths_cost_less_than_eight_times_the_work(build):
    assert lines_run(build(4 * SIZE)) < GROWTH_LIMIT * lines_run(build(SIZE))


def test_the_first_entry_that_waives_a_finding_is_the_one_applied():
    globs = parse(f"- rule: coding\n  reason: why\n  paths: ['a/*.py']\n- rule: {RULE}\n  reason: why\n".encode(), DATA)
    folders = folder_entries({"a": b"# nocheck: coding -- why\n", "b": b"# nocheck: coding -- why\n"}, DATA)
    hits = [hit("a/x.py"), hit("a/b/x.py"), hit("c/x.py")]
    kept, applied = split_ignored(hits, [folders[1], globs[0], folders[0], globs[1]], [])
    assert kept == []
    assert applied == [globs[0], folders[0], globs[1]]


def test_a_folder_waiver_leaves_the_findings_of_other_folders():
    entries = folder_entries({"a/b": f"# nocheck: {RULE} -- why\n".encode()}, DATA)
    hits = [hit("a/b/x.py"), hit("a/bc/x.py"), hit("a/x.py")]
    assert split_ignored(hits, entries, []) == (hits[1:], entries)


def test_a_folder_waiver_covers_a_measure_of_the_folder_itself():
    entries = folder_entries({"a/b": b"# nocheck: clean.folder-items -- why\n"}, DATA)
    hits = [hit_of("clean.folder-items", path) for path in ("a/b", "a/b/c", "a", "a/bc")]
    assert split_ignored(hits, entries, []) == (hits[2:], entries)


def test_a_foreign_folder_cannot_waive_its_own_missing_licence():
    line = b"# nocheck: legal.vendored-license -- why\n"
    above, own = folder_entries({"a": line, "a/b": line}, DATA)
    missing = [hit_of("legal.vendored-license", "a/b")]
    assert split_ignored(missing, [own], []) == (missing, [])
    assert split_ignored(missing, [above], []) == ([], [above])


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("a\\ ", "a ", True),
        ("a  ", "a", True),
        ("a \n", "a", True),
        ("a\r\n", "a", True),
        ("a\\ \n", "a ", True),
        ("[ab", "[ab", True),
        ("[]a]", "]", True),
        ("[]", "[]", True),
        ("x/**", "x/a/b", True),
        ("x/**", "x", False),
        ("*a*b", "xaxxb", True),
        ("*a*b", "xbxxa", False),
        ("a*/c", "ab/x/c", False),
    ],
)
def test_a_pattern_keeps_its_gitignore_meaning(pattern, path, expected):
    assert glob_spec([pattern]).match_file(path) is expected
