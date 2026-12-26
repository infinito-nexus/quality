import pytest

from quality.adapters.builtin import run_builtin
from quality.generic.workflows import fork_heads
from tests.unit.deep.support import bound_of, snapshot_of
from tests.unit.delivery.support import rows
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

CHECKOUT = "security.workflow-fork-checkout"
WORKFLOW = ".github/workflows/ci.yml"
HEAD = "${{ github.event.pull_request.head.sha }}"
GATE = "  fork-trust-gate:\n    steps: [{run: ./trusted.sh}]\n"
STEPS = f"    steps:\n      - uses: actions/checkout@v7\n        with: {{ref: '{HEAD}'}}\n"
ON_TARGET = "on: pull_request_target\n"


def lines(root, text: str) -> list:
    return [line for _path, line in rows(root, CHECKOUT, {WORKFLOW: text}, [WORKFLOW])]


@pytest.mark.parametrize(
    ("job", "expected"),
    [
        ("    needs: fork-trust-gate\n", []),
        ("    needs: [scope, fork-trust-gate]\n    if: needs.scope.outputs.run == 'true'\n", []),
        ("    needs: scope\n", [9]),
        ("    needs: [scope, fork-trust-gate]\n    if: ${{ always() }}\n", [10]),
        ("    needs: fork-trust-gate\n    if: '!Cancelled( )'\n", [10]),
        ("    needs: fork-trust-gate\n    if: success() || github.actor == 'a'\n", [10]),
        ("", [8]),
    ],
    ids=["gated", "gated-with-condition", "other-job", "always", "cancelled", "own-status", "alone"],
)
def test_a_job_that_waits_for_the_trust_gate_may_check_out_the_fork(tmp_path, job, expected):
    assert lines(tmp_path, f"{ON_TARGET}jobs:\n{GATE}  build:\n{job}{STEPS}") == expected


@pytest.mark.parametrize(
    ("gate", "expected"),
    [
        ("", [7]),
        ("  fork-trust-gate: {}\n", [8]),
        ("  fork-trust-gate: {uses: ./.github/workflows/gate.yml}\n", [8]),
        (f"{GATE}    continue-on-error: true\n", [10]),
        (f"{GATE}    continue-on-error: false\n", []),
        ("  fork-trust-gate:\n    steps: [{run: ./trusted.sh, continue-on-error: '${{ true }}'}]\n", [9]),
        ("  fork-trust-gate:\n    steps: [{run: ./trusted.sh, continue-on-error: False}, {run: ./log.sh}]\n", []),
    ],
    ids=["none", "empty", "called", "soft", "strict", "soft-step", "strict-step"],
)
def test_a_gate_that_stands_nowhere_or_may_fail_guards_nothing(tmp_path, gate, expected):
    assert lines(tmp_path, f"{ON_TARGET}jobs:\n{gate}  build:\n    needs: fork-trust-gate\n{STEPS}") == expected


def test_the_gate_covers_its_jobs_and_no_other(tmp_path):
    gated = f"  build:\n    name: 🛡️ ärger\n    needs: fork-trust-gate\n{STEPS}"
    assert lines(tmp_path / "after", f"{ON_TARGET}jobs:\n{GATE}{gated}  test:\n{STEPS}") == [14]
    assert lines(tmp_path / "above", f"{ON_TARGET}env: {{REF: '{HEAD}'}}\njobs:\n{GATE}{gated}") == [2]
    assert lines(tmp_path / "row", f"{ON_TARGET}jobs:\n{GATE}  a: {{needs: fork-trust-gate, env: {{A: '{HEAD}'}}}}\n") == []
    flow = f"  {{fork-trust-gate: {{steps: [run: a]}}, a: {{needs: fork-trust-gate, env: {{A: '{HEAD}'}}}}, b: {{env: {{A: '{HEAD}'}}}}}}\n"
    assert lines(tmp_path / "flow", f"{ON_TARGET}jobs:\n{flow}") == [3]


def test_steps_a_job_without_the_gate_shares_are_not_gated(tmp_path):
    shared = STEPS.replace("steps:", "steps: &steps")
    gated = f"  build:\n    needs: fork-trust-gate\n{shared}"
    assert lines(tmp_path / "own", f"{ON_TARGET}jobs:\n{GATE}{gated}") == []
    assert lines(tmp_path / "shared", f"{ON_TARGET}jobs:\n{GATE}{gated}  test:\n    steps: *steps\n") == [9]


def test_an_environment_the_whole_workflow_shares_is_not_gated(tmp_path):
    gated = f"  build:\n    needs: fork-trust-gate\n    env: &head {{REF: '{HEAD}'}}\n"
    free = "  test:\n    steps:\n      - uses: actions/checkout@v7\n        with: {ref: '${{ env.REF }}'}\n"
    assert lines(tmp_path / "own", f"{ON_TARGET}jobs:\n{GATE}{gated}{free}") == []
    assert lines(tmp_path / "all", f"{ON_TARGET}jobs:\n{GATE}{gated}{free}env: *head\n") == [7]


def test_every_use_of_the_fork_is_named_once_per_line(tmp_path):
    used = f"  first:\n    env: {{A: '{HEAD}', B: '{HEAD}'}}\n  build:\n{STEPS}"
    assert lines(tmp_path, f"{ON_TARGET}jobs:\n{used}") == [4, 8]


def test_a_trigger_below_the_jobs_counts_too(tmp_path):
    jobs = f"jobs:\n{GATE}  build:\n{STEPS}"
    assert lines(tmp_path / "open", f"{jobs}{ON_TARGET}") == [7]
    assert lines(tmp_path / "gated", f"{jobs.replace('build:', 'build:' + chr(10) + '    needs: fork-trust-gate')}{ON_TARGET}") == []
    assert lines(tmp_path / "other", f"{jobs}on: pull_request\n") == []


def test_a_workflow_in_another_encoding_is_judged(tmp_path):
    text = f"{ON_TARGET}jobs:\n  build:\n{STEPS}"
    snapshot = snapshot_of(tmp_path, {WORKFLOW: text})
    (tmp_path / WORKFLOW).write_text(text, encoding="utf-16")
    assert [hit.line for hit in run_builtin(bound_of(CHECKOUT, "builtin", {WORKFLOW: "workflow"}), snapshot, {})] == [6]


def test_a_workflow_no_parser_reads_is_judged_as_text(tmp_path):
    assert lines(tmp_path, f"{ON_TARGET}jobs: [\n{GATE}  build:\n    needs: fork-trust-gate\n{STEPS}") == [9]


def many_jobs(size: int) -> str:
    return GATE + "".join(f"  a{n}: {{needs: fork-trust-gate, env: {{A: '{HEAD}'}}}}\n" for n in range(size))


def one_job_often(size: int) -> str:
    keys = "".join(f"    k{n}: {n}\n" for n in range(size))
    return f"{GATE}  a: &job\n    needs: fork-trust-gate\n{keys}" + "".join(f"  b{n}: *job\n" for n in range(size))


def one_condition_often(size: int) -> str:
    first = f"{GATE}  a: {{needs: &needs [{'x, ' * size}y], if: &if '{'a ' * size}'}}\n"
    return first + "".join(f"  b{n}: {{needs: *needs, if: *if}}\n" for n in range(size))


def one_step_often(size: int) -> str:
    keys = ", ".join(f"k{n}: 0" for n in range(size))
    return f"  fork-trust-gate:\n    steps: [&step {{{keys}}}{', *step' * size}]\n  a: {{needs: fork-trust-gate}}\n"


@pytest.mark.parametrize("build", [many_jobs, one_job_often, one_condition_often, one_step_often])
def test_a_hostile_workflow_takes_linear_time(build):
    def judged(text: bytes) -> None:
        fork_heads(text, ["fork-trust-gate"])

    assert min(slowdowns(judged, 300, lambda size: f"{ON_TARGET}jobs:\n{build(size)}".encode())) < SLOWDOWN_LIMIT
