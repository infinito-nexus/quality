import math
import threading
from types import SimpleNamespace

import pytest

from quality import modes
from quality.agent.scratch import Scratch
from quality.bots import offline
from quality.limit import board as limit
from quality.limit.answer import Answer, decoded, stopped
from quality.limit.board import BOARD, DEFAULT_SECONDS, LONGEST_NAME, Board, Shown
from quality.options import Options


@pytest.mark.parametrize(("allowed", "lower", "seconds"), [(1800, None, 1800), (1800, 60, 60), (1800, 3000, 1800)])
def test_the_smaller_of_two_limits_counts(allowed, lower, seconds):
    board = Board()
    board.clear(lower)
    board.allow(allowed)
    assert board.seconds() == seconds


def half_a_minute(board: Board, monkeypatch) -> None:
    monkeypatch.setattr(limit.time, "monotonic", lambda: 100.0)
    board.begin()
    monkeypatch.setattr(limit.time, "monotonic", lambda: 130.0)


def test_the_time_left_follows_the_limit_of_the_run_once_its_clock_runs(monkeypatch):
    board = Board()
    assert board.left() == math.inf
    half_a_minute(board, monkeypatch)
    assert board.left() == DEFAULT_SECONDS - 30
    board.allow(1800)
    assert board.left() == 1770
    board.clear(10)
    assert board.left() == math.inf
    half_a_minute(board, monkeypatch)
    assert board.left() == -20


def test_the_clock_starts_once_the_databases_are_there(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(modes, "open_database", lambda *_arguments: seen.append(BOARD.left()))
    with Scratch("quality-", tmp_path) as scratch:
        modes.open_session(Options("staged", None, None, None, False, ".", None, None, False, False), scratch)
    assert seen == [math.inf]
    assert BOARD.left() <= DEFAULT_SECONDS


def test_the_open_steps_are_those_nobody_has_left():
    board = Board()
    with board.rule("a.rule"):
        with board.tool("semgrep", 9):
            with board.tool("semgrep", 4), board.group(4711, "python3"):
                assert board.read() == ([{"rule": "a.rule", "file": None}, {"tool": "semgrep", "files": 4}], [4711])
            assert board.read() == ([{"rule": "a.rule", "file": None}, {"tool": "semgrep", "files": 9}], [])
        with board.group(4712, "git"):
            assert board.read() == ([{"rule": "a.rule", "file": None}, {"tool": "git", "files": None}], [4712])
    assert board.read() == ([], [])


def test_the_steps_of_two_threads_stand_side_by_side():
    board = Board()
    inside, leave = threading.Event(), threading.Event()

    def other() -> None:
        with board.tool("ruff", 2):
            inside.set()
            leave.wait(30)

    thread = threading.Thread(target=other)
    with board.tool("rg", 1):
        thread.start()
        assert inside.wait(30)
        assert board.read()[0] == [{"tool": "rg", "files": 1}, {"tool": "ruff", "files": 2}]
        leave.set()
        thread.join()
        assert board.read()[0] == [{"tool": "rg", "files": 1}]


def test_a_loop_over_the_files_of_a_rule_shows_each_one_and_then_the_rule_alone():
    files = Shown(["a.py", "b.py"], "a.rule")
    with BOARD.rule("a.rule"):
        shown = [(path, BOARD.read()[0]) for path in files]
        assert shown == [(path, [{"rule": "a.rule", "file": path}]) for path in ("a.py", "b.py")]
        assert BOARD.read()[0] == [{"rule": "a.rule", "file": None}]


def test_a_name_longer_than_its_place_is_cut_and_leaves_the_other_steps_whole():
    longest = "\U0001f600" * limit.SIDE_BYTES
    with BOARD.group(4711, "git"):
        for path in Shown([longest], "a.rule"):
            steps, groups = BOARD.read()
            assert steps[1] == {"rule": "a.rule", "file": path[:LONGEST_NAME]}
            assert groups == [4711]
        assert BOARD.read()[0][1] == {"rule": "a.rule", "file": None}


def test_the_rules_on_bots_are_open_as_one_family(monkeypatch):
    seen = []
    monkeypatch.setattr(offline, "unjudged_ids", lambda _data, _repo: set())
    monkeypatch.setattr(offline, "hosted", lambda _repo: seen.append(BOARD.read()[0]))
    monkeypatch.setattr(offline, "off_github", lambda _data: [])
    monkeypatch.setattr(offline, "agent_hits", lambda *_arguments: [])
    monkeypatch.setattr(offline, "skill_hits", lambda *_arguments: [])
    runtime = SimpleNamespace(resources={"rules_dir": None})
    session = SimpleNamespace(collector=SimpleNamespace(runtime=runtime), data=None, repo=None)
    assert offline.bot_hits(session, SimpleNamespace(unjudged=set()), False, ()) == []
    assert seen == [[{"rule": "repo.bots.*", "file": None}]]
    assert BOARD.read()[0] == []


@pytest.mark.parametrize("sarif", [None, b"", b"a\nb"])
def test_an_answer_arrives_as_it_was_sent(sarif):
    answer = Answer(1, "a\nb\u2028\udc80", None, sarif)
    assert decoded(answer.encoded()) == answer


def test_a_run_stopped_between_two_steps_says_that_none_was_open():
    answer = stopped(600, [], False)
    assert (answer.code, answer.text, answer.sarif) == (2, None, None)
    assert answer.error.endswith("still open: no rule and no tool")
