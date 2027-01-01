import os
import signal
import subprocess
import sys
import time

import pytest

from quality.limit.answer import Answer
from quality.limit.board import BOARD
from quality.limit.guard import guarded
from tests.integration.hardening.limit.support import left, pids
from tests.unit.needs import CHILDREN

DONE = Answer(0, "done", None, None)


def test_the_time_before_the_clock_runs_does_not_count():
    def work() -> Answer:
        time.sleep(1.2)
        BOARD.begin()
        return DONE

    assert guarded(work, 1, False) == DONE


@pytest.mark.needs(CHILDREN)
def test_a_process_nobody_told_of_yet_is_ended_with_the_run(tmp_path):
    pidfile = tmp_path / "pid"

    def work() -> Answer:
        BOARD.begin()
        tool = subprocess.Popen(["sleep", "60"], start_new_session=True)
        pidfile.write_text(str(tool.pid), encoding="ascii")
        time.sleep(60)
        return DONE

    answer = guarded(work, 1, False)
    assert left(pids(pidfile), 1) == []
    assert answer.code == 2
    assert answer.error.endswith("still open: no rule and no tool")


def test_a_step_that_hears_no_signal_is_ended_with_an_interrupted_run(tmp_path):
    pidfile = tmp_path / "pid"

    def work() -> Answer:
        signal.pthread_sigmask(signal.SIG_BLOCK, signal.valid_signals())
        pidfile.write_text(str(os.getpid()), encoding="ascii")
        os.kill(os.getppid(), signal.SIGINT)
        time.sleep(60)
        return DONE

    with pytest.raises(KeyboardInterrupt):
        guarded(work, None, False)
    assert left(pids(pidfile), 1) == []


def test_a_caller_that_ignores_ended_children_gets_the_answer():
    before = signal.signal(signal.SIGCHLD, signal.SIG_IGN)
    try:
        assert guarded(lambda: DONE, None, False) == DONE
    finally:
        signal.signal(signal.SIGCHLD, before)


def test_a_check_that_cannot_end_after_its_answer_is_ended_at_the_limit(monkeypatch):
    def work() -> Answer:
        BOARD.begin()
        _reader, writer = os.pipe()
        monkeypatch.setattr(sys, "stdout", os.fdopen(writer, "w", 1 << 22))
        sys.stdout.write("x" * (1 << 21))
        return DONE

    began = time.monotonic()
    answer = guarded(work, 1, False)
    assert answer.code == 2
    assert "stopped at the limit of 1 seconds" in answer.error
    assert time.monotonic() - began < 30


def test_a_check_somebody_kills_is_no_clean_one(tmp_path):
    pidfile = tmp_path / "pid"

    def work() -> Answer:
        tool = subprocess.Popen(["sleep", "60"], start_new_session=True)
        pidfile.write_text(str(tool.pid), encoding="ascii")
        with BOARD.group(tool.pid, "sleep"):
            os.kill(os.getpid(), signal.SIGKILL)
        return DONE

    answer = guarded(work, None, False)
    assert left(pids(pidfile), 1) == []
    assert answer == Answer(2, None, "quality: error: the check ended without an answer: signal 9 ended it", None)


def test_a_system_without_waitid_gets_the_answer_and_the_limit(monkeypatch):
    def endless() -> Answer:
        BOARD.begin()
        time.sleep(60)
        return DONE

    monkeypatch.delattr(os, "waitid", raising=False)
    assert guarded(lambda: DONE, None, False) == DONE
    assert guarded(endless, 1, False).code == 2
