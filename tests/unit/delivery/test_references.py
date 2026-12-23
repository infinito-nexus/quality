import time
from pathlib import Path

import pytest

from quality.adapters.builtin import run_builtin
from quality.generic.delivery.references import Workflow
from tests.unit.deep.support import bound_of, snapshot_of
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

RULE = "coding.workflow-missing-file"
FIXTURES = Path(__file__).parents[1] / "fixtures" / "delivery"
WORKFLOW = ".github/workflows/scripts.yml"
SIZE = 200_000
SECONDS = 10
TREE = {
    ".github/workflows/manual.yml": "on: workflow_dispatch\n",
    ".github/workflows/reusable.yml": "on: workflow_call\n",
    ".github/actions/held/action.yml": "runs: {}\n",
    "scripts/run.sh": "true\n",
    "scripts/.gitignore": "made/\n",
    "web/lib/app.js": "\n",
    "web/lib/other.js": "\n",
    "lib/a.js": "\n",
}


def rows(root, path: str, kind: str, text: str) -> list:
    snapshot = snapshot_of(root, {**TREE, path: text})
    return [hit.line for hit in run_builtin(bound_of(RULE, "builtin", {path: kind}), snapshot, {})]


def test_a_workflow_names_only_scripts_and_actions_of_the_repository(tmp_path):
    text = (FIXTURES / "scripts.yml").read_text(encoding="utf-8")
    assert rows(tmp_path, WORKFLOW, "workflow", text) == [10, 13, 15, 16, 36, 41]


@pytest.mark.parametrize(
    ("line", "stale"),
    [
        ("yq .on .github/workflows/manual.yml", False),
        ("yq .on .github/workflows/gone.yml", True),
        ('yq .on "${ROOT}/.github/workflows/gone.yml"', True),
        ("yq .on ../../.github/workflows/gone.yml", True),
        ("yq .on fixtures/.github/workflows/gone.yml", False),
        ("curl https://github.com/other/name/blob/main/.github/workflows/gone.yml", False),
        ("gh api repos/${SLUG}/actions/workflows/gone.yml/runs", True),
        ("gh api repos/other/name/actions/workflows/gone.yml/runs", False),
        ("gh api -X POST repos/$SLUG/actions/workflows/reusable.yml/dispatches", True),
        ("gh api -X POST repos/$SLUG/actions/workflows/manual.yml/dispatches", False),
        ("gh workflow run manual.yml -f a=b", False),
        ("gh workflow run reusable.yml", True),
        ("gh workflow run gone.yml", True),
        ("gh workflow run gone.yml --repo other/name", False),
        ("gh workflow run gone.yml \\\n  -f a=b \\\n  --repo other/name", False),
        ("gh workflow run gone.yml \\\n-R other/name", False),
        ("gh workflow run gone.yml \\\n  -f a=b\ngh run list -R other/name", True),
        ('source "${SCRIPT_DIR}/run.sh"', False),
        ('source "${SCRIPT_DIR}/../lib/a.js"', False),
        ('. "$SCRIPT_DIR/gone.sh"', True),
        ('source "${OTHER}/gone.sh"', False),
        ('[ -f "${SCRIPT_DIR}/gone.sh" ] && source "${SCRIPT_DIR}/gone.sh"', False),
        ('test -e $SCRIPT_DIR/gone.sh && . "$SCRIPT_DIR/gone.sh"', False),
        ('[ -f "$SCRIPT_DIR/run.sh" ] && . "$SCRIPT_DIR/gone.sh"', True),
    ],
)
def test_a_script_names_only_workflows_and_helpers_of_the_repository(tmp_path, line, stale):
    assert rows(tmp_path, "scripts/ci.sh", "shell", f"set -e\n{line}\n") == ([2] if stale else [])


@pytest.mark.parametrize(
    ("line", "stale"),
    [
        ("echo a | tee scripts/gone.sh", False),
        ("echo a | tee -a scripts/gone.sh", False),
        ("curl --output=scripts/gone.sh https://example.org", False),
        ("curl -oscripts/gone.sh https://example.org", False),
        ("echo a >scripts/gone.sh", False),
        ("touch scripts/gone.sh", False),
        ("[[ -x scripts/gone.sh ]]", False),
        ("ls tee; scripts/gone.sh", True),
        ("run --output-dir scripts/gone.sh", True),
    ],
)
def test_a_script_a_step_writes_or_tests_for_is_not_missing(tmp_path, line, stale):
    text = f"on: push\njobs:\n  a:\n    steps:\n      - run: |\n          {line}\n          bash scripts/gone.sh\n"
    assert rows(tmp_path, WORKFLOW, "workflow", text) == ([6, 7] if stale else [])


def test_steps_an_alias_shares_are_judged_for_every_job(tmp_path):
    steps = "      - uses: actions/checkout@v4\n        with: {repository: other/tools}\n      - run: scripts/gone.sh\n      - uses: ./gone\n"
    text = f"on: push\njobs:\n  a:\n    steps: &s\n{steps}  b:\n    steps: *s\n"
    assert rows(tmp_path, WORKFLOW, "workflow", text) == []
    assert rows(tmp_path / "own", WORKFLOW, "workflow", text.replace("with: {repository: other/tools}", "with: {fetch-depth: 0}")) == [7, 8]


def shared_folder(size: int) -> str:
    return f"x: &p '{'a/' * size}'\non: push\njobs:\n  a:\n    steps:\n" + "      - {uses: actions/checkout@v4, with: {path: *p}}\n" * size


def shared_step(size: int) -> str:
    step = "{uses: actions/checkout@v4, " + "".join(f"k{number}: a, " for number in range(size)) + "}"
    return f"x: &s {step}\non: push\njobs:\n" + "".join(f"  j{number}: {{steps: [*s]}}\n" for number in range(size))


@pytest.mark.parametrize("build", [shared_folder, shared_step])
def test_what_aliases_share_is_read_once(build):
    assert Workflow(WORKFLOW, build(10)).jobs
    assert min(slowdowns(lambda text: Workflow(WORKFLOW, text), 60, build)) < SLOWDOWN_LIMIT


def test_a_template_may_belong_to_another_repository(tmp_path):
    assert rows(tmp_path, "scripts/ci.sh.tmpl", "shell", "cat .github/workflows/gone.yml\n") == []


@pytest.mark.parametrize(
    "run",
    [
        "a/" * (SIZE // 2),
        "scripts/gone.sh " * (SIZE // 16),
        "gh workflow run a" * (SIZE // 17),
        ".github/workflows/a.yml" * (SIZE // 23),
        "> " * (SIZE // 2),
        "[ -f " * (SIZE // 5),
        "tee -a " * (SIZE // 7),
        "[" + " " * SIZE,
    ],
    ids=["folders", "scripts", "dispatches", "references", "targets", "tests", "tee", "blanks"],
)
def test_a_hostile_workflow_takes_linear_time(tmp_path, run):
    started = time.monotonic()
    rows(tmp_path, WORKFLOW, "workflow", f"on: push\njobs:\n  a:\n    steps:\n      - run: |\n          {run}\n")
    rows(tmp_path, WORKFLOW, "workflow", "jobs: " + "[" * SIZE)
    assert time.monotonic() - started < SECONDS
