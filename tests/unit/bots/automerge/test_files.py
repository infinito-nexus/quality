import pytest

from quality.bots.automerge.files import PATTERN_LIMIT, Files
from quality.bots.automerge.jobs.workflows import NO_PIN
from tests.unit.bots.automerge.support import (
    APPROVED,
    LABELED,
    WORKFLOW,
    Side,
    job_of,
    judged,
    workflow,
)
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

LAND = "gh pr merge 5\n"
PYTHON = "import subprocess\n\nsubprocess.run(['gh', 'pr', 'merge', '5'])\n"
OTHER = "echo hello\n"
ACTION = "runs:\n  using: composite\n  steps:\n    - run: ./ci/land.sh\n      shell: bash\n"
BESIDE = ACTION.replace("./ci/land.sh", "${{ github.action_path }}/land.sh")


def reached(text: str, files: dict) -> set:
    return Files(Side(files)).reached(text)


def left_out(step: dict, files: dict) -> bool:
    """
    Args:
        step: The only step of a workflow.
        files: Path to text of the other tracked files.

    Returns:
        Whether the workflow counts as one that cannot merge, so nobody
        follows its commands.
    """
    text = workflow(LABELED, job_of(APPROVED, step))
    return not Files(Side({WORKFLOW: text, **files})).may_merge(text)


@pytest.mark.parametrize(
    ("step", "files"),
    [
        ({"run": "./ci/land.sh"}, {"ci/land.sh": LAND}),
        ({"run": "cd ci && ./land.sh"}, {"ci/land.sh": LAND}),
        ({"run": "ci/land"}, {"ci/land": f"#!/bin/sh\n{LAND}"}),
        ({"run": "./ci/first.sh"}, {"ci/first.sh": 'bash "$ROOT/ci/land.sh"\n', "ci/land.sh": LAND}),
        ({"run": 'name=land\n"ci/$name.sh"'}, {"ci/land.sh": LAND, "ci/other.sh": OTHER}),
        ({"env": {"NAME": "land"}, "run": 'bash "ci/${NAME}.sh"'}, {"ci/land.sh": LAND}),
        ({"run": "./ci/run.sh land"}, {"ci/run.sh": '"$(dirname "$0")/$1.sh"\n', "ci/land.sh": LAND}),
        ({"run": "python3 ci/land.py"}, {"ci/land.py": PYTHON}),
        ({"run": "python3 -m ci.land"}, {"ci/land.py": PYTHON}),
        ({"run": "module=ci.land\npython3 -m $module"}, {"ci/land/__main__.py": PYTHON}),
        ({"run": 'name=ci/other.sh\nif x; then name=ci/land.sh; fi\n"$name"'}, {"ci/land.sh": LAND, "ci/other.sh": OTHER}),
        ({"run": 'for name in ci/a.sh ci/land.sh b c d e f g h; do "$name"; done'}, {"ci/land.sh": LAND}),
        ({"run": 'land() { gh pr merge 5; }\nfor name in a land b c d e f g h; do "$name"; done'}, {}),
        ({"run": "node ci/land"}, {"ci/land.js": "await pulls.merge({})\n"}),
        ({"run": "cd ci\npython3 land"}, {"ci/land/__main__.py": PYTHON}),
        ({"uses": "./.github/actions/go"}, {".github/actions/go/action.yaml": ACTION, "ci/land.sh": LAND}),
        ({"uses": "./.github/actions/go/"}, {".github/actions/go/action.yml": BESIDE, ".github/actions/go/land.sh": LAND}),
        ({"run": "${{ github.workspace }}/ci/land.sh"}, {"ci/land.sh": LAND}),
        ({"run": "set -e \nci/land.sh"}, {"ci/land.sh": LAND}),
        ({"run": "set -e \nnode ci/land"}, {"ci/land.js": "await pulls.merge({})\n"}),
        ({"uses": "actions/github-script@v8", "with": {"script": "a() \nrequire(\"./ci/go\")()"}}, {"ci/go.js": "await pulls.merge({})\n"}),
        ({"uses": "actions/github-script@v8", "with": {"script": "require('./ci/go')()"}}, {"ci/go.js": "await pulls.merge({})\n"}),
    ],
)
def test_merge_behind_any_way_to_start_a_file_is_found(step: dict, files: dict):
    assert judged(workflow(LABELED, job_of(APPROVED, step)), files) == [((), (NO_PIN,))]


@pytest.mark.parametrize(
    ("step", "files"),
    [
        ({"run": "./ci/other.sh"}, {"ci/other.sh": OTHER, "ci/land.sh": LAND}),
        ({"run": "git diff $(git merge-base a b)"}, {}),
        ({"run": "cat docs/land.md"}, {"docs/land.md": LAND}),
        ({"run": "node ci/other.js"}, {"ci/other.js": "glob('./*')\n", "ci/land.sh": LAND}),
        ({"run": "python3 ci/sync.py"}, {"ci/sync.py": "subprocess.run(['git', 'merge', 'main'])\n"}),
        ({"uses": "./.github/actions/go"}, {".github/actions/go/action.yml": "runs:\n  using: node24\n  main: index.js\n"}),
    ],
)
def test_workflow_without_a_way_to_a_merge_is_left_out(step: dict, files: dict):
    assert left_out(step, files)


def test_step_nobody_can_read_counts_when_a_file_it_names_merges():
    text = workflow(LABELED, job_of(APPROVED, {"run": "./ci/land.sh \"$("}))
    assert judged(text, {"ci/land.sh": LAND}) == [((), (NO_PIN,))]
    assert judged(text, {"ci/land.sh": OTHER}) == []


def test_variable_names_past_the_limit_can_be_any_file():
    names = "".join(f'"$A/x{number}$B.sh"\n' for number in range(PATTERN_LIMIT + 1))
    assert left_out({"run": f'"$A/x$B.sh"\n{OTHER}'}, {"ci/land.sh": LAND})
    assert not left_out({"run": names}, {"ci/land.sh": LAND})


@pytest.mark.parametrize(
    "tree",
    [
        lambda size: ("ci/x.sh " * size, {f"ci/{place}/x.sh": OTHER for place in range(size)}),
        lambda size: ("x.sh", {f"ci/{place}/x.sh": "x.sh " * 20 for place in range(size)}),
        lambda size: ("ci/0/x.sh", {f"ci/{place}/x.sh": f"ci/{place + 1}/x.sh" for place in range(size)}),
        lambda size: ("x.sh", {f"ci/{place}/x.sh": f'"$A/{place}$B.sh"' for place in range(size)}),
        lambda size: (" ".join(f'"$A/{place}$B.sh"' for place in range(size)), {f"ci/{place}.sh": OTHER for place in range(size)}),
    ],
)
def test_search_for_files_grows_with_the_tree(tree):
    assert min(slowdowns(lambda sides: reached(*sides), PATTERN_LIMIT, tree)) < SLOWDOWN_LIMIT
