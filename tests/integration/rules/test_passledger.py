import os
import re
import shutil
from pathlib import Path

import pytest

from tests.integration.hardening.support import plant_canary, python_canary
from tests.integration.support import (
    edit_yaml,
    findings_of_rule,
    path_with,
    raw_tool,
    report,
    rule_ids,
    rules_copy,
)
from tests.unit.stubs import install_stub

RULE = "test.declares-inputs"
UNUSED = "clean.unused-nocheck"
TABLE = "[tool.passledger]\n"
SUITE = '[[tool.passledger.suite]]\nname = "unit"\ntests = ["tests/test_*.py"]\n'
TEST = "tests/test_a.py"
PLAIN = "x = 1\nx = 2\nx = 3\n"
SOURCE = "src/b.py"
WAIVED_LINE = f"x = 3  # nocheck: {RULE} -- the fixture waives this line\n"
CANARY = "QUALITYSHIMCANARY"
PASSLEDGER = shutil.which("passledger")
needs_passledger = pytest.mark.skipif(PASSLEDGER is None, reason="needs passledger 0.3.0 on PATH: quality does not bundle it, pip install passledger")
LINT_LINE = re.compile(r"(?P<path>.+?)(?::(?P<line>[1-9][0-9]*))?: (?P<message>.+)")


def committed(target, pyproject: str, test: str) -> None:
    target.write("pyproject.toml", pyproject)
    target.write(TEST, test)
    target.write(SOURCE, "x = 1\n")
    target.commit()


def fake(directory, behaviour: dict, log=None) -> str:
    """
    Args:
        directory: Directory for the fake passledger.
        behaviour: What the tool.sh stub does after logging.
        log: File it appends its working directory and arguments to, or None.

    Returns:
        PATH with the fake in front.
    """
    logging = {} if log is None else {"log": log, "log_format": "pwd"}
    install_stub(directory, "passledger", "shell/tool.sh", {**logging, **behaviour})
    return path_with(directory)


def test_a_repository_without_the_table_on_the_checked_side_gets_no_result(target, tmp_path):
    marker = tmp_path / "ran"
    path = fake(tmp_path / "shims", {"touch": marker, "stdout": f"{SOURCE}: no mirrored test\n", "exit": 1})
    committed(target, "[tool.ruff]\nline-length = 100\n", PLAIN)
    target.write("pyproject.toml", TABLE)
    result = target.check("--all", "--json", "--verbose", path_value=path)
    assert RULE not in rule_ids(result)
    assert not [note for note in report(result)["notes"] if RULE in note]
    assert "tool passledger:" not in result.stderr
    assert not marker.exists()
    committed(target, TABLE, PLAIN)
    control = target.check("--all", "--json", "--verbose", path_value=path)
    assert findings_of_rule(control, RULE) == [(SOURCE, None)]
    assert marker.exists()


def test_without_passledger_on_path_the_rule_is_not_covered_and_the_repositorys_own_never_runs(target, tmp_path):
    marker = tmp_path / "planted-ran"
    (target.path / ".venv").mkdir()
    install_stub(target.path / ".venv" / "bin", "passledger", "shell/tool.sh", {"touch": marker})
    committed(target, TABLE, f"x = 1\nx = 2\n{WAIVED_LINE}")
    without = os.pathsep.join(entry for entry in os.environ["PATH"].split(os.pathsep) if not (Path(entry) / "passledger").exists())
    result = target.check("--all", "--json", path_value=without)
    assert f"not_covered: {RULE}: passledger not on PATH" in report(result)["notes"]
    assert RULE not in rule_ids(result)
    assert UNUSED not in rule_ids(result)
    assert not marker.exists()
    planted = target.check("--all", "--json", path_value=path_with(target.path / ".venv" / "bin"))
    assert planted.returncode == 2
    assert "tool passledger resolves inside the target repository" in planted.stderr
    assert not marker.exists()
    clean = target.check("--all", "--json", path_value=fake(tmp_path / "shims", {}))
    assert findings_of_rule(clean, UNUSED) == [(TEST, 3)]


def test_exit_1_lines_become_findings_in_every_mode_from_one_run_in_the_root(target, tmp_path):
    log = tmp_path / "argv"
    lines = {"stdout": f"{TEST}:3: covers: value matches no file\n{SOURCE}: no mirrored test\n", "exit": 1}
    path = fake(tmp_path / "shims", lines, log)
    committed(target, TABLE, PLAIN)
    expected = [(SOURCE, None), (TEST, 3)]
    assert findings_of_rule(target.check("--all", "--json", path_value=path), RULE) == expected
    root = str(target.path.resolve())
    assert log.read_text(encoding="utf-8").splitlines() == [root, "-C", root, "lint"]
    log.unlink()
    target.write("other.py", "import os\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json", path_value=path), RULE) == expected
    assert log.read_text(encoding="utf-8").splitlines() == [root, "-C", root, "lint"]


def test_exit_0_without_output_is_clean(target, tmp_path):
    committed(target, TABLE, PLAIN)
    result = target.check("--all", "--json", "--verbose", path_value=fake(tmp_path / "shims", {}))
    assert "tool passledger: exit 0" in result.stderr
    assert findings_of_rule(result, RULE) == []


def test_exit_2_is_a_configuration_error_naming_the_rule_but_not_passledgers_text(target, tmp_path):
    committed(target, TABLE, PLAIN)
    behaviour = {"stderr": f"passledger: [tool.passledger] has unknown keys: {CANARY}\n", "exit": 2}
    result = target.check("--all", "--json", path_value=fake(tmp_path / "shims", behaviour))
    assert result.returncode == 2
    assert f"{RULE}: passledger refused [tool.passledger]" in result.stderr
    assert CANARY not in result.stdout + result.stderr
    assert result.stdout == ""


@pytest.mark.parametrize(
    "behaviour",
    [
        {"stdout": f"{CANARY}\n", "exit": 1},
        {"exit": 1},
        {"stdout": f"{SOURCE}: {CANARY}\n"},
        {"stderr": f"{CANARY}\n", "exit": 3},
        {"stderr": f"{CANARY}\n", "signal": "KILL"},
        {"stderr": f"{CANARY}\n"},
        {"stdout": f"{SOURCE}: no mirrored test\n", "stderr": f"{CANARY}\n", "exit": 1},
    ],
    ids=["line-outside-contract", "findings-without-output", "output-beside-clean", "undocumented-exit", "signal", "stderr-beside-clean", "stderr-beside-findings"],
)
def test_a_tool_failure_is_never_a_pass(target, tmp_path, behaviour):
    committed(target, TABLE, PLAIN)
    result = target.check("--all", "--json", path_value=fake(tmp_path / "shims", behaviour))
    assert result.returncode == 2
    assert "passledger" in result.stderr
    assert CANARY not in result.stdout + result.stderr


def test_a_timeout_is_a_tool_failure(target, tmp_path):
    committed(target, TABLE, PLAIN)
    rules = rules_copy(tmp_path / "rules")
    edit_yaml(rules / "tools.yml", lambda document: document["passledger"].update(timeout=1))
    result = target.check("--all", "--rules", str(rules), path_value=fake(tmp_path / "shims", {"sleep": 600}))
    assert result.returncode == 2
    assert "passledger exceeded its timeout" in result.stderr


def test_a_nocheck_on_the_reported_line_waives_that_finding_only(target, tmp_path):
    committed(target, TABLE, f"x = 1\nx = 2\n{WAIVED_LINE}")
    lines = {"stdout": f"{TEST}:2: covers: a matches no file\n{TEST}:3: covers: b matches no file\n", "exit": 1}
    result = target.check("--all", "--json", path_value=fake(tmp_path / "shims", lines))
    assert findings_of_rule(result, RULE) == [(TEST, 2)]
    assert report(result)["nocheck"] == [{"path": TEST, "line": 3, "rule": RULE}]


def test_a_base_nocheck_of_the_rule_is_never_judged_unused_where_the_base_side_skips_passledger(target, tmp_path):
    committed(target, TABLE, f"x = 1\nx = 2\n{WAIVED_LINE}")
    target.git("checkout", "-q", "-b", "feature")
    target.write(TEST, f"x = 1\nx = 2\n{WAIVED_LINE}x = 4\n")
    target.commit()
    result = target.check("--base", "main", "--json", path_value=fake(tmp_path / "shims", {}))
    assert findings_of_rule(result, UNUSED) == [(TEST, 3)]


def test_an_index_nocheck_never_waives_a_finding_in_a_file_the_work_tree_changed(target, tmp_path):
    committed(target, TABLE, f"x = 1\n{WAIVED_LINE}")
    target.write(TEST, f"\nx = 1\n{WAIVED_LINE}")
    result = target.check("--all", "--json", path_value=fake(tmp_path / "shims", {"stdout": f"{TEST}:2: covers: a matches no file\n", "exit": 1}))
    assert findings_of_rule(result, RULE) == [(TEST, None)]
    assert report(result)["nocheck"] == []


def lint_lines(target) -> list:
    printed = raw_tool(target.path, PASSLEDGER, "lint").stdout.splitlines()
    return sorted((match["path"], None if match["line"] is None else int(match["line"])) for match in map(LINT_LINE.fullmatch, printed))


@needs_passledger
def test_real_passledger_reports_exactly_its_own_lint_line_until_the_directive_goes(target):
    committed(target, TABLE + SUITE, "# covers: missing/**\nx = 1\n")
    printed = lint_lines(target)
    assert len(printed) == 1
    assert findings_of_rule(target.check("--all", "--json"), RULE) == printed
    committed(target, TABLE + SUITE, "x = 1\n")
    assert lint_lines(target) == []
    assert RULE not in rule_ids(target.check("--all", "--json"))


@needs_passledger
def test_real_passledger_runs_no_code_of_the_target(target, tmp_path):
    markers = tmp_path / "markers"
    markers.mkdir()
    planted = ["conftest.py", "tests/conftest.py", "setup.py", "sitecustomize.py", "passledger/__init__.py", "passledger/__main__.py"]
    for name in planted:
        target.write(name, python_canary(markers / name.replace("/", "-")))
    committed(target, TABLE + SUITE, python_canary(markers / "test"))
    raw_tool(target.path, "python3", "conftest.py")
    raw_tool(target.path, "python3", TEST)
    assert (markers / "conftest.py").exists()
    assert (markers / "test").exists()
    for marker in markers.iterdir():
        marker.unlink()

    result = target.check("--all", "--json", "--verbose")
    assert result.returncode in (0, 1), result.stderr
    assert "tool passledger: exit " in result.stderr
    assert sorted(path.name for path in markers.iterdir()) == []


@needs_passledger
def test_real_passledger_never_runs_the_fsmonitor_of_the_targets_git_config(target, tmp_path):
    marker = tmp_path / "fired-fsmonitor"
    script = plant_canary(tmp_path, "fsmonitor.sh", marker)
    committed(target, TABLE + SUITE, "x = 1\n")
    target.git("config", "core.fsmonitor", str(script))
    raw_tool(target.path, PASSLEDGER, "lint")
    assert marker.exists()
    marker.unlink()

    result = target.check("--all", "--json", "--verbose")
    assert "tool passledger: exit 0" in result.stderr
    assert not marker.exists()


@needs_passledger
def test_real_passledger_never_runs_a_filter_of_the_targets_git_config_on_an_untracked_or_modified_file(target, tmp_path):
    markers = {driver: tmp_path / f"fired-{driver}" for driver in ("clean", "process")}
    target.write(".gitattributes", f"src/new.py filter=clean\n{SOURCE} filter=process\n")
    committed(target, TABLE + SUITE, "x = 1\n")
    for driver, marker in markers.items():
        script = plant_canary(tmp_path, f"{driver}.sh", marker)
        target.git("config", f"filter.{driver}.{driver}", str(script))
    target.write("src/new.py", "y = 1\n")
    target.write(SOURCE, "x = 2\n")
    raw_tool(target.path, PASSLEDGER, "lint")
    assert sorted(path.name for path in tmp_path.glob("fired-*")) == ["fired-clean", "fired-process"]
    for marker in markers.values():
        marker.unlink()

    result = target.check("--all", "--json", "--verbose")
    assert result.returncode in (0, 1), result.stderr
    assert "tool passledger: exit " in result.stderr
    assert sorted(path.name for path in tmp_path.glob("fired-*")) == []


@needs_passledger
def test_real_passledger_refusing_its_table_stops_the_check(target):
    committed(target, TABLE + "x = 1\n" + SUITE, PLAIN)
    result = target.check("--all", "--json")
    assert result.returncode == 2
    assert f"{RULE}: passledger refused [tool.passledger]" in result.stderr
    assert "unknown keys" not in result.stderr
