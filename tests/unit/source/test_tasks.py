import pytest

from quality.generic.source.pipefail import python_rows, task_rows
from quality.generic.source.tasks import unanswered


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("- ansible.builtin.command:\n    argv: [dnf, makecache, --refresh]\n", [1]),
        ("- ansible.builtin.command:\n    argv: [dnf, makecache, --refresh, -y]\n", []),
        ("- ansible.builtin.command:\n    argv: [dnf, clean, metadata]\n", []),
        ("- ansible.builtin.shell: sudo /usr/bin/dnf install foo\n", [1]),
        ("- block:\n    - command:\n        cmd: yum --assumeyes upgrade\n    - command:\n        cmd: microdnf upgrade\n", [4]),
        ("- command:\n    argv: [apt-get, update]\n", []),
        ("- shell: |\n    set -e\n    A=1 dnf5 -qy install a\n    dnf --enablerepo epel info a\n", []),
        ("- shell: |\n    set -e\n    echo dnf install a\n    if ready; then dnf install a; fi\n", [1]),
        ("- shell: dnf install {{ names | join(' ') }} -y\n", []),
        ("- shell: dnf install {{ names | join(' ') }}\n", [1]),
        ("- shell: dnf module list && dnf --version\n", []),
        ("- shell: dnf module enable php:8\n", [1]),
        ("- shell: dnf install 'a\n", [1]),
        ("a: &x\n  shell: dnf upgrade\nb: *x\n", [2]),
        ("- shell: [dnf\n", []),
        ("- shell: dnf\n- command:\n- command: {}\n- args: dnf\n", []),
        ("- shell: yes | sudo dnf install a\n", []),
        ("- shell: true || dnf install a\n", [1]),
        ("- shell: echo y | /usr/bin/dnf install a\n", []),
        ('- command: dnf install a\n  args:\n    stdin: "y"\n', []),
        ("- shell: dnf download a && dnf environment list && dnf copr list && dnf group summary\n", []),
        ("- shell: dnf install --assumeno a && dnf install --help && dnf -h\n", []),
        ("- shell: dnf -c a.conf --installroot /a --releasever 9 list\n", []),
        ("- shell: dnf install a\n  deep: " + "[" * 5000 + "\n", []),
    ],
    ids=["argv", "answered", "read-only", "shell", "cmd", "other-program", "script-answered", "script", "jinja-answered", "jinja", "group-read", "group-write", "unclosed-quote", "alias", "broken-yaml", "bare", "fed", "either", "fed-by-path", "input", "reading", "help", "option-values", "deep"],
)
def test_unanswered_dnf_calls(text, expected):
    assert unanswered(text.encode()) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("- command:\n    argv: [sh, -lc, 'set -o pipefail; a | b']\n", [1]),
        ("- command:\n    argv: ['{{ engine }}', exec, app, /bin/sh, -ec, 'set -euo pipefail; a | b']\n", [1]),
        ("- command:\n    argv: [bash, -lc, 'set -o pipefail; a | b']\n", []),
        ("- command:\n    argv: [sh, -c, 'echo no pipefail here']\n", []),
        ("- command:\n    argv: [sh, -c, 'bash -c \"set -o pipefail; a | b\"']\n", []),
        ("- command:\n    argv: [sh, -o, pipefail, -c, 'a | b']\n", [1]),
        ("services:\n  a:\n    entrypoint: [sh, -c, 'set -o pipefail && run']\n", [3]),
        ("- shell: docker exec app sh -c \"set -o pipefail; a $HOME | b\"\n", [1]),
        ("- shell: |\n    set -o pipefail\n    a | b\n  args:\n    executable: /bin/sh\n", [1]),
        ("- shell:\n    cmd: set -o pipefail; a | b\n    executable: /bin/dash\n", [1]),
        ("- shell: set -o pipefail; a | b\n  args:\n    executable: /bin/bash\n", []),
        ("- shell: a | b\n  args:\n    executable: /bin/sh\n", []),
        ("- shell: set -o pipefail; a | b\n", []),
        ("- command: [sh, -c, '(set -o pipefail) 2>/dev/null && set -o pipefail; a | b']\n", []),
        ("- command: [sh, -c, '{% if a %}set -o pipefail;{% endif %} a | b']\n", [1]),
        ("- command: [sh, -c]  # pipefail\n", []),
        ("- command: [sh, -c, 'set -o pipefail'\n", []),
        ("a:\n  image: python:3-alpine\n  command: [sh, -c, 'set -o pipefail; a | b']\n", []),
        ("a:\n  image: debian:12\n  command: [sh, -c, 'set -o pipefail; a | b']\n", [3]),
    ],
    ids=["argv", "container", "bash", "text", "nested-bash", "option", "entrypoint", "shell-text", "executable", "executable-inside", "executable-bash", "no-pipefail", "default-shell", "guarded", "jinja", "no-body", "broken-yaml", "alpine", "debian"],
)
def test_yaml_pipefail_under_sh(text, expected):
    assert task_rows(text.encode()) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('run(["sh", "-lc", "set -o pipefail; a | b"])\n', [1]),
        ('run([\n    "docker", "exec", name,\n    "/bin/sh", "-c", f"set -euo pipefail; {body}",\n])\n', [3]),
        ('SETUP = "set -euo pipefail\\n"\nBODY = SETUP + "a | b"\n\n\ndef f(name):\n    text = f"{BODY}; echo {name}"\n    return ["sh", "-c", text]\n', [7]),
        ('text = "\\n".join(["set -o pipefail", "a | b"])\nrun(("sh", "-c", text))\n', [2]),
        ('text = dedent("""\n    set -o pipefail\n    """).strip()\nrun(["sh", "-c", text])\n', [4]),
        ('run(["bash", "-lc", "set -o pipefail; a | b"])\n', []),
        ('run(["sh", "-c", "a", "pipefail"])\n', []),
        ('body = "set -o pipefail; a | b"\nrun(["sh", "-c", f"bash -c {quote(body)}"])\n', []),
        ('def f():\n    text = "set -o pipefail"\n    return ["bash", "-c", text]\n\n\ndef g():\n    text = "a"\n    return ["sh", "-c", text]\n', []),
        ('a = b\nb = a\nc = "pipefail"\nrun(["sh", "-c", a])\n', []),
        ('run(["sh", "-c", "set -o pipefail"]\n', []),
    ],
    ids=["literal", "container", "variables", "join", "dedent", "bash", "later-argument", "nested-bash", "other-scope", "cycle", "syntax-error"],
)
def test_python_pipefail_under_sh(text, expected):
    assert python_rows(text) == expected
