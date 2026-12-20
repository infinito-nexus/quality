import pytest

from tests.integration.support import findings_of_rule

RULE = "coding.workflow-lint"
WORKFLOW = ".github/workflows/w.yml"
STEPS = "    steps:\n      - run: make test\n"
OWN_RUNNER = "on: push\njobs:\n  a:\n    runs-on: [self-hosted, gpu-big]\n" + STEPS
CONFIGS = {
    "none": ({}, [(WORKFLOW, 4)]),
    "labels": ({".github/actionlint.yaml": "self-hosted-runner:\n  labels: [gpu-big]\n"}, []),
    "yml": ({".github/actionlint.yml": "self-hosted-runner:\n  labels:\n    - gpu-*\n"}, []),
    "other-label": ({".github/actionlint.yaml": "self-hosted-runner:\n  labels: [cpu-small]\n"}, [(WORKFLOW, 4)]),
    "broken": ({".github/actionlint.yaml": "self-hosted-runner: [\n"}, [(WORKFLOW, 4)]),
}


@pytest.mark.parametrize("name", sorted(CONFIGS))
def test_the_repository_runner_labels_name_known_runners(target, name):
    files, expected = CONFIGS[name]
    target.write(WORKFLOW, OWN_RUNNER)
    for path, text in files.items():
        target.write(path, text)
    target.commit()
    assert findings_of_rule(target.check("--all", "--json"), RULE) == expected


def test_only_the_labels_of_the_repository_config_are_read(target):
    ignoring = "self-hosted-runner:\n  labels: [gpu-big]\npaths:\n  '**':\n    ignore: ['.*']\n"
    target.write(WORKFLOW, OWN_RUNNER + "      - uses: actions/checkout\n")
    target.write(".github/actionlint.yaml", ignoring)
    target.commit()
    assert findings_of_rule(target.check("--all", "--json"), RULE) == [(WORKFLOW, 7)]
