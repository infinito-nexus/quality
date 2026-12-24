import pytest

from tests.integration.rules.patterns.support import assert_hit_and_control
from tests.integration.support import findings_of_rule

PRIVATE = chr(0xE000)
WORKFLOW = ".github/workflows/ci.yml"

CASES = [
    (
        "security.workflow-fork-checkout",
        WORKFLOW,
        "on:\n  pull_request_target:\njobs:\n  a:\n    steps:\n      - uses: actions/checkout@v4\n"
        "        with:\n          ref: ${{ github.event.pull_request.head.sha }}\n",
        "on:\n  pull_request:\njobs:\n  a:\n    steps:\n      - uses: actions/checkout@v4\n"
        "        with:\n          ref: ${{ github.event.pull_request.head.sha }}\n",
        8,
    ),
    (
        "security.workflow-fork-checkout",
        WORKFLOW,
        "on:\n  pull_request_target:\njobs:\n  fork-trust-gate:\n    steps: [{run: ./trusted.sh}]\n  a:\n    steps:\n      - uses: actions/checkout@v4\n"
        "        with:\n          ref: ${{ github.event.pull_request.head.sha }}\n",
        "on:\n  pull_request_target:\njobs:\n  fork-trust-gate:\n    steps: [{run: ./trusted.sh}]\n  a:\n    needs: fork-trust-gate\n    steps:\n      - uses: actions/checkout@v4\n"
        "        with:\n          ref: ${{ github.event.pull_request.head.sha }}\n",
        10,
    ),
    ("security.sudo-preserve-env", "run.sh", "#!/bin/bash\nsudo -E make install\n", "#!/bin/bash\nsudo --preserve-env=PATH make install\n", 2),
    ("clean.private-use-char", "notes.md", f"# Notes\n\nA {PRIVATE} b.\n", "# Notes\n\nA b.\n", 3),
    ("coding.workflow-runner-latest", WORKFLOW, "jobs:\n  a:\n    runs-on: ubuntu-latest\n", "jobs:\n  a:\n    runs-on: ubuntu-24.04\n", 3),
    ("coding.shell-or-true", "run.sh", "#!/bin/bash\nrm -f x || true\n", "#!/bin/bash\n# rm -f x || true\nrm -f x\n", 2),
    ("coding.empty-except", "a.py", "try:\n    f()\nexcept Exception:\n    pass\n", "try:\n    f()\nexcept Exception:\n    g()\n", 3),
    ("coding.empty-except", "a.py", "try:\n    f()\n    g()\nexcept OSError:\n    pass\n", "try:\n    f()\n    g()\nexcept OSError:\n    h()\n", 4),
    ("coding.workflow-timeout", WORKFLOW, "jobs:\n  a:\n    timeout-minutes: 360\n", "jobs:\n  a:\n    timeout-minutes: 355\n", 3),
    ("coding.dockerfile-syntax-directive", "Dockerfile", "# syntax=docker/dockerfile:1\nFROM alpine:3.20\n", "FROM alpine:3.20\n", 1),
    ("coding.distro-codename-tag", "Dockerfile", "FROM debian:bookworm-slim\n", "FROM debian:12.8-slim\n", 1),
    ("coding.distro-codename-tag", "Dockerfile", "FROM --platform=linux/amd64 debian:Sid\n", "FROM --platform=linux/amd64 debian:sidecar\n", 1),
    ("coding.distro-codename-tag", "compose.yml", "services:\n  a:\n    image: postgres:9_jessie\n", "services:\n  a:\n    image: stretch/postgres:17.2\n", 3),
    ("coding.distro-codename-tag", "roles/a/meta/services.yml", "a:\n  - version: '3.14-forky'\n", "a:\n  - version: 3.14  # not forky\n", 2),
    ("coding.distro-codename-tag", "roles/a/defaults/main.yml", "python_tag: 3-slim-trixie\n", "python_tag: 3-slim\nsuite: trixie\n", 1),
    ("coding.distro-codename-tag", "a.yml", "image-tag: \"3-trixie-slim\" # pinned\n", "title_tag: stretch goals\nimage: localhost:5000/team-sid:1.0\n", 1),
    ("coding.distro-codename-tag", "c.yml", "a_tag: \"bookworm-{{ php_version }}\"\n", "a_tag: \"{{ php_version }}\"\n", 1),
    ("coding.distro-codename-tag", "d.yml", "a:\n  { \n    \"version\": \"trixie-slim\",\n  }\n", "a: {version: 13}\n", 3),
    ("coding.distro-codename-tag", "b.yml", "'tag': sid\n", "tags: sid\nimage: docker.io/a-sid\n", 1),
    ("coding.distro-codename-tag", "Containerfile", "ARG V\nFROM localhost:5000/a/b:${V}sid\n", "FROM localhost:5000/a-sid:3\n", 2),
    ("coding.distro-codename-tag", WORKFLOW, "env:\n  DEBIAN_VERSION: duke\n", "env:\n  DEBIAN_VERSION: '13'\n  CACHE_TAG: cache-busters\n", 2),
    ("coding.timeout-foreground", "a.py", "ARGV = ['timeout', '5', 'make']\n", "ARGV = ['timeout', '--foreground', '5', 'make']\nLIMIT = SPEC['timeout']\n", 1),  # nocheck: coding.timeout-foreground -- the rule's own hit fixture
    ("clean.line-reference", "notes.md", "# Notes\n\nSee [run](src/run.py#L12).\n", "# Notes\n\nSee [run](src/run.py) and [host](http://localhost:8080).\n", 3),
    ("clean.todo-without-link", "a.py", "x = 1\n# TODO drop this\n", "x = 1\n# TODO https://example.org/issues/1\n", 2),
    ("clean.todo-without-link", "run.sh", "#!/bin/bash\n# TODO(kevin) drop this\n", "#!/bin/bash\n# TODO(https://open.project.infinito.nexus/wp/12): drop this\n", 2),
    ("clean.default-value", "Dockerfile", "FROM alpine:3.20\nARG TAG=latest\n", 'FROM alpine:3.20\nARG TAG\nARG MODE=""\n', 2),
]


@pytest.mark.parametrize("case", CASES, ids=[case[0] for case in CASES])
def test_a_pattern_rule_hits_its_line_and_not_the_control(target, case):
    assert_hit_and_control(target, case)


def test_a_nocheck_waives_a_pattern_rule(target):
    target.write("run.sh", "#!/bin/bash\nrm -f x || true  # nocheck: coding.shell-or-true -- x may be absent\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "coding.shell-or-true") == []
