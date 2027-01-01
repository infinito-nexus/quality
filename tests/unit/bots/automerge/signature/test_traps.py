import re

import pytest

from quality.bots.automerge.jobs.workflows import NO_VERDICT, SENT, TRAPPED
from tests.unit.bots.automerge.signature.test_answers import judged
from tests.unit.bots.automerge.support import APPROVED, job_of
from tests.unit.bots.automerge.test_signature import (
    ENV,
    MERGE,
    VERIFIED,
    clean,
    signatures,
)

SAVED = 'cleanup() {\n  status=$?\n  rm -f answer\n  exit "$status"\n}'


@pytest.mark.parametrize(
    "script",
    [
        f"{SAVED}\ntrap cleanup EXIT\n{VERIFIED}",
        f"trap cleanup EXIT\n{SAVED}\n{VERIFIED}",
        f"{SAVED}\ntrap cleanup EXIT INT TERM\n{VERIFIED}",
        f"{SAVED}\ntrap cleanup ERR\n{VERIFIED}",
        f"trap 'code=$?; rm -f answer; exit $code' EXIT\n{VERIFIED}",
        f"trap 'exit $?' EXIT\n{VERIFIED}",
        f"trap -- 'exit $?' EXIT\n{VERIFIED}",
        f"trap 'rm -f answer; exit 1' ERR\n{VERIFIED}",
        f"leave() {{ local code=$?; if [ \"$code\" -ne 0 ]; then echo no; fi; exit \"$code\"; }}\ntrap leave EXIT\n{VERIFIED}",
        f"leave() {{ local code=$?; rm -f answer; return \"$code\"; }}\ntrap leave EXIT\n{VERIFIED}",
    ],
)
def test_trap_that_ends_with_the_status_it_started_with_hides_no_failure(script: str):
    assert judged(script, {}) == {True}


@pytest.mark.parametrize(
    ("trap", "named"),
    [
        ("trap 'rm -f answer; exit 0' EXIT", "rm -f answer; exit 0"),
        ("leave() { rm -f answer; exit 0; }\ntrap leave EXIT", "leave"),
        ("trap leave EXIT\nleave() { rm -f answer; exit 0; }", "leave"),
        ('leave() { rm -f answer; exit "$?"; }\ntrap leave EXIT', "leave"),
        ('leave() { rm -f answer; status=$?; exit "$status"; }\ntrap leave EXIT', "leave"),
        ('leave() { local status; status=$?; exit "$status"; }\ntrap leave EXIT', "leave"),
        ('leave() { status=$?; status=0; exit "$status"; }\ntrap leave EXIT', "leave"),
        ('leave() { status=$?; if [ -f x ]; then exit 0; fi; exit "$status"; }\ntrap leave EXIT', "leave"),
        ("trap 'exit 0' ERR", "exit 0"),
        ("trap 'exec rm -f answer' EXIT", "exec rm -f answer"),
        ("trap -- 'exit 0' EXIT", "exit 0"),
        ("trap -- 'exit 0' ERR", "exit 0"),
        ("trap -- leave EXIT\nleave() { rm -f answer; exit 0; }", "leave"),
    ],
)
def test_trap_that_can_end_a_failed_check_well_is_named_as_the_reason(trap: str, named: str):
    script = f"{trap}\n{VERIFIED}"
    assert clean({"run": f"{script}\n{MERGE}"}, files={}) is True
    (reason,) = signatures({**job_of(APPROVED, {"run": script}, {"run": MERGE}), "env": ENV}, files={})
    assert reason == f'step 2 of job "job0" {NO_VERDICT}, {TRAPPED % named}'


def test_lines_shown_for_a_trap_repair_it():
    job = job_of(APPROVED, {"run": f"trap 'rm -f answer; exit 0' EXIT\n{VERIFIED}"}, {"run": MERGE})
    (reason,) = signatures({**job, "env": ENV}, files={})
    first, last = re.findall(r"`([^`]+)`", reason)
    job["steps"][0]["run"] = f"trap '{first}; rm -f answer; {last}' EXIT\n{VERIFIED}"
    assert signatures({**job, "env": ENV}, files={}) == []


@pytest.mark.parametrize(
    ("body", "signals", "rest"),
    [
        ("cleanup", "EXIT INT PIPE", ""),
        ("cleanup", "EXIT USR1", ""),
        ("cleanup", "EXIT INT TERM", "\n(sleep 9; kill -TERM $$) &"),
        ("code=$?; exit $code", "TERM PIPE", ""),
        ("cleanup", "INT", "\npkill -INT -P $$"),
        ("exit $?", "DEBUG", ""),
        ("exit $?", '"$signal"', ""),
    ],
)
def test_signals_shown_for_a_trap_that_keeps_the_status_repair_it(body: str, signals: str, rest: str):
    def job(given: str) -> dict:
        script = f"{SAVED}\ntrap '{body}' {given}{rest}\nuntil {VERIFIED}; do sleep 5; done"
        return {**job_of(APPROVED, {"run": script}, {"run": MERGE}), "env": ENV}

    (reason,) = signatures(job(signals), files={})
    assert reason == f'step 2 of job "job0" {NO_VERDICT}, {SENT % body}'
    assert signatures(job(" ".join(re.findall(r"`([^`]+)`", reason))), files={}) == []


def test_trap_that_ends_well_whatever_its_signals_are_is_told_to_keep_the_status():
    for signals in ("EXIT PIPE", "USR1", "EXIT TERM"):
        (reason,) = signatures({**job_of(APPROVED, {"run": f"trap 'exit 0' {signals}\n{VERIFIED}"}, {"run": MERGE}), "env": ENV}, files={})
        assert reason == f'step 2 of job "job0" {NO_VERDICT}, {TRAPPED % "exit 0"}'


def test_trap_that_hides_a_failure_is_no_reason_of_its_own_where_nothing_asks_github():
    (reason,) = signatures({**job_of(APPROVED, {"run": f"trap 'exit 0' EXIT\n{MERGE}"}), "env": ENV}, files={})
    assert f"{NO_VERDICT}: put `[ " in reason and TRAPPED % "exit 0" in reason


@pytest.mark.parametrize(
    "steps",
    [
        [{"run": "trap 'exit 0' EXIT\ndate"}, {"run": f"{VERIFIED} || true"}, {"run": MERGE}],
        [{"run": "trap 'exit 0' EXIT\ndate"}, {"run": f"{MERGE}\n{VERIFIED}"}],
        [{"run": f"trap 'exit 0' EXIT\n{VERIFIED} || true"}, {"run": MERGE}],
    ],
)
def test_trap_that_changes_nothing_is_not_named_and_the_lines_are_shown(steps: list):
    (reason,) = signatures({**job_of(APPROVED, *steps), "env": ENV}, files={})
    assert f"{NO_VERDICT}: put `[ " in reason
    assert "because the trap" not in reason


def test_trap_of_the_step_that_asks_is_named_and_not_the_one_of_another_step():
    steps = [{"run": "trap 'exit 0' EXIT\ndate"}, {"run": f"trap 'rm -f x; exit 0' EXIT\n{VERIFIED}"}, {"run": MERGE}]
    (reason,) = signatures({**job_of(APPROVED, *steps), "env": ENV}, files={})
    assert reason == f'step 3 of job "job0" {NO_VERDICT}, {TRAPPED % "rm -f x; exit 0"}'


def test_trap_of_a_step_inside_an_action_is_named():
    action = f"runs:\n  using: composite\n  steps:\n    - shell: bash\n      run: |\n        trap 'exit 0' EXIT\n        {VERIFIED}\n"
    (reason,) = signatures({**job_of(APPROVED, {"uses": "./act"}, {"run": MERGE}), "env": ENV}, files={"act/action.yml": action})
    assert reason == f'step 2 of job "job0" {NO_VERDICT}, {TRAPPED % "exit 0"}'


def test_trap_may_set_a_variable_at_any_time():
    sent = f"set +e\ntrap 'state=yes' USR1\nstate=no\n{VERIFIED}\nkill -USR1 $$\n[ \"$state\" = yes ] || exit 1"
    assert judged(sent, {}) == {False}
    for signal in ("ERR", "DEBUG", "USR1"):
        script = f"set +e\nstate=no\ntrap 'state=yes' {signal}\n{VERIFIED}\n[ \"$state\" = yes ] || exit 1"
        assert judged(script, {}) == {False}
    assert judged(f"code=0\ntrap 'code=$?; exit $code' EXIT\n{VERIFIED} || code=1\n[ \"$code\" = 0 ]", {}) == {True}


@pytest.mark.parametrize(("sent", "holds"), [("(sleep 9; kill -TERM $$) &\n", False), ("", True)])
def test_status_a_trap_keeps_is_a_good_one_when_the_script_sends_the_signal_itself(sent: str, holds: bool):
    script = f"trap 'code=$?; exit $code' TERM\n{sent}until {VERIFIED}; do sleep 5; done"
    assert clean({"run": script}, {"run": MERGE}, files={}) is holds
    assert clean({"run": f"{script}\n{MERGE}"}, files={})


ENDING_WELL = f"trap 'exit 0' EXIT\n{VERIFIED} || exit 1"
ON_ERROR = "set -eE\ntrap 'exit 0' ERR"


@pytest.mark.parametrize(
    "script",
    [
        f"({ENDING_WELL})",
        f"found=$({ENDING_WELL})",
        f"date | {{ {ENDING_WELL}; }}",
        f"check() {{ {ENDING_WELL}; }}\n(check)",
        f"{ON_ERROR}\n({VERIFIED})",
        "ci/check.sh",
        "bash ci/check.sh",
    ],
)
def test_shell_inside_the_script_that_a_trap_ends_well_keeps_nothing_away(script: str):
    assert judged(script, {"ci/check.sh": f"#!/bin/bash\n{ENDING_WELL}\n"}) == {False}


@pytest.mark.parametrize("script", [ENDING_WELL, f"trap 'exit 0' TERM\n{VERIFIED}", f"trap 'exit 0' ERR\n{VERIFIED}", f"leave() {{ exit 0; }}\ntrap leave ERR\n{VERIFIED}", f"trap leave EXIT\nleave() {{ rm -f answer; exit 0; }}\n{VERIFIED}", f"check() {{ {ENDING_WELL}; }}\ncheck", ". ci/check.sh"])
def test_trap_that_ends_a_failed_check_well_keeps_only_the_rest_of_its_script_away(script: str):
    files = {"ci/check.sh": f"{ENDING_WELL}\n"}
    assert clean({"run": f"{script}\n{MERGE}"}, files=files)
    assert not clean({"run": script}, {"run": MERGE}, files=files)


def test_merge_or_output_of_a_script_that_a_trap_ends_well_is_no_proof():
    assert not clean({"run": f"trap '{MERGE}; exit 0' EXIT\n{VERIFIED} || exit 1"}, files={})
    skip = f"{VERIFIED} || echo skip=true >> \"$GITHUB_OUTPUT\""
    for trap, holds in (("", True), ("trap 'exit 0' EXIT\n", False)):
        steps = [{"id": "s", "run": f"{trap}test -f x\n{skip}"}, {"if": "steps.s.outputs.skip != 'true'", "run": MERGE}]
        assert clean(*steps, files={}) is holds


@pytest.mark.parametrize(
    ("script", "holds"),
    [
        ("trap 'set +e' ERR", False),
        ("trap 'set +e' DEBUG", False),
        ("trap 'set +e' TERM", False),
        ("loose() { set +e; }\ntrap loose ERR", False),
        ("loose() { set +e; }\n$NAME", False),
        ("trap 'set +e' EXIT", True),
        ("trap 'echo no' ERR", True),
    ],
)
def test_shell_that_a_trap_or_an_unknown_command_may_let_go_on_after_a_failure_proves_nothing(script: str, holds: bool):
    assert clean({"run": f"{script}\n{VERIFIED}\n{MERGE}"}, files={}) is holds


@pytest.mark.parametrize("trap", [f"{SAVED}\ntrap cleanup EXIT INT TERM", "trap 'exit $?' TERM"])
@pytest.mark.parametrize("call", ["(\n%s\n) || exit 1", "answer=$(\n%s\n) || exit 1", "date | (\n%s\n) || exit 1", "check() (\n%s\n)\ncheck || exit 1", "ci/check.sh || exit 1"])
def test_shell_inside_the_script_that_a_signal_ends_well_lets_the_merge_behind_it_run(trap: str, call: str):
    for end, holds in (("exit 1", True), ("{ kill $BASHPID; sleep 1; exit 1; }", False)):
        inner = f"{trap}\n{VERIFIED} || {end}"
        script = f"{call.replace('%s', inner)}\n{MERGE}"
        assert clean({"run": script}, files={"ci/check.sh": f"#!/bin/bash\n{inner}\n"}) is holds


@pytest.mark.parametrize(
    ("trap", "named"),
    [
        ('trap "log $LEVEL; exit 0" EXIT', "log $LEVEL; exit 0"),
        ('trap "log ${LEVEL%x}; exit 0" EXIT', "log ${LEVEL%x}; exit 0"),
        ('trap "log $(date); exit 0" EXIT', "log $(date); exit 0"),
        ("trap 'log ${{ env.LEVEL }}; exit 0' EXIT", "log ${{ }}; exit 0"),
        ('trap "log ${{ env.LEVEL }}; exit 0" EXIT', "log ${{ }}; exit 0"),
        ('command trap -- "log   $LEVEL; exit 0" EXIT', "log $LEVEL; exit 0"),
        ("$TRAP 'exit 0' EXIT", "$TRAP exit 0 EXIT"),
        ("trap \"trap 'log $LEVEL; exit 0' EXIT\" EXIT", "trap 'log $LEVEL; exit 0' EXIT"),
        ("trap \"eval 'log $LEVEL; exit 0'\" EXIT", "eval 'log $LEVEL; exit 0'"),
        ("trap \"leave() { trap 'log $LEVEL; exit 0' EXIT; }; leave\" EXIT", "leave() { trap 'log $LEVEL; exit 0' EXIT; }; leave"),
    ],
)
def test_trap_is_shown_as_the_script_writes_it_and_no_value_of_a_variable(trap: str, named: str):
    env = {**ENV, "LEVEL": "loud", "TRAP": "trap"}
    (reason,) = signatures({**job_of(APPROVED, {"run": f"{trap}\n{VERIFIED}"}, {"run": MERGE}), "env": env}, files={})
    assert reason == f'step 2 of job "job0" {NO_VERDICT}, {TRAPPED % named}'


def test_trap_that_waits_for_a_signal_is_shown_as_the_script_writes_it():
    script = f'trap "log $LEVEL; exit" TERM\npkill -TERM -P $$\n{VERIFIED}'
    (reason,) = signatures({**job_of(APPROVED, {"run": script}, {"run": MERGE}), "env": {**ENV, "LEVEL": "loud"}}, files={})
    assert SENT % "log $LEVEL; exit" in reason
