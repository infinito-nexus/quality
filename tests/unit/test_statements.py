import pytest

from quality.adapters.yamlshell import script_reason, shell_texts
from quality.embedded.statements import statements


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        ("make build", (1, None)),
        ("a | b | c", (1, None)),
        ("a 2>&1 | tee log", (1, None)),
        ("a &> log", (1, None)),
        ("a \\\n  --flag", (1, None)),
        ("a |\n  b", (1, None)),
        ('echo "a; b && c"', (1, None)),
        ("echo 'a\nb'", (1, None)),
        ("x=$(a; b)", (1, None)),
        ("# note\nrun", (1, None)),
        ("cat <<EOF\nx; y\nif z\nEOF", (1, None)),
        ("cat <<-'EOF' | sh\n\tx; y\n\tEOF", (1, None)),
        ("a &", (1, None)),
        ("a && b", (1, None)),
        ("a ||\n  b", (1, None)),
        ("list | grep -q x || enable x", (1, None)),
        ("a; b", (2, None)),
        ("a && b && c", (2, None)),
        ("a && b; c || d", (3, None)),
        ("a || if b; then c; fi", (3, "if")),
        ("a & b", (2, None)),
        ("set -eu\nread value", (2, None)),
        ("cat <<EOF\nx\nEOF\nnext", (2, None)),
        ('cat <<< "$x"\na\nb', (3, None)),
        ("cat <<<word\nnext", (2, None)),
        ("case $x in a) b;; esac", (2, "case")),
        ("if [ -f x ]; then y; fi", (3, "if")),
        ("! while read l; do :; done", (3, "while")),
        ("echo if for", (1, None)),
        ("", (0, None)),
    ],
)
def test_statements_count_top_level_commands_and_the_first_keyword(script, expected):
    assert statements(script) == expected


@pytest.mark.parametrize(
    ("script", "reason"),
    [("a | b || c", None), ("a; b", "2 statements"), ("for x in y; do z; done", "for")],
)
def test_a_script_is_a_finding_for_a_second_statement_or_a_keyword(script, reason):
    assert script_reason(script) == reason


TASKS = b"""- name: block
  ansible.builtin.shell: |
    set -eu
    run
- ansible.builtin.command: sh -c "a; b"
- ansible.builtin.command:
    argv: [bash, -c, "if x; then y; fi"]
- ansible.builtin.command:
    argv: [echo, -c, "a; b"]
- ansible.builtin.shell: one | two
- ansible.builtin.command: "sh -c {{ kv_script | quote }}"
  vars:
    kv_script: "read x; echo $x"
    other: "a; b"
"""


def test_shell_texts_read_module_values_shell_bodies_argv_and_named_vars():
    assert shell_texts(TASKS) == [
        (2, "set -eu\nrun\n"),
        (5, "a; b"),
        (7, "if x; then y; fi"),
        (10, "one | two"),
        (13, "read x; echo $x"),
    ]


def test_shell_texts_of_broken_yaml_are_empty():
    assert shell_texts(b"a: [") == []
