import pytest

from tests.integration.support import findings_of_rule, report

WORKFLOW = ".github/workflows/ci.yml"

CASES = [
    (
        "coding.apt-no-retries",
        "Dockerfile",
        "FROM debian:12.8\nRUN apt-get install -y curl\n",
        "FROM debian:12.8\nRUN apt-get -o Acquire::Retries=3 install -y curl\n",
        2,
    ),
    (
        "coding.dockerfile-arg-scope",
        "Dockerfile",
        "FROM debian:12.8 AS build\nARG BASE\nFROM ${BASE}\n",
        "ARG BASE\nFROM debian:12.8 AS build\nFROM ${BASE}\n",
        3,
    ),
    (
        "coding.workflow-missing-file",
        WORKFLOW,
        "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps:\n      - run: bash base/gone.sh\n",
        "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps:\n      - run: bash base/held.sh\n",
        6,
    ),
    ("coding.workflow-missing-file", "Makefile", "show:\n\tcat .github/workflows/gone.yml\n", "show:\n\tcat fixtures/.github/workflows/gone.yml\n", 2),
    (
        "coding.compose-build-host-network",
        "compose.yml",
        "services:\n  a:\n    build:\n      context: .\n      network: host\n",
        "services:\n  a:\n    network_mode: host\n    build: .\n",
        5,
    ),
    (
        "coding.compose-bind-missing",
        "compose.yml",
        "services:\n  a:\n    image: a:1\n    volumes:\n      - ./gone:/a\n",
        "services:\n  a:\n    image: a:1\n    volumes:\n      - ./compose.yml:/a\n",
        5,
    ),
    (
        "coding.compose-override-undefined",
        "a/compose.override.yml",
        "services:\n  a:\n    tty: true\n",
        "services:\n  a:\n    image: a:1\n",
        2,
    ),
    ("coding.compose-bare-dollar", "compose.yml.j2", "{% if a %}\ncommand: ^a$\n{% endif %}\n", "command: ^{{ 'a$' }}$$\n", 2),
    ("coding.apt-no-retries", "Dockerfile", "FROM debian:12.8\nRUN apt-get update\n", "FROM debian:12.8\n# RUN apt-get update\n", 2),
    (
        "coding.download-no-retry",
        "run.sh",
        "#!/bin/bash\ncurl -fsSL https://example.org/a.tgz -o a.tgz\n",
        "#!/bin/bash\ncurl --retry-all-errors -fsSL https://example.org/a.tgz -o a.tgz\n",
        2,
    ),
    (
        "coding.download-no-retry",
        "run.sh",
        "#!/bin/bash\nwget https://example.org/a.tgz\n",
        "#!/bin/bash\nwget --tries=3 https://example.org/a.tgz\n",
        2,
    ),
    ("coding.env-value-whitespace", "roles/a/templates/env.j2", "A=1\nB= two\n", "A=1\nB=two\n", 2),
    ("coding.env-value-whitespace", "roles/a/templates/env.j2", "A=1 \n", "A=1\n", 1),
    ("coding.env-value-whitespace", "roles/a/templates/env.j2", "A =1\n", "# A = 1 \n{# B= #}\n\n", 1),
    ("coding.env-value-whitespace", "roles/a/templates/other.j2", "A= 1\n", "A=1\n", False),
    ("coding.env-unquoted-words", "roles/a/templates/env.j2", "A=1\nB={{ names | join(' ') }}\n", "A=1\nB=\"{{ names | join(' ') }}\"\n", 2),
    ("coding.env-unquoted-words", "roles/a/templates/env.j2", "B={{ names | join(' ') }}\n", "B={{ names | join(',') }}\n", 1),
    ("coding.env-unquoted-words", "roles/a/templates/other.j2", "B={{ names | join(' ') }}\n", "B=1\n", False),
    (
        "security.deprecated-http-header",
        "nginx.conf",
        'events {}\nhttp {\n  add_header X-XSS-Protection "1; mode=block";\n}\n',
        'events {}\nhttp {\n  add_header Content-Security-Policy "default-src self";\n}\n',
        3,
    ),
    ("coding.import-both-forms", "a.py", "import os\nfrom os import path\n", "import os\nfrom sys import path\n", 1),
    ("coding.all-imported-name", "pkg/__init__.py", 'from b import Cls\n__all__ = ["Cls"]\n', 'from b import Cls\n__all__ = ["Cls"]\n\n\nclass Cls:\n    pass\n', 2),
    ("coding.all-imported-name", "tests/__init__.py", 'from b import Cls\n__all__ = ["Cls"]\n', "x = 1\n", False),
    ("coding.all-imported-name", "pkg/__init__.py", 'from b import helper\n__all__ = ["helper"]\n', "x = 1\n", False),
    ("coding.mixed-tuple-return", "a.py", "def f(x):\n    if x:\n        return 1, 2\n    return 1, 2, 3\n", "def f(x):\n    if x:\n        return 1, 2\n    return 3, 4\n", 1),
    ("coding.unused-local", "a.py", "def f():\n    a = 1\n", "def f():\n    a = 1\n    return a\n", 2),
    (
        "security.apt-stale-lists",
        "Dockerfile",
        "FROM debian:12.8\nRUN apt-get update \\\n && apt-get install -y curl \\\n && rm -rf /var/lib/apt/lists/*\n",
        "FROM debian:12.8\nRUN rm -rf /var/lib/apt/lists/* \\\n && apt-get update \\\n && apt-get install -y curl\n",
        2,
    ),
    (
        "security.apt-stale-lists",
        "Dockerfile",
        "FROM debian:12.8\nRUN rm -rf /var/lib/apt/lists/* && apt-get -o Acquire::Check-Valid-Until=false update\n",
        "FROM debian:12.8\nRUN rm -rf /var/lib/apt/lists/* && apt-get update\nRUN apt-get install -y curl\n",
        2,
    ),
]


def test_a_readme_not_spelled_in_capitals_is_a_convention_finding(target):
    for path in ("Readme.md", "docs/readme.md", "docs/README.md", "docs/readmes.md", "README.md", "docs/todo.md", "TODO.md"):
        target.write(path, "# a\n")
    target.stage()
    found = findings_of_rule(target.check("--staged", "--json"), "convention.upper-case-readme")
    assert found == [("Readme.md", None), ("docs/readme.md", None), ("docs/todo.md", None)]


def test_markdown_links_and_code_spans_are_judged_against_the_tree(target):
    target.write("docs/guide.md", "# Guide\n\n[back](../README.md) and [gone](missing.md)\n")
    target.write("README.md", "# Title\n\nSee `docs/` or [guide](docs/guide.md) or `src/run.py`.\n")
    target.write("docs/README.md", "# Docs\n")
    target.write("src/run.py", "x = 1\n")
    target.write("template.md.j2", "[gone](missing.md) and `docs/`\n")
    target.stage()
    result = target.check("--staged", "--json")
    assert findings_of_rule(result, "clean.markdown-broken-link") == [("docs/guide.md", 3)]
    assert findings_of_rule(result, "clean.markdown-unlinked-path") == [("README.md", 3)]


def cancel_workflows(always: str, cancel: str) -> dict:
    """
    Args:
        always: The `if:` of the job in the called workflow.
        cancel: The `cancel-in-progress` value of the caller.

    Returns:
        A caller workflow that calls ./.github/workflows/callee.yml, and the callee.
    """
    return {
        ".github/workflows/caller.yml": f"on: push\nconcurrency:\n  group: g\n  cancel-in-progress: {cancel}\njobs:\n  run:\n    uses: ./.github/workflows/callee.yml\n",
        ".github/workflows/callee.yml": f"on: workflow_call\njobs:\n  done:\n    if: {always}\n    runs-on: ubuntu-24.04\n    steps: []\n  other:\n    runs-on: ubuntu-24.04\n    steps: []\n",
        ".github/workflows/alone.yml": "on: push\njobs:\n  a:\n    if: always()\n    runs-on: ubuntu-24.04\n    steps: []\n",
    }


@pytest.mark.parametrize(
    ("always", "cancel", "expected"),
    [
        ("always()", "true", [(".github/workflows/callee.yml", 4)]),
        ("always()", "false", []),
        ("${{ !cancelled() }}", "true", []),
        ("${{ always() && needs.x.result == 'failure' }}", "${{ github.event_name == 'push' }}", [(".github/workflows/callee.yml", 4)]),
    ],
    ids=["reached", "not-cancelled", "cancelled-guard", "expression"],
)
def test_cancel_always_reaches_only_workflows_a_cancel_can_reach(target, always, cancel, expected):
    for path, text in cancel_workflows(always, cancel).items():
        target.write(path, text)
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "coding.workflow-cancel-always") == expected


def calling(level: str) -> str:
    return f"on: push\njobs:\n  scan:\n    permissions:\n      contents: {level}\n    uses: ./.github/workflows/callee.yml\n"


def called(level: str) -> str:
    return f"on: workflow_call\npermissions:\n  contents: {level}\njobs:\n  build:\n    runs-on: ubuntu-24.04\n    timeout-minutes: 5\n    steps: []\n"


@pytest.mark.parametrize("mode", ["--staged", "--all"])
def test_a_caller_with_too_few_rights_is_reported_with_the_rights_it_needs(target, mode):
    rule = "coding.workflow-caller-rights"
    target.write(WORKFLOW, calling("read"))
    target.write(".github/workflows/callee.yml", called("write"))
    target.stage()
    result = target.check(mode, "--rule", rule, "--json")
    assert findings_of_rule(result, rule) == [(WORKFLOW, 6)]
    assert report(result)["notes"][-3:] == [
        f"{rule}: {WORKFLOW}:6 job scan gives too few rights: job build of .github/workflows/callee.yml asks for contents: write; let job scan say",
        "    permissions:",
        "      contents: write",
    ]
    target.write(WORKFLOW, calling("write"))
    target.stage()
    assert findings_of_rule(target.check(mode, "--rule", rule, "--json"), rule) == []


@pytest.mark.parametrize(("before", "expected"), [("read", [(WORKFLOW, 6)]), ("write", [])], ids=["raised", "known"])
def test_a_called_workflow_that_asks_for_more_reports_the_caller_nobody_touched(target, before, expected):
    rule = "coding.workflow-caller-rights"
    target.write(WORKFLOW, calling("read"))
    target.write(".github/workflows/callee.yml", called(before))
    target.commit()
    target.write(".github/workflows/callee.yml", called("write") + "  # changed\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--rule", rule, "--json"), rule) == expected


def test_a_caller_with_too_few_rights_can_be_waived_at_its_line(target):
    rule = "coding.workflow-caller-rights"
    waived = calling("read").replace("callee.yml\n", f"callee.yml  # nocheck: {rule} -- the token of the app is used instead\n")
    target.write(WORKFLOW, waived)
    target.write(".github/workflows/callee.yml", called("write"))
    target.stage()
    result = target.check("--staged", "--rule", rule, "--json")
    assert findings_of_rule(result, rule) == []
    assert report(result)["nocheck"] == [{"path": WORKFLOW, "line": 6, "rule": rule}]


def test_a_download_in_a_bounded_retry_loop_is_retried(target):
    loop = "#!/bin/bash\nfor n in 3 2 1 0; do\n  curl -fsSL -o out.tgz https://example.org/a.tgz && exit 0\n  sleep 2\ndone\n"
    plain = "#!/bin/bash\nfor f in a b; do\n  curl -fsSL -o out.tgz https://example.org/a.tgz\n  sleep 2\ndone\n"
    target.write("loop.sh", loop)
    target.write("plain.sh", plain)
    target.write("probe.sh", "#!/bin/bash\ncurl -fsS -o /dev/null https://example.org/\nwget -qO- https://example.org/\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "coding.download-no-retry") == [("plain.sh", 3)]


def test_a_compose_image_that_a_build_produces_pins_nothing(target):
    target.write("compose.yml", "services:\n  a:\n    image: local-node\n    build: .\n  b:\n    image: nginx\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "version.image-pin-class") == [("compose.yml", 6)]


def test_deprecated_headers_are_found_only_in_header_directives(target):
    target.write("nginx.conf", "events {}\nhttp {\n  add_header X-Frame-Options DENY;\n  # X-XSS-Protection is gone\n}\n")
    target.write("site.conf.j2", "Header always set X-Download-Options noopen\nHeader set Referrer-Policy no-referrer\n")
    target.write("notes.py", "ADD = 'add_header X-Frame-Options DENY'\n")
    target.write(".htaccess", "Header unset X-Frame-Options\nheader set X-Frame-Options DENY\n")
    waiver = "# nocheck: security.deprecated-http-header -- the embedding client reads no policy"
    target.write("held.conf", f"add_header X-Frame-Options DENY; {waiver}\n")
    target.write("site.tmpl", "add_header X-Frame-Options DENY;\n")
    target.stage()
    found = findings_of_rule(target.check("--staged", "--json"), "security.deprecated-http-header")
    assert found == [(".htaccess", 2), ("nginx.conf", 3), ("site.conf.j2", 1), ("site.tmpl", 1)]


def test_a_workflow_input_is_named_on_the_page_of_its_kind(target):
    folder = "docs/contributing/tools/github/actions"
    text = "on: push\nenv:\n  A: ${{ secrets.GITHUB_TOKEN }}\n  B: ${{ secrets.HELD || secrets.LOST }}\n  C: ${{ vars.LOST }}\njobs: {}\n"
    target.write(WORKFLOW, text)
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "coding.workflow-input-undocumented") == []
    target.write(f"{folder}/secrets.md", "# Secrets\n\n`HELD` signs.\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "coding.workflow-input-undocumented") == [(WORKFLOW, 4)]
    target.write(f"{folder}/configuration.md", "# Variables\n\nNone.\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "coding.workflow-input-undocumented") == [(WORKFLOW, 4), (WORKFLOW, 5)]


def test_a_repository_turns_the_readme_convention_off(target):
    target.write("Readme.md", "# a\n")
    target.write(".quality/conventions.yml", "disabled: [convention.upper-case-readme]\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "convention.upper-case-readme") == []


@pytest.mark.parametrize("case", CASES, ids=[f"{case[0]}-{index}" for index, case in enumerate(CASES)])
def test_a_core_rule_hits_its_line_and_not_the_control(target, case):
    rule, path, hit, clean, line = case
    target.write("base/held.sh", "#!/bin/bash\ntrue\n")
    target.write("base/compose.yml", "services:\n  base:\n    image: base:1\n")
    target.write(path, hit)
    target.stage()
    expected = [] if line is False else [(path, line)]
    assert findings_of_rule(target.check("--staged", "--json"), rule) == expected
    target.write(path, clean)
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), rule) == []


@pytest.mark.parametrize(
    "rule",
    [
        "coding.dockerfile-arg-scope",
        "coding.compose-build-host-network",
        "coding.compose-bind-missing",
        "coding.compose-override-undefined",
        "coding.compose-bare-dollar",
    ],
)
def test_a_folder_waives_a_core_rule(target, rule):
    _, path, hit, _, line = next(case for case in CASES if case[0] == rule)
    target.write("base/held.sh", "#!/bin/bash\ntrue\n")
    target.write("base/compose.yml", "services:\n  base:\n    image: base:1\n")
    target.write(path, hit)
    target.write(f"waived/{path}", hit)
    target.write("waived/.nocheck", f"# nocheck: {rule} -- generated upstream\n")
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), rule) == [(path, line)]
