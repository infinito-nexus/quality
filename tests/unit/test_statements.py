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
        ("echo foo\\;bar", (1, None)),
        ("foo\\\nbar", (1, None)),
        ('cat <<E"OF"\nx\nEOF\nprintf done', (2, None)),
        ("cat <<E\\OF\nx\nEOF\nprintf done", (2, None)),
        ("cat <<EOF\n\tEOF\nx; y\nEOF", (1, None)),
        ("cat <<-EOF\n\tx\n\tEOF\nnext", (2, None)),
        ("printf '%s' $'a\\';b'", (1, None)),
        ('echo "$(printf "%s;%s" a b)"', (1, None)),
        ("echo ${x:-a;b}", (1, None)),
        ("x=$((1 + 2)); y", (2, None)),
        ("printf x |& cat", (1, None)),
        ("{ a; }", (1, None)),
        ("{ a; b; }", (2, None)),
        ("{ [[ -n x ]]; }", (1, "[[")),
        ('echo $(printf x # "\n); echo y', (2, None)),
        ("echo $(printf '#'); echo y", (2, None)),
        ("printf x | (cat)\nprintf y", (2, None)),
        ("a || (b)\nc", (2, None)),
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


@pytest.mark.parametrize(
    ("document", "rows"),
    [
        ("- script: [\"sh -c 'a; b'\"]\n", [1]),
        ("- command: sh -c 'sh -c \"a; b\"'\n", [1]),
        ('- command:\n    argv: [sh, -c, "{{ body }}"]\n  vars:\n    body: "a; b"\n', [4]),
        ('- debug:\n    msg: "sh -c {{ message }}"\n  vars:\n    message: "hello; goodbye"\n', []),
        ("common: &s 'printf a; echo b'\ntask:\n  command: *s\n  shell: *s\n", [1]),
        ('- shell:\n    cmd: "{{ exe }} read"\n  vars:\n    exe: "x sh -c {{ script | quote }} y"\n    script: "a; b"\n', [5]),
        ('- command: \'echo "sh -c {{ message }}"\'\n  vars:\n    message: "hello; goodbye"\n', []),
        ("- command:\n    argv: [echo, \"sh -c 'a; b'\"]\n", []),
        ("- shell: |\n    cat <<EOF\n    sh -c 'a; b'\n    EOF\n", []),
        ("- shell: |\n    bash <<EOF\n    sh -c 'a; b'\n    EOF\n", [1]),
        ('- shell: sh -c "{{ body }}"\n  vars:\n    body: echo x\n- debug:\n    msg: hi\n  vars:\n    body: "x; y"\n', []),
        ('- set_fact:\n    body: "x; y"\n- shell: sh -c "{{ body }}"\n', [2]),
        ('- shell: sh -c "{{ body }}"\n- debug:\n    msg: hi\n  vars:\n    body: "x; y"\n', []),
        ('- hosts: all\n  vars:\n    body: "x; y"\n  tasks:\n    - shell: sh -c "{{ body }}"\n', [3]),
        ("- shell: sh -c '{{ body }} --flag'\n  vars:\n    body: \"a; b\"\n", [3]),
        ("- shell: bash -c 'sh -c {{ body | quote }}'\n  vars:\n    body: \"a; b\"\n", [3]),
    ],
)
def test_shell_texts_follow_what_the_file_runs(document, rows):
    found = {row for row, text in shell_texts(document.encode()) if script_reason(text)}
    assert sorted(found) == rows


def test_shell_texts_of_broken_yaml_are_empty():
    assert shell_texts(b"a: [") == []
