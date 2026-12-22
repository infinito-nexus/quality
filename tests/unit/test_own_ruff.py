import json
from dataclasses import replace

import pytest

from quality.adapters.base import Command
from quality.adapters.unbundled import executable, uncovered_notes
from quality.declared import ownruff
from quality.declared.ruffsettings import refusal, settings_of
from quality.gate import baseline_of, code_hit, new_hits
from tests.unit.deep.support import DATA, bound_of, snapshot_of

RULE = "convention.own-ruff"
SELECT = '[lint]\nselect = ["SIM"]\n'
PROJECT = '[project]\nname = "x"\n'


def rule_of(rule_id: str):
    return next(rule for rule in DATA.rules if rule.id == rule_id)


@pytest.mark.parametrize(
    ("held", "expected"),
    [
        ({}, None),
        ({"pyproject.toml": PROJECT}, None),
        ({"pyproject.toml": "[tool.ruff]\n"}, "pyproject.toml"),
        ({"ruff.toml": "", "pyproject.toml": "[tool.ruff]\n"}, "ruff.toml"),
        ({"ruff.toml": "", ".ruff.toml": ""}, ".ruff.toml"),
        ({".ruff.toml": "", "lib/pyproject.toml": "[tool.ruff]\n"}, "lib/pyproject.toml"),
        ({".ruff.toml": "", "lib/pyproject.toml": PROJECT}, ".ruff.toml"),
        ({".ruff.toml": "", "other/ruff.toml": ""}, ".ruff.toml"),
    ],
)
def test_the_closest_settings_file_governs_and_the_names_win_in_ruffs_order(tmp_path, held, expected):
    snapshot = snapshot_of(tmp_path, {"lib/core/a.py": "", **held})
    assert settings_of("lib/core/a.py", snapshot, {}) == expected


@pytest.mark.parametrize(
    ("held", "reason"),
    [
        ({"ruff.toml": SELECT}, None),
        ({"ruff.toml": 'extend = "cfg/../cfg/base.toml"\n', "cfg/base.toml": 'src = ["../lib", "."]\n'}, None),
        ({"ruff.toml": 'extend = "base.toml"\n', "base.toml": 'extend = "ruff.toml"\n'}, "ruff.toml: extend leads back to a file it started from"),
        ({"ruff.toml": 'extend = "base.toml"\n', "base.toml": 'extend = "../x.toml"\n'}, "base.toml: extend leaves the repository"),
        ({"ruff.toml": 'extend = "missing.toml"\n'}, "ruff.toml: extend names no regular file of the repository"),
        ({"ruff.toml": 'extend = "a\\u0000b"\n'}, "ruff.toml: extend names no regular file of the repository"),
        ({"ruff.toml": 'namespace-packages = ["~root"]\n'}, "ruff.toml: namespace-packages holds ~ or $"),
        ({"ruff.toml": 'exclude = ["*tmp*"]\n'}, "ruff.toml: a pattern matches the temporary folder"),
        ({"ruff.toml": 'exclude = ["*", "*.py", "/tmp/*"]\n'}, None),
        ({"ruff.toml": "[lint\n"}, "ruff.toml: no valid TOML"),
        ({"ruff.toml": f"x = {'[' * 100000}"}, "ruff.toml: no valid TOML"),
    ],
)
def test_settings_that_lead_out_of_the_repository_are_refused(tmp_path, held, reason):
    root = tmp_path / "scratch" / "tmp" / "head"
    assert refusal("ruff.toml", snapshot_of(root, held)) == reason


def test_a_settings_file_that_is_a_link_or_too_large_is_refused(tmp_path):
    linked = replace(snapshot_of(tmp_path / "linked", {"a.py": "", "ruff.toml": "../x"}), irregular={"ruff.toml"})
    large = replace(snapshot_of(tmp_path / "large", {"a.py": ""}), unchecked=["ruff.toml"])
    for snapshot in (linked, large):
        assert settings_of("a.py", snapshot, {}) == "ruff.toml"
        assert refusal("ruff.toml", snapshot) == "ruff.toml: a link or over the size limit"


def test_settings_above_the_temporary_folder_leave_every_file_uncovered(tmp_path):
    (tmp_path / "pyproject.toml").write_text(PROJECT, encoding="utf-8")
    snapshot = snapshot_of(tmp_path / "scratch" / "head", {"a.py": "", "ruff.toml": SELECT})
    bound = [bound_of(RULE, ownruff.TOOL, {"a.py": "python"})]
    assert not ownruff.applies(bound, snapshot)
    assert uncovered_notes(snapshot, DATA.bindings()) == [f"not_covered: {RULE}: ruff settings above the temporary folder would count as well"]


def test_an_unread_error_of_ruff_is_named_without_a_word_of_the_file():
    log = b'ruff failed\n  Cause: TOML parse error\n1 | line-length = "token-in-the-settings"\ninvalid type: string "token-in-the-settings"\n'
    assert ownruff.cause(log) == "the bundled ruff refuses these settings"


def test_settings_that_keep_ruff_busy_leave_their_files_uncovered(tmp_path):
    snapshot = snapshot_of(tmp_path, {"a.py": "", "ruff.toml": SELECT})
    bound = [bound_of(RULE, ownruff.TOOL, {"a.py": "python"})]
    assert ownruff.overdue(Command([], ["a.py"], bound), snapshot) == []
    assert snapshot.uncovered == {ownruff.TOOL: "ruff.toml: the bundled ruff ran past its time limit"}


def diagnosed(root, code: str) -> list:
    """
    Args:
        root: Folder of the snapshot to create.
        code: Code of the one diagnostic ruff reports on line 1 of a.py.

    Returns:
        The findings of that run.
    """
    snapshot = snapshot_of(root / "head", {"a.py": "x = 1\n", "ruff.toml": SELECT})
    place = {"row": 1, "column": 1}
    item = {"filename": str(root / "work" / "tree" / "a.py"), "code": code, "message": "m", "location": place, "end_location": place}
    command = Command([], ["a.py"], [bound_of(RULE, ownruff.TOOL, {"a.py": "python"})])
    return ownruff.parse(json.dumps([item]).encode(), command, snapshot)


def test_a_new_code_on_a_line_that_had_another_one_is_new(tmp_path):
    before, after = diagnosed(tmp_path / "base", "E741"), diagnosed(tmp_path / "head", "F841")
    added = {"a.py": {1}}
    assert new_hits(after, baseline_of(before, {}), added) == after
    assert new_hits(after, baseline_of(after, {}), added) == []


def found(tool: str, rule_id: str, place: tuple, value, snapshot):
    path, row = place
    return replace(code_hit(rule_of(rule_id), path, row, "", snapshot), tool=tool, value=value)


def test_only_the_problem_a_catalogue_rule_reports_there_is_left_out(tmp_path):
    snapshot = snapshot_of(tmp_path, {"a.py": "x\ny\n", "b.py": "x\n"})
    unused = found("ruff", "coding.unused-import", ("a.py", 1), None, snapshot)
    folder = found("ruff", "coding.implicit-namespace", ("b.py", 1), None, snapshot)
    complex_ = found("lizard", "clean.complexity", ("a.py", 2), 12, snapshot)
    same = [("a.py", 1, "F401"), ("a.py", 2, "C901"), ("b.py", 1, "INP001")]
    other = [("a.py", 2, "F401"), ("a.py", 1, "SIM117"), ("b.py", 1, "C901")]
    mine = [found(ownruff.TOOL, RULE, (path, row), code, snapshot) for path, row, code in same + other]
    kept = ownruff.without_known([unused, folder, complex_, *mine], DATA.bindings())
    assert kept == [unused, folder, complex_, *mine[len(same) :]]


def test_the_second_run_of_ruff_uses_the_executable_of_the_first():
    assert executable(DATA, ownruff.TOOL) == executable(DATA, "ruff") == "ruff"
