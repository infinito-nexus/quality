import re
from pathlib import Path

import pytest

from tests.integration.support import report

RULE = "convention.own-ruff"
FIXTURES = Path(__file__).parent / "own_ruff"
OUTSIDE = 'extend = "canary-of-the-outside-file"\n'
SIMPLIFY = "settings/simplify.toml"
CLEAN = "programs/single.txt"
NESTED = "programs/nested/plain.txt"
FOUND = [("pkg/a.py", 5, "SIM117")]
HOSTILE = {
    "extend/absolute": "extend leaves the repository",
    "extend/parent": "extend leaves the repository",
    "extend/link": "extend names no regular file of the repository",
    "extend/home": "extend holds ~ or $",
    "extend/variable": "extend holds ~ or $",
    "extend/itself": "extend leads back to a file it started from",
    "src": "src leaves the repository",
    "upwards": "src holds a pattern that matches ..",
    "pattern": "a pattern matches the temporary folder",
    "required-version": "required-version does not admit the bundled ruff",
    "setting": "the bundled ruff knows no setting run-before",
    "rule": "the bundled ruff knows no rule EVIL666",
}


def place(target, files: dict) -> None:
    for path, fixture in files.items():
        target.write(path, (FIXTURES / fixture).read_text(encoding="utf-8"))


def changed(target, mode: str, before: dict, after: dict) -> None:
    """
    Args:
        target: The repository.
        mode: "staged" or "base".
        before: Path to fixture of the files the base side holds.
        after: Those the change writes.
    """
    place(target, before)
    target.start_feature(mode)
    place(target, after)
    target.advance(mode)


def own(result) -> list:
    return [(item["path"], item["line"], item["value"]) for item in report(result)["findings"] if item["rule"] == RULE]


@pytest.mark.parametrize(
    ("name", "settings"),
    [("ruff.toml", SIMPLIFY), (".ruff.toml", SIMPLIFY), ("pyproject.toml", "settings/simplify-project.toml")],
)
def test_a_second_with_is_named_by_the_settings_of_the_repository(target, mode, name, settings):
    changed(target, mode, {name: settings, "pkg/a.py": CLEAN}, {"pkg/a.py": NESTED})
    result = target.judge(mode, "--rule", RULE, "--json")
    assert (result.returncode, own(result)) == (1, FOUND)


def test_a_repository_without_settings_gets_nothing(target, mode):
    changed(target, mode, {"pkg/a.py": CLEAN}, {"pkg/a.py": NESTED})
    result = target.judge(mode, "--rule", RULE, "--json")
    assert (result.returncode, own(result), report(result)["notes"]) == (0, [], [])


def test_only_the_changed_lines_count_until_all_files_are_asked(target, mode):
    changed(target, mode, {"ruff.toml": SIMPLIFY, "pkg/a.py": NESTED}, {"pkg/a.py": "programs/nested/grown.txt"})
    assert own(target.judge(mode, "--rule", RULE, "--json")) == []
    assert own(target.check("--all", "--rule", RULE, "--json")) == FOUND


def test_an_old_finding_in_the_file_does_not_hide_a_new_one(target, mode):
    changed(target, mode, {"ruff.toml": SIMPLIFY, "pkg/a.py": NESTED}, {"pkg/a.py": "programs/nested/doubled.txt"})
    assert own(target.judge(mode, "--rule", RULE, "--json")) == [("pkg/a.py", 11, "SIM117")]


def test_an_old_one_a_catalogue_rule_reports_does_not_hide_a_new_one(target, mode):
    changed(target, mode, {"ruff.toml": "settings/tasks.toml", "a.py": "programs/tasks/one.txt"}, {"a.py": "programs/tasks/two.txt"})
    assert own(target.judge(mode, "--rule", RULE, "--rule", "clean.todo-without-link", "--json")) == [("a.py", 3, "TD003")]


def test_a_base_side_ruff_could_not_judge_is_named(target):
    changed(target, "staged", {"ruff.toml": "hostile/memory.toml", "a.py": "programs/unsorted.txt"}, {"ruff.toml": "settings/imports.toml", "a.py": "programs/imports.txt"})
    notes = report(target.judge("staged", "--rule", RULE, "--json"))["notes"]
    assert notes == ["base side failed, so every finding of that tool counts as new: own-ruff: ruff.toml: the bundled ruff did not finish: ruff was killed by signal 6"]


def test_a_finding_the_change_only_eases_is_no_new_one(target):
    changed(target, "staged", {"ruff.toml": "settings/strict.toml", "a.py": "programs/branches.txt"}, {"a.py": "programs/fewer.txt"})
    assert report(target.judge("staged", "--rule", RULE, "--rule", "clean.complexity", "--json"))["findings"] == []


@pytest.mark.parametrize(("bits", "found"), [(0o755, []), (0o644, [("run.py", 1, "EXE001")])])
def test_ruff_sees_the_executable_bit_git_records(target, bits, found):
    place(target, {"ruff.toml": "settings/executable.toml", "run.py": "programs/script.txt"})
    (target.path / "run.py").chmod(bits)
    target.commit()
    assert own(target.check("--all", "--rule", RULE, "--json")) == found


@pytest.mark.parametrize("settings", ["per-file-ignores", "exclude", "include"])
def test_the_settings_silence_ruff_as_in_the_repository_itself(target, settings):
    changed(target, "staged", {"ruff.toml": f"settings/{settings}.toml"}, {"pkg/a.py": NESTED, "src/a.py": NESTED})
    assert own(target.judge("staged", "--rule", RULE, "--json")) == [("src/a.py", 5, "SIM117")]


def test_a_nested_settings_file_governs_its_own_folder(target):
    changed(target, "staged", {"ruff.toml": SIMPLIFY, "lib/ruff.toml": "settings/nested.toml"}, {"lib/a.py": NESTED, "pkg/a.py": NESTED})
    assert own(target.judge("staged", "--rule", RULE, "--json")) == FOUND


def test_settings_in_a_folder_the_outer_ones_exclude_govern_nothing(target):
    changed(target, "staged", {"ruff.toml": "settings/exclude.toml", "pkg/ruff.toml": SIMPLIFY, "lib/ruff.toml": SIMPLIFY}, {"pkg/a.py": NESTED, "lib/a.py": NESTED})
    assert own(target.judge("staged", "--rule", RULE, "--json")) == [("lib/a.py", 5, "SIM117")]


@pytest.mark.parametrize(("linked", "found"), [("own", []), ("other", [("a.py", 1, "I001")])])
def test_a_package_behind_a_link_counts_as_the_repositorys_own(target, linked, found):
    (target.path / linked).symlink_to("lib")
    changed(target, "staged", {"ruff.toml": "settings/imports.toml", "lib/b.py": CLEAN}, {"a.py": "programs/imports.txt"})
    assert own(target.judge("staged", "--rule", RULE, "--json")) == found


@pytest.mark.parametrize("program", ["programs/nested/noqa.txt", "programs/nested/waived.txt"])
def test_a_noqa_and_a_nocheck_clear_the_finding(target, program):
    changed(target, "staged", {"ruff.toml": SIMPLIFY}, {"pkg/a.py": program})
    result = target.judge("staged", "--rule", RULE, "--json")
    assert (result.returncode, own(result)) == (0, [])


@pytest.mark.parametrize(
    ("settings", "stale"),
    [("hostile/required-version.toml", []), ("settings/executable.toml", ["clean.unused-nocheck"])],
)
def test_a_waiver_counts_as_unused_only_after_ruff_ran(target, settings, stale):
    changed(target, "staged", {"ruff.toml": settings}, {"a.py": "programs/nested/waived.txt"})
    assert [item["rule"] for item in report(target.judge("staged", "--json"))["findings"]] == stale


@pytest.mark.parametrize(
    ("program", "rule"),
    [("programs/unused.txt", "coding.unused-import"), ("programs/branches.txt", "clean.complexity")],
)
def test_what_a_catalogue_rule_reports_is_not_said_twice(target, program, rule):
    changed(target, "staged", {"ruff.toml": "settings/known.toml"}, {"a.py": program})
    found = [item["rule"] for item in report(target.judge("staged", "--json"))["findings"]]
    assert found == [rule]


@pytest.mark.parametrize("settings", HOSTILE)
def test_hostile_settings_are_not_covered_with_the_reason(target, settings):
    (target.path.parent / "outside.toml").write_text(OUTSIDE, encoding="utf-8")
    (target.path / "link.toml").symlink_to("../outside.toml")
    changed(target, "staged", {"ruff.toml": f"hostile/{settings}.toml"}, {"pkg/a.py": NESTED})
    result = target.judge("staged", "--rule", RULE, "--json")
    assert (result.returncode, report(result)["notes"]) == (0, [f"not_covered: {RULE}: ruff.toml: {HOSTILE[settings]}"])
    assert re.search(r"canary|root:", result.stdout + result.stderr) is None


def test_settings_that_fill_the_memory_end_ruff_and_no_other_rule(target):
    changed(target, "staged", {"ruff.toml": "hostile/memory.toml"}, {"a.py": "programs/unsorted.txt", "b.py": "programs/unused.txt"})
    result = report(target.judge("staged", "--rule", RULE, "--rule", "coding.unused-import", "--json"))
    assert [item["rule"] for item in result["findings"]] == ["coding.unused-import"]
    assert result["notes"] == [f"not_covered: {RULE}: ruff.toml: the bundled ruff did not finish: ruff was killed by signal 6"]


def test_settings_that_would_write_change_no_file_and_hide_nothing(target):
    changed(target, "staged", {"ruff.toml": "hostile/rewrite.toml"}, {"pkg/a.py": NESTED})
    held = sorted(path.relative_to(target.path) for path in target.path.rglob("*"))
    assert own(target.judge("staged", "--rule", RULE, "--json")) == FOUND
    assert target.git("status", "--porcelain").stdout.splitlines() == ["A  pkg/a.py"]
    assert sorted(path.relative_to(target.path) for path in target.path.rglob("*")) == held


def test_a_refused_folder_leaves_the_rest_covered(target):
    changed(target, "staged", {"ruff.toml": SIMPLIFY, "lib/ruff.toml": "hostile/rule.toml"}, {"lib/a.py": NESTED, "pkg/a.py": NESTED})
    result = target.judge("staged", "--rule", RULE, "--json")
    assert own(result) == FOUND
    assert report(result)["notes"] == [f"not_covered: {RULE}: lib/ruff.toml: the bundled ruff knows no rule EVIL666"]
