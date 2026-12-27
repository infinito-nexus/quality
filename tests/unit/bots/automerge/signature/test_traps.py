import re

import pytest

from quality.bots.automerge.workflows import NO_VERDICT, TRAPPED
from tests.unit.bots.automerge.signature.test_answers import judged
from tests.unit.bots.automerge.support import APPROVED, job_of
from tests.unit.bots.automerge.test_signature import (
    ENV,
    MERGE,
    VERIFIED,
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
        ("trap 'exit $?' DEBUG", "exit $?"),
        ("trap 'exit $?' \"$signal\"", "exit $?"),
        ("trap 'exit 0' ERR", "exit 0"),
    ],
)
def test_trap_that_can_end_a_failed_check_well_is_named_as_the_reason(trap: str, named: str):
    script = f"{trap}\n{VERIFIED}"
    assert judged(script, {}) == {False}
    (reason,) = signatures({**job_of(APPROVED, {"run": script}, {"run": MERGE}), "env": ENV}, files={})
    assert reason == f'step 2 of job "job0" {NO_VERDICT}, {TRAPPED % named}'


def test_lines_shown_for_a_trap_repair_it():
    job = job_of(APPROVED, {"run": f"trap 'rm -f answer; exit 0' EXIT\n{VERIFIED}"}, {"run": MERGE})
    (reason,) = signatures({**job, "env": ENV}, files={})
    first, last = re.findall(r"`([^`]+)`", reason)
    job["steps"][0]["run"] = f"trap '{first}; rm -f answer; {last}' EXIT\n{VERIFIED}"
    assert signatures({**job, "env": ENV}, files={}) == []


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
    assert judged(script, {}) == {holds}
