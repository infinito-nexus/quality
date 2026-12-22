import pytest

from quality.gate import Hit
from quality.ignorefile import folder_entries, parse, split_ignored
from quality.linearglob import GlobSpec
from tests.unit.deep.support import DATA
from tests.unit.test_shell_linear import lines_run

SIZE = 25
GROWTH_LIMIT = 8
RULE = "coding.unused-import"


def hit(path: str) -> Hit:
    rule = next(rule for rule in DATA.rules if rule.id == RULE)
    return Hit(rule, path, 1, "", "", None, "", None, False, frozenset(), ())


def folder_waivers(size: int):
    files = {f"waived{number}": f"# nocheck: {RULE} -- why\n".encode() for number in range(size)}
    entries = folder_entries(files, DATA)
    hits = [hit(f"other{number}/a.py") for number in range(size)]
    return lambda: split_ignored(hits, entries, [])


def deep_glob(size: int):
    spec = GlobSpec(["**/" + "x/**/" * size + "y"])
    path = "/".join(["x"] * size) + "/z"
    return lambda: spec.match_file(path)


def starred_name(size: int):
    spec = GlobSpec(["*" + "a" * size + "b"])
    return lambda: spec.match_file("a" * 2 * size)


def open_brackets(size: int):
    return lambda: GlobSpec(["[" * size])


def trailing_blanks(size: int):
    return lambda: GlobSpec(["a" + " " * size])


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


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("a\\ ", "a ", True),
        ("a  ", "a", True),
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
    assert GlobSpec([pattern]).match_file(path) is expected
