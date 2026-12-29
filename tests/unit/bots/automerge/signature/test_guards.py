import pytest
import yaml

from tests.unit.bots.automerge.signature.test_outputs import ASKED
from tests.unit.bots.automerge.test_signature import MERGE, VERIFIED, clean

UNLIKE = "steps.s.outputs.verified != 'true'"
STOP = {"if": UNLIKE, "run": "echo no\nexit 1"}


@pytest.mark.parametrize(
    "condition",
    [
        UNLIKE,
        "${{ " + UNLIKE + " }}",
        "!(steps.s.outputs.verified == 'true')",
        f"success() && {UNLIKE}",
        f"!cancelled() && {UNLIKE}",
        f"always() && ({UNLIKE} || github.actor == 'x')",
    ],
)
def test_guard_step_that_fails_unless_the_answer_is_true_keeps_the_merge_away(condition: str):
    assert clean(ASKED, {**STOP, "if": condition}, {"run": MERGE}, files={})


@pytest.mark.parametrize("condition", ["success()", "${{ success() }}", "always()", "!cancelled()", "true", "success() || failure()", "always() || github.actor == 'x'", "github.actor == 'x' || success()"])
def test_check_step_that_runs_in_every_job_that_goes_well_keeps_the_merge_away(condition: str):
    assert clean({"if": condition, "run": VERIFIED}, {"run": MERGE}, files={})
    action = {"runs": {"using": "composite", "steps": [{"if": condition, "run": VERIFIED, "shell": "bash"}]}}
    assert clean({"uses": "./check"}, {"run": MERGE}, files={"check/action.yml": yaml.safe_dump(action)})


@pytest.mark.parametrize("condition", ["false", "failure()", "cancelled()", "github.actor == 'x'", "success() && github.actor == 'x'", "steps.none.outputs.go == 'yes'", "'success()' == 'true'", "'success()' != 'success()'", "always() && github.actor == 'x'", "always() == 'always'"])
def test_check_step_that_may_stay_out_keeps_nothing_away(condition: str):
    assert not clean({"if": condition, "run": VERIFIED}, {"run": MERGE}, files={})


@pytest.mark.parametrize(
    ("condition", "holds"),
    [
        ("inputs.x   ==\n 'a b'", True),
        ("${{ inputs.x == 'a b' }}", True),
        ("inputs.x == 'a  b'", False),
        ("inputs.x == 'a\tb'", False),
        ("inputs.x == 'a b '", False),
    ],
)
def test_check_step_counts_only_under_the_condition_of_the_merge_itself(condition: str, holds: bool):
    assert clean({"if": "inputs.x == 'a b'", "run": VERIFIED}, {"if": condition, "run": MERGE}, files={}) is holds


@pytest.mark.parametrize(
    ("guard", "condition", "holds"),
    [
        ("inputs.x == 'a'", "inputs.x == 'a' && inputs.y", True),
        ("inputs.x == 'a'", "inputs.y && inputs.x=='a' && github.ref", True),
        ("inputs.x == 'a'", "(inputs.x == 'a') && inputs.y", True),
        ("inputs.x && inputs.y", "inputs.y && inputs.z && inputs.x", True),
        ("always() && inputs.x", "inputs.x", True),
        ("inputs.x || inputs.y", "(inputs.x || inputs.y) && inputs.z", True),
        ("inputs.x == 'a'", "inputs.x == 'b' && inputs.y", False),
        ("inputs.x == 'a b'", "inputs.x == 'a  b' && inputs.y", False),
        ("inputs.x && inputs.y", "inputs.x && inputs.z", False),
        ("inputs.x", "inputs.x || inputs.y", False),
        ("inputs.x", "inputs.x && inputs.y || inputs.z", False),
        ("inputs.x", "!(inputs.x && inputs.y)", False),
        ("inputs.x", "(inputs.x) && inputs.y || (inputs.z)", False),
        ("inputs.x || inputs.y", "inputs.x || inputs.y && inputs.z", False),
        ("inputs.x", "always() && inputs.x && inputs.y", False),
        ("inputs.x", "text ${{ inputs.x && inputs.y }}", False),
        ("env.X == 'a'", "env.X == 'a' && inputs.y", False),
        ("failure() && inputs.x", "inputs.x", False),
        ("github.actor == 'x'", "github.actor == 'x' && inputs.y", True),
        ("github.action == '__run'", "github.action == '__run' && inputs.y", False),
        ("github.action_status == 'success'", "github.action_status == 'success' && inputs.y", False),
        ("github['action'] == '__run'", "github['action'] == '__run'", False),
        ("contains(toJSON(github), 'x')", "contains(toJSON(github), 'x') && inputs.y", False),
    ],
)
def test_check_step_counts_where_the_merge_asks_for_all_it_asks_for(guard: str, condition: str, holds: bool):
    assert clean({"if": guard, "run": VERIFIED}, {"if": condition, "run": MERGE}, files={}) is holds


def test_blanks_of_a_literal_behind_an_escaped_quote_count():
    check = {"if": "inputs.x == 'it''s  b'", "run": VERIFIED}
    assert clean(check, {"if": "inputs.x  == 'it''s  b'", "run": MERGE}, files={})
    assert not clean(check, {"if": "inputs.x == 'it''s b'", "run": MERGE}, files={})


@pytest.mark.parametrize(
    ("guard", "merge"),
    [
        ({**STOP, "if": f"{UNLIKE} && github.actor != 'x'"}, {}),
        ({**STOP, "if": "steps.s.outputs.verified == 'false'"}, {}),
        ({**STOP, "if": "steps.other.outputs.verified != 'true'"}, {}),
        ({**STOP, "if": f"failure() && {UNLIKE}"}, {}),
        ({**STOP, "if": f"text {'${{ ' + UNLIKE + ' }}'}"}, {}),
        ({**STOP, "continue-on-error": True}, {}),
        ({**STOP, "run": "echo no"}, {}),
        (STOP, {"if": "always()"}),
        (STOP, {"if": "!cancelled()"}),
    ],
)
def test_guard_step_that_may_not_run_or_not_stop_the_job_proves_nothing(guard: dict, merge: dict):
    assert not clean(ASKED, guard, {"run": MERGE, **merge}, files={})


def test_guard_step_behind_the_merge_or_in_an_action_after_it_proves_nothing():
    steps = [{**step, "shell": "bash"} for step in (ASKED, STOP)]
    files = {"check/action.yml": yaml.safe_dump({"runs": {"using": "composite", "steps": steps}})}
    assert clean({"uses": "./check"}, {"run": MERGE}, files=files)
    assert not clean({"run": MERGE}, {"uses": "./check"}, files=files)
    assert not clean(ASKED, {"run": MERGE}, STOP, files={})
