import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

from tests.integration.hardening.limit.support import (
    RUFF_RULE,
    START_SECONDS,
    environment,
    hanging_tools,
    held_argv,
    left,
    pids,
    processes,
)
from tests.integration.support import launcher_argv, path_with

GONE_SECONDS = 5


def started(argv: list, target, env: dict) -> subprocess.Popen:
    return subprocess.Popen(argv, cwd=target.path, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def held_by_a_tool(target, folder: Path) -> tuple:
    """
    Args:
        target: The repository.
        folder: Where the tool and the temporary files go.

    Returns:
        A running check whose tool never ends, and the file that names the
        processes of the tool.
    """
    target.write("a.py", "x = 1\n")
    target.stage()
    [pidfile] = hanging_tools(folder / "shims", "ruff")
    env = environment(folder / "tmp", path_with(folder / "shims"))
    return started(launcher_argv("check", "--staged", "--rule", RUFF_RULE), target, env), pidfile


def child_of(pid: int) -> int:
    [child] = [number for number, (parent, _state) in processes().items() if parent == pid]
    return child


def ended(check: subprocess.Popen, send, signum: int, pidfile) -> tuple:
    """
    Args:
        check: A running check.
        send: os.kill for a signal to it alone, or os.killpg for one to its
            whole group, as a terminal sends Ctrl-C.
        signum: That signal.
        pidfile: Where its tool writes its processes.

    Returns:
        The exit code and the processes of the run left after GONE_SECONDS.
    """
    family = [*pids(pidfile), child_of(check.pid)]
    try:
        begun = time.monotonic()
        send(check.pid, signum)
        code = check.wait(timeout=START_SECONDS)
        return code, left(family, begun + GONE_SECONDS - time.monotonic())
    finally:
        left([*family, check.pid], 0)


@pytest.mark.parametrize(("send", "signum", "code"), [(os.kill, signal.SIGINT, -signal.SIGINT), (os.killpg, signal.SIGINT, -signal.SIGINT), (os.kill, signal.SIGTERM, 128 + signal.SIGTERM)])
def test_an_interrupted_check_keeps_its_exit_code_and_leaves_nothing(target, tmp_path, send, signum, code):
    check, pidfile = held_by_a_tool(target, tmp_path)
    assert ended(check, send, signum, pidfile) == (code, [])
    assert list((tmp_path / "tmp").iterdir()) == []


@pytest.mark.parametrize(("send", "signum"), [(os.killpg, signal.SIGINT), (os.kill, signal.SIGKILL)])
def test_a_check_interrupted_inside_one_endless_step_leaves_nothing(target, tmp_path, send, signum):
    target.write("held.py", "x = 1\n")
    target.stage()
    pidfile = tmp_path / "tool.pid"
    check = started(held_argv(str(pidfile), "--staged"), target, environment(tmp_path / "tmp", os.environ["PATH"]))
    assert ended(check, send, signum, pidfile) == (-signum, [])
    assert list((tmp_path / "tmp").iterdir()) == []


def test_a_check_whose_first_process_is_killed_does_not_go_on_without_a_limit(target, tmp_path):
    check, pidfile = held_by_a_tool(target, tmp_path)
    assert ended(check, os.kill, signal.SIGKILL, pidfile) == (-signal.SIGKILL, [])


def test_a_check_started_with_a_blocked_signal_still_ends_with_its_first_process(target, tmp_path):
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, (signal.SIGIO,))
    try:
        check, pidfile = held_by_a_tool(target, tmp_path)
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
    assert ended(check, os.kill, signal.SIGKILL, pidfile) == (-signal.SIGKILL, [])
