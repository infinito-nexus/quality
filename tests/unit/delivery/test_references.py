import time
from pathlib import Path

import pytest

from quality.adapters.builtin import run_builtin
from tests.unit.deep.support import bound_of, snapshot_of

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
        ('source "${SCRIPT_DIR}/run.sh"', False),
        ('source "${SCRIPT_DIR}/../lib/a.js"', False),
        ('. "$SCRIPT_DIR/gone.sh"', True),
        ('source "${OTHER}/gone.sh"', False),
    ],
)
def test_a_script_names_only_workflows_and_helpers_of_the_repository(tmp_path, line, stale):
    assert rows(tmp_path, "scripts/ci.sh", "shell", f"set -e\n{line}\n") == ([2] if stale else [])


def test_a_template_may_belong_to_another_repository(tmp_path):
    assert rows(tmp_path, "scripts/ci.sh.tmpl", "shell", "cat .github/workflows/gone.yml\n") == []


@pytest.mark.parametrize(
    "run",
    ["a/" * (SIZE // 2), "scripts/gone.sh " * (SIZE // 16), "gh workflow run a" * (SIZE // 17), ".github/workflows/a.yml" * (SIZE // 23), "> " * (SIZE // 2), "[ -f " * (SIZE // 5)],
    ids=["folders", "scripts", "dispatches", "references", "targets", "tests"],
)
def test_a_hostile_workflow_takes_linear_time(tmp_path, run):
    started = time.monotonic()
    rows(tmp_path, WORKFLOW, "workflow", f"on: push\njobs:\n  a:\n    steps:\n      - run: |\n          {run}\n")
    rows(tmp_path, WORKFLOW, "workflow", "jobs: " + "[" * SIZE)
    assert time.monotonic() - started < SECONDS
