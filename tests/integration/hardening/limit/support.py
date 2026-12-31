import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from tests.integration.support import SRC, Target
from tests.unit.stubs import install_stub

PROGRAM = Path(__file__).with_name("held_check.py")
HELD_RULE = "clean.file-lines"
RUFF_RULE = "coding.unused-import"
SHELL_RULE = "coding.shell-lint"
NO_TOOL = "-"
SECONDS = 2
START_SECONDS = 60


def held_argv(pidfile: str, *args: str) -> list:
    """
    Args:
        pidfile: Where the tool beside the rule writes the ids of its
            processes, or NO_TOOL.
        args: Arguments of `quality check`.

    Returns:
        The command of a check whose HELD_RULE never ends on a file named
        `held*`.
    """
    return [sys.executable, "-B", str(PROGRAM), pidfile, "check", *args, "--rule", HELD_RULE]


def environment(scratch: Path, path_value: str) -> dict:
    scratch.mkdir(exist_ok=True)
    return {"PATH": path_value, "TMPDIR": str(scratch), "XDG_STATE_HOME": str(scratch / "state"), "PYTHONPATH": str(SRC)}


def finished(argv: list, target: Target, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=target.path, env=env, capture_output=True, encoding="utf-8", timeout=START_SECONDS, check=False)


def hanging_tools(shims: Path, *tools: str) -> list:
    """
    Args:
        shims: Folder the stubs go into.
        tools: Tools that never end, each with a program of its own in its
            group.

    Returns:
        The file each one writes the id of that program to.
    """
    pidfiles = [shims / f"{tool}.pid" for tool in tools]
    for tool, pidfile in zip(tools, pidfiles, strict=True):
        install_stub(shims, tool, "shell/tool.sh", {"background": pidfile})
    return pidfiles


def pids(pidfile: Path) -> list:
    """
    Args:
        pidfile: A file a held program writes the ids of its processes to.

    Returns:
        Those ids, once they are there.
    """
    deadline = time.monotonic() + START_SECONDS
    while not (pidfile.is_file() and (found := pidfile.read_text(encoding="ascii").split())):
        assert time.monotonic() < deadline, "the program never started"
        time.sleep(0.02)
    return [int(pid) for pid in found]


def processes() -> dict:
    """
    Returns:
        The id of each process to that of its parent and its state, read with
        `ps`, which Linux and macOS both have.
    """
    listed = subprocess.run(["ps", "-axo", "pid=,ppid=,stat="], capture_output=True, encoding="utf-8", timeout=START_SECONDS, check=True).stdout
    rows = [line.split() for line in listed.splitlines()]
    return {int(pid): (int(parent), state) for pid, parent, state in rows}


def runs(pid: int) -> bool:
    known = processes()
    return pid in known and not known[pid][1].startswith("Z")


def left(found: list, seconds: float) -> list:
    """
    Args:
        found: Process ids.
        seconds: The time they have to end.

    Returns:
        Those that still run after it, which are ended here.
    """
    deadline = time.monotonic() + seconds
    while any(map(runs, found)) and time.monotonic() < deadline:
        time.sleep(0.02)
    alive = [pid for pid in found if runs(pid)]
    for pid in alive:
        os.kill(pid, signal.SIGKILL)
    return alive
