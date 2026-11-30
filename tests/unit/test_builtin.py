from collections import Counter

import pytest

from quality.adapters import builtin
from quality.embedded.program import javascript_bodies, python_bodies
from quality.embedded.recipes import make_recipes, run_bodies
from quality.embedded.shell import embedded_bodies
from quality.legal.index import license_of
from quality.legal.spdx import allowed

PERMISSIVE = {"MIT", "ISC", "Apache-2.0"}
WORKFLOW_HEAD = "on: push\njobs:\n  build:\n    runs-on: ubuntu-24.04\n    steps:\n      - name: s\n        run: |\n"
SHELL_HEREDOC = "#!/bin/bash\nset -e\npython3 - <<'EOF'\nimport sys\nprint(sys.argv)\nEOF\necho done\n"
NESTED = "#!/bin/bash\nbash -c \"\nset -e\nsh -c '\n  a\n  b'\n\"\n"
ANSIBLE = (
    "- name: wrapped\n  ansible.builtin.shell: |\n    bash -lc '\n      a\n      b'\n"
    "- name: plain\n  ansible.builtin.shell: |\n    echo a\n    echo b\n"
)
ANSIBLE_ARGV = '- name: argv\n  ansible.builtin.command:\n    argv: [sh, -c, "a\\nb"]\n'
COMPOSE_ARGV = 'services:\n  app:\n    image: busybox:1.37\n    entrypoint: ["sh", "-c", "a\\nb"]\n'
MAKEFILE = 'run:\n\tpython3 -c "import sys; \\\n\tprint(sys.argv)"\nshort:\n\tpython3 -c "import sys"\n'
DOCKERFILE = "FROM python:3.12\nRUN <<EOF\npython3 - <<PY\nprint(1)\nprint(2)\nPY\nEOF\n"
PYTHON = 'import subprocess\n\nsubprocess.run(["sh", "-c", "a\\nb"])\nsubprocess.run(["sh", "-c", "a"])\n'
JAVASCRIPT = 'import { execa } from "execa";\n\nawait execa("sh", ["-c", "a\\nb"]);\nawait execa("sh", ["-c", "a"]);\n'
INTERPRETER_CALLS = ["sh -c", "bash -lc", "dash -c", "zsh -c", "python3 -c", "node -e", "php -r", "perl -e", "ruby -e"]
JOB = "    runs-on: ubuntu-latest\n    steps:\n      - &step\n        name: s\n        run: echo 1\n"
REFERENCES = 200


def counting(calls: Counter, name: str, original):
    def counted(node):
        calls[name] += 1
        return original(node)

    return counted


@pytest.fixture
def scans(monkeypatch):
    calls = Counter()
    for name in ("mapping_items", "sequence_items"):
        monkeypatch.setattr(builtin, name, counting(calls, name, getattr(builtin, name)))
    return calls


def test_aliased_jobs_are_scanned_once(scans):
    aliases = "".join(f"  j{index}: *job\n" for index in range(REFERENCES))
    document = f"on: push\njobs:\n  a: &job\n{JOB}{aliases}"
    assert len(builtin.workflow_scripts(document.encode())) == 1
    assert scans["mapping_items"] < 10


def test_aliased_steps_are_scanned_once(scans):
    aliases = "".join("      - *step\n" for _ in range(REFERENCES))
    document = f"on: push\njobs:\n  a:\n{JOB}{aliases}"
    assert len(builtin.workflow_scripts(document.encode())) == 1
    assert scans["mapping_items"] < 10


def test_shared_step_lists_are_scanned_once(scans):
    lists = "".join(f"  j{index}:\n    steps: *steps\n" for index in range(REFERENCES))
    document = (
        "on: push\njobs:\n  a:\n    steps: &steps\n      - name: s\n        run: echo 1\n"
        f"{lists}"
    )
    assert len(builtin.workflow_scripts(document.encode())) == 1
    assert scans["sequence_items"] == 1


def test_invalid_yaml_yields_nothing():
    assert builtin.workflow_scripts(b"jobs: [unclosed\n") == []


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        ("echo 1\necho 2\n", 2),
        ("\n# note\n  \necho 1\n", 1),
        ("echo a \\\n  b \\\n  c\necho d\n", 2),
        ("# comment \\\necho 1\n", 1),
    ],
)
def test_logical_lines(script, expected):
    assert builtin.logical_lines(script) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("report_a.txt", "report"),
        ("report-b.txt", "report"),
        ("__init__.py", None),
        ("2026_a.md", None),
        ("test_a.py", None),
        ("-a.txt", None),
        ("plain.txt", None),
    ],
)
def test_name_prefix(name, expected):
    assert builtin.name_prefix(name, ["test"]) == expected


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("MIT", True),
        ("GPL-3.0-only", False),
        ("MIT OR GPL-3.0-only", True),
        ("MIT AND GPL-3.0-only", False),
        ("GPL-3.0-only AND (MIT OR ISC)", False),
        ("(GPL-3.0-only AND MIT) OR ISC", True),
        ("Apache-2.0 WITH LLVM-exception", True),
        ("mit or isc", False),
        ("MIT OR", None),
        ("(MIT", None),
        ("MIT ISC", None),
        ("", None),
    ],
)
def test_allowed_evaluates_the_spdx_expression(expression, expected):
    assert allowed(expression, PERMISSIVE) == expected


def test_license_of_prefers_the_release_then_the_shared_licence():
    packages = {"npm": {"a": {"1.0.0": "GPL-3.0-only", "*": "MIT"}, "b": {"2.0.0": "ISC"}, "c": {"*": 7}}}
    assert license_of(packages, "npm", "a", "1.0.0") == "GPL-3.0-only"
    assert license_of(packages, "npm", "a", "2.0.0") == "MIT"
    assert license_of(packages, "npm", "a", "") == "MIT"
    assert license_of(packages, "npm", "b", "") is None
    assert license_of(packages, "npm", "c", "") is None
    assert license_of(packages, "PyPI", "a", "1.0.0") is None
    assert license_of(None, "npm", "a", "1.0.0") is None


def multi_line(found: list) -> list:
    return [(line, name) for line, name, count in found if count > 1]


def workflow_run(body: list) -> bytes:
    script = "".join(f"          {line}\n" for line in ["bash -lc '", *body, "'"])
    return (WORKFLOW_HEAD + script).encode()


@pytest.mark.parametrize(("body", "expected"), [(["a", "b"], [(8, "bash")]), (["a"], [])])
def test_a_workflow_run_holding_bash_lc_is_one_finding_from_two_lines(body, expected):
    assert multi_line(builtin.yaml_bodies(workflow_run(body))) == expected


def test_a_python_heredoc_in_a_shell_script_names_python3():
    assert multi_line(embedded_bodies(SHELL_HEREDOC, 1, 1)) == [(3, "python3")]


def test_a_shell_body_nested_in_a_shell_body_is_one_finding_per_level():
    assert multi_line(embedded_bodies(NESTED, 1, 1)) == [(2, "bash"), (4, "sh")]


def test_an_ansible_shell_task_is_scanned_and_one_without_an_interpreter_is_clean():
    assert multi_line(builtin.yaml_bodies(ANSIBLE.encode())) == [(3, "bash")]


@pytest.mark.parametrize(("text", "line"), [(ANSIBLE_ARGV, 3), (COMPOSE_ARGV, 4)])
def test_an_argv_list_carrying_sh_c_is_a_finding(text, line):
    assert multi_line(builtin.yaml_bodies(text.encode())) == [(line, "sh")]


def test_a_makefile_recipe_continuing_python3_c_is_one_finding():
    assert multi_line(embedded_bodies(make_recipes(MAKEFILE), 1, 1)) == [(2, "python3")]


def test_make_recipes_keep_only_recipe_lines_and_name_make_variables():
    assert make_recipes("x = 1\nall:\n\t$(PYTHON) -c 'a' $$HOME\n") == "\n\n\tpython -c 'a' $HOME\n"


def test_a_dockerfile_run_heredoc_holding_a_python_heredoc_is_one_finding():
    assert multi_line(embedded_bodies(DOCKERFILE, 1, 1)) == [(3, "python3")]


def test_dockerfile_run_bodies_are_the_heredoc_bodies_or_the_instruction():
    text = "FROM debian:12\nRUN apt-get update \\\n  && apt-get install -y curl\nRUN <<EOF\na\nb\nEOF\nCMD [\"x\"]\n"
    assert run_bodies(text) == [(2, " apt-get update \\\n  && apt-get install -y curl"), (4, "a\nb")]


@pytest.mark.parametrize("opener", ["RUN cat <<<word", "RUN echo '<<word'"])
def test_a_dockerfile_run_without_a_closed_heredoc_keeps_the_later_instructions(opener):
    text = f"FROM debian:12\n{opener}\nRUN a \\\n  b\n"
    assert run_bodies(text)[1:] == [(3, " a \\\n  b")]


def test_a_comment_line_inside_a_continued_dockerfile_run_is_dropped():
    text = "FROM debian:12\nRUN a \\\n  # note\n  && b \\\n  && c\nRUN d\n"
    assert run_bodies(text) == [(2, " a \\\n  && b \\\n  && c"), (6, " d")]
    assert builtin.logical_lines(run_bodies(text)[0][1]) == 1


def test_an_empty_line_inside_a_continued_dockerfile_run_keeps_its_heredoc():
    text = "FROM debian:12\nRUN cat \\\n\n  <<EOF\na\nb\nEOF\n"
    assert run_bodies(text) == [(2, "a\nb")]


def test_a_run_inside_a_copy_heredoc_is_data_and_a_later_run_is_found():
    text = "FROM debian:12\nCOPY <<'DATA' /example.txt\nRUN <<SCRIPT\na\nSCRIPT\nDATA\nRUN b\n"
    assert run_bodies(text) == [(7, " b")]


def test_an_exec_form_dockerfile_run_is_decoded_into_its_words():
    text = 'FROM debian:12\nRUN ["sh", "-c", "echo a\\necho b"]\nRUN ["sh", "-c", "echo a"]\n'
    assert multi_line(builtin.dockerfile_bodies(text)) == [(2, "sh")]


def test_a_makefile_recipe_after_the_target_line_semicolon_is_kept():
    text = "x := a; b\nrun: ; python3 -c 'print(1); \\\n\tprint(2)'\n"
    assert multi_line(embedded_bodies(make_recipes(text), 1, 1)) == [(2, "python3")]


def test_an_anchor_first_reached_under_another_key_is_reported_under_its_script_key():
    text = "x-cmd: &cmd \"bash -c 'a'\"\nservices:\n  app:\n    command: *cmd\n    shell: *cmd\n"
    assert [labels for labels, _, _ in builtin.script_nodes(text.encode())] == [("services", "app", "command")]


def test_python_and_javascript_argument_lists_carrying_sh_c_are_one_finding_each():
    assert multi_line(python_bodies(PYTHON.encode())) == [(3, "sh")]
    assert multi_line(javascript_bodies(JAVASCRIPT)) == [(3, "sh")]


def test_a_python_shell_string_is_scanned_one_level_down():
    source = "import os\n\nos.system(\"bash -c '\\na\\nb'\")\n"
    assert multi_line(python_bodies(source.encode())) == [(3, "bash")]


@pytest.mark.parametrize("call", INTERPRETER_CALLS)
def test_every_interpreter_flags_a_body_from_two_lines(call):
    name = call.split()[0]
    assert multi_line(embedded_bodies(f"{call} '\na\nb'\n", 1, 1)) == [(1, name)]
    assert multi_line(embedded_bodies(f"{call} '\na'\n", 1, 1)) == []


@pytest.mark.parametrize(
    ("script", "name"),
    [
        ("python3 - <<'EOF'\na\nb\nEOF\n", "python3"),
        ("bash <<EOF\na\nb\nEOF\n", "bash"),
        ("php <<-EOF\n\ta\n\tb\n\tEOF\n", "php"),
        ('bash <<< "a\nb"\n', "bash"),
        ("bash -euo pipefail -c '\na\nb'\n", "bash"),
        ("docker exec app sh -c '\na\nb'\n", "sh"),
    ],
)
def test_fed_and_wrapped_interpreters_are_found(script, name):
    assert multi_line(embedded_bodies(script, 1, 1)) == [(1, name)]


@pytest.mark.parametrize(
    "script",
    [
        "echo bash -c '\na\nb'\n",
        "cat <<EOF > notes.txt\na\nb\nEOF\n",
        "x=$(( 1 << 2 ))\nbash -c 'a'\n",
        "# bash -c '\na\nb'\n",
        "bash script.sh '\na\nb'\n",
    ],
)
def test_text_no_interpreter_runs_is_clean(script):
    assert multi_line(embedded_bodies(script, 1, 1)) == []
