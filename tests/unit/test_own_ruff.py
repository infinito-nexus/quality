import json
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace

import pytest

from quality import QualityError
from quality.adapters import Collector
from quality.adapters.base import Command
from quality.adapters.unbundled import uncovered_notes
from quality.declared import ownruff
from quality.declared.ruffsettings import END, refusal, settings_of
from quality.gate import baseline_of, code_hit, new_hits
from quality.process import Unfinished
from quality.repo import Entry
from tests.unit.deep.support import DATA, bound_of, snapshot_of

RULE = "convention.own-ruff"
SELECT = '[lint]\nselect = ["SIM"]\n'
LONGEST_PATH = 4096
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
        ({"ruff.toml": 'exclude = ["*", "*.py", "*.{py,pyi}", "docs/*", "!lib/{a,b}/*"]\n'}, None),
        ({"ruff.toml": 'exclude = ["*{log,{tmp,zz}}*"]\n'}, "ruff.toml: a pattern matches the temporary folder"),
        ({"ruff.toml": 'exclude = ["*tmp*.py"]\n'}, "ruff.toml: a pattern matches the temporary folder"),
        ({"ruff.toml": 'exclude = ["*_*.py"]\n'}, "ruff.toml: a pattern matches the temporary folder"),
        ({"ruff.toml": 'exclude = ["*_pb2.py", "test_*.py", "?*", "tmp*"]\n'}, None),
        ({"ruff.toml": f'exclude = ["*{"x" * (16 * 1024)}"]\n'}, "ruff.toml: the patterns are too long"),
        ({"ruff.toml": f"\N{BOM}{SELECT}"}, None),
        ({"ruff.toml": 'exclude = ["*[^x]mp*"]\n'}, "ruff.toml: a pattern matches the temporary folder"),
        ({"ruff.toml": 'exclude = ["*\\\\tmp*"]\n'}, "ruff.toml: a pattern holds an escape or too many choices"),
        ({"ruff.toml": f'exclude = ["{"{a,b}" * 5}"]\n'}, "ruff.toml: a pattern holds an escape or too many choices"),
        ({"ruff.toml": 'include = ["/home/x/**/*.py"]\n'}, "ruff.toml: a pattern leaves the repository"),
        ({"ruff.toml": '[lint.per-file-ignores]\n"!/home/x/**" = ["ALL"]\n'}, "ruff.toml: a pattern leaves the repository"),
        ({"ruff.toml": 'extend = "base.toml"\n', "base.toml": 'exclude = ["{x,..}/y"]\n'}, "base.toml: a pattern leaves the repository"),
        ({"ruff.toml": 'src = ["packages/*/src", "[.]venv"]\n'}, None),
        ({"ruff.toml": 'src = [".?/etc"]\n'}, "ruff.toml: src holds a pattern that matches .."),
        ({"ruff.toml": 'namespace-packages = ["lib/.[.]/.."]\n'}, "ruff.toml: namespace-packages holds a pattern that matches .."),
        ({"ruff.toml": f"line-length = {'1' * 5000}\n"}, "ruff.toml: no TOML 1.0"),
        ({"ruff.toml": f"src = [0x{'f' * 5000}]\nexclude = [0x{'f' * 5000}]\n"}, None),
        ({"ruff.toml": f"# {'x' * (128 * 1024)}\n"}, "ruff.toml: a link or over the size limit"),
        ({"ruff.toml": "[lint\n"}, "ruff.toml: no TOML 1.0"),
        ({"ruff.toml": f"x = {'[' * 100000}"}, "ruff.toml: no TOML 1.0"),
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


def test_a_submodule_named_like_a_settings_file_governs_nothing(tmp_path):
    snapshot = replace(snapshot_of(tmp_path, {"lib/a.py": "", "ruff.toml": ""}), irregular={"lib/ruff.toml"})
    assert settings_of("lib/a.py", snapshot, {}) == "ruff.toml"


@pytest.mark.parametrize(("timeout", "files", "uncovered"), [(60, [["lib/b.py"], ["a.py"]], {}), (-1, [], {ownruff.TOOL: ownruff.LATE})])
def test_all_settings_files_share_the_time_of_one_tool(tmp_path, timeout, files, uncovered):
    snapshot = snapshot_of(tmp_path / "scratch" / "head", {"a.py": "", "ruff.toml": SELECT, "lib/b.py": "", "lib/ruff.toml": SELECT})
    bound = [bound_of(RULE, ownruff.TOOL, {"a.py": "python", "lib/b.py": "python"})]
    settings = ownruff.declared({"timeout": timeout}, snapshot)
    assert [command.files for command in ownruff.commands(bound, settings, None)] == files
    assert snapshot.uncovered == uncovered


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
    assert ownruff.overdue(Command([], ["a.py"], bound), snapshot, Unfinished("ruff was killed by signal 6")) == []
    assert snapshot.uncovered == {ownruff.TOOL: "ruff.toml: the bundled ruff did not finish: ruff was killed by signal 6"}


def test_a_ruff_that_does_not_start_stops_the_check(tmp_path):
    held = {"a.py": "", "ruff.toml": SELECT}
    snapshot = replace(snapshot_of(tmp_path / "head", held), files={name: Entry("100644", "", name) for name in held})
    collector = Collector(DATA, SimpleNamespace(resources={"threads": 1}, env={}))
    command = Command([], ["a.py"], [bound_of(RULE, ownruff.TOOL, {"a.py": "python"})])
    with pytest.raises(QualityError, match="could not start"):
        collector.run_chunk(ownruff.TOOL, str(tmp_path / "missing"), command, snapshot)
    assert snapshot.uncovered == {}


@pytest.mark.parametrize(("work", "outcome"), [("w", nullcontext()), ("w" * 200, pytest.raises(Unfinished))])
def test_a_path_too_long_for_the_tree_ends_the_run_and_not_the_check(tmp_path, work, outcome):
    root = tmp_path / "head"
    path = f"{'/'.join(['d' * 99] * ((LONGEST_PATH - 100 - len(str(root))) // 100))}/a.py"
    held = {path: "", "ruff.toml": SELECT}
    snapshot = replace(snapshot_of(root, held), files={name: Entry("100644", "", name) for name in held})
    (tmp_path / work).mkdir()
    with outcome:
        assert ownruff.operands(Command([], [path], []), snapshot, tmp_path / work) == ["tree/"]


@pytest.mark.parametrize(("work", "outcome"), [("tmpaaaa", nullcontext()), ("tmpzq7a", pytest.raises(Unfinished, match="random name"))])
def test_a_pattern_that_hits_the_random_folder_ends_the_run(tmp_path, work, outcome):
    held = {"a.py": "", "ruff.toml": 'extend = "base.toml"\n', "base.toml": 'exclude = ["*zq7*.py"]\n'}
    snapshot = replace(snapshot_of(tmp_path / "head", held), files={name: Entry("100644", "", name) for name in held})
    (tmp_path / work).mkdir()
    assert refusal("ruff.toml", snapshot) is None
    with outcome:
        assert ownruff.operands(Command([], ["a.py"], []), snapshot, tmp_path / work) == ["tree/"]


def test_settings_nobody_had_the_time_to_read_are_refused(tmp_path):
    snapshot = snapshot_of(tmp_path / "scratch" / "head", {"a.py": "", "ruff.toml": SELECT})
    snapshot.settings_cache[END] = 0
    assert refusal("ruff.toml", snapshot) == "ruff.toml: the time to read all settings files ran out"


def test_a_refused_file_further_above_is_named_and_the_closest_one_runs(tmp_path):
    held = {"lib/a.py": "", "lib/ruff.toml": SELECT, "ruff.toml": 'src = ["/x"]\n'}
    snapshot = snapshot_of(tmp_path / "scratch" / "head", held)
    assert ownruff.applies([bound_of(RULE, ownruff.TOOL, {"lib/a.py": "python"})], snapshot)
    assert snapshot.uncovered == {ownruff.TOOL: "ruff.toml: src leaves the repository"}


def diagnosed(root, code: str) -> list:
    """
    Args:
        root: Folder of the snapshot to create.
        code: Code of the one diagnostic ruff reports on line 1 of a.py.

    Returns:
        The findings of that run.
    """
    snapshot = snapshot_of(root / "head", {"a.py": "x = 1\n", "ruff.toml": SELECT})
    place = {"path": "tree/a.py", "positions": {"begin": {"line": 1}, "end": {"line": 1}}}
    item = {"check_name": code, "description": f"{code}: m", "location": place}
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
    hits = [unused, folder, complex_, *mine]
    assert ownruff.without_known(hits, hits, DATA.bindings()) == [unused, folder, complex_, *mine[len(same) :]]
    assert ownruff.without_known(mine, mine, DATA.bindings()) == mine
