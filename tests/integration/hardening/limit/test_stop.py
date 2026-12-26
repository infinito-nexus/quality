import json
import os
import shutil

import pytest

from tests.integration.hardening.limit.support import (
    HELD_RULE,
    NO_TOOL,
    RUFF_RULE,
    SECONDS,
    SHELL_RULE,
    environment,
    finished,
    hanging_tools,
    held_argv,
    left,
    pids,
)
from tests.integration.support import (
    edit_yaml,
    launcher_argv,
    path_with,
    rules_copy,
)
from tests.unit.stubs import install_stub

LIMIT = ("--check-seconds", str(SECONDS))
MESSAGE = f"quality: error: stopped at the limit of {SECONDS} seconds, so no finding is reported; still open: "
MODES = {"staged": ("--staged",), "base": ("--base", "main"), "all": ("--all",), "online": ("--all", "--online")}
HIDDEN = "held\u2028\u0085\u200f.py"
ESCAPED = "held\\u2028\\x85\\u200f.py"
FINDING = "import os\nx = eval(input())\n"


def filled(target, mode: str, *names: str) -> None:
    target.start_feature("base" if mode == "base" else "staged")
    for name in names:
        target.write(name, FINDING)
    target.advance("base" if mode == "base" else "staged")


@pytest.mark.parametrize("mode", MODES)
def test_a_rule_that_never_ends_is_named_with_its_file_in_every_mode(target, tmp_path, mode):
    filled(target, mode, "a.py", "held.py", "z.py")
    result = finished(held_argv(NO_TOOL, *MODES[mode], *LIMIT), target, environment(tmp_path / "tmp", os.environ["PATH"]))
    assert (result.returncode, result.stdout) == (2, "")
    assert result.stderr == f"{MESSAGE}rule {HELD_RULE} at held.py\n"
    assert list((tmp_path / "tmp").iterdir()) == []


def test_two_tools_that_never_end_are_named_and_leave_no_process(target, tmp_path):
    filled(target, "staged", "a.py", "b.py")
    target.write("run.sh", "#!/bin/sh\necho hi\n")
    target.stage()
    pidfiles = hanging_tools(tmp_path / "shims", "ruff", "shellcheck")
    argv = launcher_argv("check", "--staged", *LIMIT, "--json", "--rule", RUFF_RULE, "--rule", SHELL_RULE)
    result = finished(argv, target, environment(tmp_path / "tmp", path_with(tmp_path / "shims")))
    assert left([pid for pidfile in pidfiles for pid in pids(pidfile)], 1) == []
    assert result.returncode == 2, result.stderr
    stopped = json.loads(result.stdout)["stopped"]
    assert stopped["seconds"] == SECONDS
    assert sorted(stopped["open"], key=str) == [{"tool": "ruff", "files": 2}, {"tool": "shellcheck", "files": 1}]
    assert "tool ruff with 2 file(s)" in result.stderr
    assert "tool shellcheck with 1 file(s)" in result.stderr


def test_a_rule_and_a_tool_open_together_are_both_named_and_both_ended(target, tmp_path):
    filled(target, "staged", "held.py")
    pidfile = tmp_path / "tool.pid"
    result = finished(held_argv(str(pidfile), "--staged", *LIMIT), target, environment(tmp_path / "tmp", os.environ["PATH"]))
    assert left(pids(pidfile), 1) == []
    assert result.returncode == 2
    assert result.stderr == f"{MESSAGE}rule {HELD_RULE} at held.py, tool sh\n"


def test_a_git_call_that_never_ends_is_named_and_ended(target, tmp_path):
    filled(target, "staged", "a.py")
    pidfile = tmp_path / "git.pid"
    install_stub(tmp_path / "shims", "git", "shell/held-git.sh", {"git": shutil.which("git"), "pidfile": pidfile})
    argv = launcher_argv("check", "--staged", *LIMIT, "--rule", HELD_RULE)
    result = finished(argv, target, environment(tmp_path / "tmp", path_with(tmp_path / "shims")))
    assert left(pids(pidfile), 1) == []
    assert (result.returncode, result.stderr) == (2, f"{MESSAGE}tool git\n")


def test_a_stopped_scan_prints_no_finding_and_leaves_the_sarif_file_as_it_was(target, tmp_path):
    filled(target, "all", "a.py")
    pidfiles = hanging_tools(tmp_path / "shims", "shellcheck")
    target.write("run.sh", "#!/bin/sh\necho $1\n")
    target.stage()
    earlier = tmp_path / "out.sarif"
    earlier.write_text("earlier", encoding="utf-8")
    argv = launcher_argv("check", "--all", *LIMIT, "--sarif", str(earlier), *target.rule_args(()))
    result = finished(argv, target, environment(tmp_path / "tmp", path_with(tmp_path / "shims")))
    assert left(pids(pidfiles[0]), 1) == []
    assert (result.returncode, result.stdout) == (2, "")
    assert result.stderr.startswith(MESSAGE)
    assert earlier.read_text(encoding="utf-8") == "earlier"


def test_a_file_name_nobody_can_see_is_escaped_in_the_message_and_the_document(target, tmp_path):
    filled(target, "staged", HIDDEN)
    result = finished(held_argv(NO_TOOL, "--staged", "--json", *LIMIT), target, environment(tmp_path / "tmp", os.environ["PATH"]))
    assert result.returncode == 2
    assert result.stderr.splitlines() == [f"{MESSAGE}rule {HELD_RULE} at {ESCAPED}"]
    [line] = result.stdout.splitlines()
    assert line.isascii()
    assert json.loads(line) == {"stopped": {"seconds": SECONDS, "open": [{"rule": HELD_RULE, "file": HIDDEN}]}}


def test_a_tool_past_its_own_shorter_timeout_ends_with_its_own_message(target, tmp_path):
    filled(target, "staged", "a.py")
    [pidfile] = hanging_tools(tmp_path / "shims", "ruff")
    rules = rules_copy(tmp_path / "rules")
    edit_yaml(rules / "tools.yml", lambda tools: tools["ruff"].update(timeout=1))
    argv = launcher_argv("check", "--staged", "--rules", str(rules), "--rule", RUFF_RULE)
    result = finished(argv, target, environment(tmp_path / "tmp", path_with(tmp_path / "shims")))
    assert left(pids(pidfile), 1) == []
    assert result.returncode == 2
    assert result.stderr == "quality: error: ruff exceeded its timeout of 1 s and was killed on a.py\n"
