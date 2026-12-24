import json

import pytest

from tests.integration.support import report

RULE = "clean.inline-shell-script"
TASKS = "roles/app/tasks/main.yml"
FILES = {
    TASKS: (
        "- name: one\n  ansible.builtin.shell: make build\n"
        "- name: fallback\n  ansible.builtin.shell: a | grep -q x || b\n"
        "- name: block\n  ansible.builtin.shell: |\n    set -eu\n    run\n"
        "- name: argv\n  ansible.builtin.command:\n    argv: [sh, -c, 'a && b || c']\n",
        [(TASKS, 6), (TASKS, 11)],
    ),
    "compose.yml": (
        "services:\n  app:\n    image: busybox:1.37\n    command: sh -c 'while true; do sleep 1; done'\n",
        [("compose.yml", 4)],
    ),
    "roles/app/tasks/kv.yml": (
        "- ansible.builtin.command: \"sh -c {{ kv_script | quote }}\"\n"
        "  vars:\n    kv_script: |\n      read key\n      case $key in a) x;; esac\n",
        [("roles/app/tasks/kv.yml", 3)],
    ),
    ".github/workflows/w.yml": (
        "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps:\n      - shell: bash\n        run: a; b\n",
        [],
    ),
}


def rule_findings(result) -> list:
    return [(item["path"], item["line"]) for item in report(result)["findings"] if item["rule"] == RULE]


@pytest.mark.parametrize("path", sorted(FILES))
def test_multi_statement_shell_in_yaml_is_a_finding_on_its_value_line(target, path):
    text, expected = FILES[path]
    target.write("seed.py", "x = 1\n")
    target.commit()
    target.write(path, text)
    target.stage()
    assert rule_findings(target.check("--staged", "--json")) == expected


def test_a_nocheck_above_the_value_waives_it(target):
    target.write("seed.py", "x = 1\n")
    target.commit()
    target.write(TASKS, f"- name: vendored\n  # nocheck: {RULE} -- vendored task\n  ansible.builtin.shell: a; b\n")
    target.stage()
    document = report(target.check("--staged", "--json"))
    assert [item for item in document["findings"] if item["rule"] == RULE] == []
    assert [item["rule"] for item in document["nocheck"]] == [RULE]


COMPOSE = "services:\n  app:\n    image: busybox:1.37\n    command: sh -c '{script}'\n"


@pytest.mark.parametrize(
    ("script", "value", "suffix"),
    [
        ("while true; do sleep 1; done", "while", " (value while)"),
        ("prepare; [[ -f x ]]", "[[", " (value [[)"),
        ("prepare; serve", None, ""),
    ],
)
def test_the_keyword_of_a_script_is_the_value_in_every_report(target, tmp_path, script, value, suffix):
    target.write("compose.yml", COMPOSE.format(script=script))
    target.stage()
    sarif = tmp_path / "out.sarif"
    document = report(target.check("--all", "--json", "--sarif", str(sarif)))
    found = [item for item in document["findings"] if item["rule"] == RULE]
    assert [(item["line"], item["value"]) for item in found] == [(4, value)]
    message = f"{found[0]['summary']}{suffix}"
    results = [result for run in json.loads(sarif.read_text(encoding="utf-8"))["runs"] for result in run["results"]]
    assert [result["message"]["text"] for result in results if result["ruleId"] == RULE] == [message]
    assert f"compose.yml:4: {RULE} [medium] {message}" in target.check("--all").stdout.splitlines()


def test_a_single_command_of_a_compose_file_has_no_finding(target):
    target.write("compose.yml", COMPOSE.format(script="exec serve"))
    target.stage()
    assert report(target.check("--all", "--rule", RULE, "--json"))["findings"] == []


def test_a_keyword_in_a_nested_body_is_the_value_of_the_line(target):
    target.write("tasks/main.yml", "- shell: sh -c 'while true; do serve; done'; echo done\n")
    target.stage()
    assert [(item["line"], item["value"]) for item in report(target.check("--all", "--rule", RULE, "--json"))["findings"]] == [(1, "while")]
