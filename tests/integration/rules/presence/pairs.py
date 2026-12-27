WEB_SUFFIXES = ("js", "ts", "tsx")
WEB_HEAD = "const fs = require('fs');\n\n"
WEB = {
    "holds a text": (
        "test('the role becomes root', () => {\n  const role = fs.readFileSync('role.yml', 'utf8');\n  expect(role).toContain('become: true');\n});\n",
        "test('the role becomes root', () => {\n  const role = yaml.parse(fs.readFileSync('role.yml', 'utf8'));\n  expect(role.become).toBe(true);\n});\n",
    ),
    "lacks a text": (
        "test('the role prints nothing', () => {\n  const role = fs.readFileSync('role.yml', 'utf8');\n  expect(role).not.toContain('debug');\n});\n",
        "test('the role prints nothing', () => {\n  expect(runRole('role.yml').stdout).not.toContain('debug');\n});\n",
    ),
}
SHELL = {
    "holds a text": (
        "test_the_role_becomes_root() {\n  grep -q 'become: true' role.yml || fail 'become missing'\n}\n",
        "test_the_role_becomes_root() {\n  assertEquals true \"$(yq '.become' role.yml)\"\n}\n",
    ),
    "lacks a text": (
        "test_the_role_prints_nothing() {\n  ! grep -q debug role.yml || fail 'debug left'\n}\n",
        "test_the_role_prints_nothing() {\n  ! ansible-playbook role.yml | grep -q debug || fail 'debug printed'\n}\n",
    ),
}
PYTHON_HEAD = "import subprocess\nfrom pathlib import Path\n\nimport yaml\n\n\n"
PYTHON = {
    "holds a text": (
        "def test_the_role_becomes_root():\n    assert 'become: true' in Path('role.yml').read_text()\n",
        "def test_the_role_becomes_root():\n    assert yaml.safe_load(Path('role.yml').read_text())['become'] is True\n",
    ),
    "lacks a text": (
        "def test_the_role_prints_nothing():\n    assert 'debug' not in Path('role.yml').read_text()\n",
        "def test_the_role_prints_nothing():\n    assert 'debug' not in subprocess.run(['ansible-playbook', 'role.yml'], capture_output=True, text=True).stdout\n",
    ),
}
LANGUAGES = {"py": (PYTHON_HEAD, PYTHON), "sh": ("#!/bin/bash\n\n", SHELL), **{suffix: (WEB_HEAD, WEB) for suffix in WEB_SUFFIXES}}
PAIRS = {
    f"{suffix} {direction}": (suffix, head + positive, head + negative)
    for suffix, (head, directions) in LANGUAGES.items()
    for direction, (positive, negative) in directions.items()
}
