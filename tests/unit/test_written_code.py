import pytest

from quality.embedded.written import python_written
from quality.embedded.written_js import javascript_written

STUBS = (
    'UTILS_STUB = """applyConfigEnv() {\n    printf x >> "$TRACE"\n}\n"""\n'
    'PHP_STUB = """#!/bin/sh\nprintf y\n"""\n'
    "\n"
    "def build(self):\n"
    '    (self.bin / "entrypoint-utils.sh").write_text(UTILS_STUB)\n'
    '    php = self.bin / "php"\n'
    "    php.write_text(PHP_STUB)\n"
    "    php.chmod(0o755)\n"
)


def lines_of(found: list) -> list:
    return [line for line, _, _ in found]


def python_lines(source: str) -> list:
    return lines_of(python_written(source.encode()))


def js_lines(source: str) -> list:
    return lines_of(javascript_written(source))


def test_a_shebang_stub_and_a_library_written_to_a_shell_file_are_findings():
    assert python_lines(STUBS) == [10, 12]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('from pathlib import Path\nPath("a").write_text("#!/bin/sh\\necho\\n")\n', [2]),
        ('from pathlib import Path\nPath("a").write_text("<?php echo 1;")\n', [2]),
        ('from pathlib import Path\nPath("a").write_text("echo hi\\n")\nPath("a").chmod(0o755)\n', [2]),
        ('import os\nfrom pathlib import Path\ntarget = Path("a")\ntarget.write_text("echo hi")\nos.chmod(target, 0o700)\n', [4]),
        ('with open("x", "w") as handle:\n    handle.write("#!/bin/sh\\necho ho\\n")\n', [2]),
        ('open("x.php", "w").write("<?php\\n")\n', [1]),
        ('with open("x.sh", "w") as handle:\n    handle.write("echo hi\\necho ho\\n")\n', [2]),
        ('from pathlib import Path\nname = "x.zsh"\nPath(name).write_text("echo hi\\necho ho\\n")\n', [3]),
        ('def f(tmp_path):\n    stub = tmp_path / "x.sh"\n    stub.write_text("echo a\\necho b\\n")\n', [3]),
        (
            (
                'with open("cfg.yml", "w") as f:\n    f.write("a: 1\\nb: 2\\n")\n'
                'with open("x.sh", "w") as f:\n    f.write("echo hi\\necho ho\\n")\n'
            ),
            [4],
        ),
        ('from pathlib import Path\nPath("a").write_text(f"#!/bin/sh\\necho {1}")\n', [2]),
    ],
)
def test_python_writes_of_programs_are_findings_on_the_write_line(source, expected):
    assert python_lines(source) == expected


@pytest.mark.parametrize(
    "source",
    [
        'from pathlib import Path\nPath("cfg.yml").write_text("a: 1\\n")\n',
        'import json\nfrom pathlib import Path\nPath("cfg.json").write_text(json.dumps({"a": 1}))\n',
        'from pathlib import Path\nPath("note.txt").write_text("hello world\\n")\n',
        'from pathlib import Path\nPath("a.py").write_text("import json\\n")\n',
        'from pathlib import Path\nPath("run.py").write_text("import os\\nprint(1)\\n")\n',
        'with open("x.sh", "w") as handle:\n    handle.write("echo hi\\n")\n',
        'from pathlib import Path\nPath("cfg.yml").write_text("a: 1")\nPath("cfg.yml").chmod(0o644)\n',
        'with open("x.sh", "w") as handle:\n    handle.write("")\n',
        'with open("x.sh", "w") as handle:\n    handle.write(value)\n',
        'from pathlib import Path\np = Path("a.sh")\np.chmod(0o755)\np = Path("cfg.yml")\np.write_text("a: 1")\n',
        'from pathlib import Path\nSTUB = "#!/bin/sh\\necho\\n"\ndef f(STUB):\n    Path("a").write_text(STUB)\n',
        "this is not python (",
    ],
)
def test_python_data_and_plain_text_writes_stay_clean(source):
    assert python_lines(source) == []


def test_a_written_program_counts_its_lines_and_is_named():
    assert python_written(STUBS.encode()) == [(10, "written program", 4), (12, "written program", 3)]


JS_STUB = "const STUB = `#!/bin/sh\necho hi\n`;\nconst PHP = 'applyConfigEnv() {\\n}\\n';\n"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (JS_STUB + "fs.writeFileSync(path.join(dir, 'php'), STUB);\n", [5]),
        (JS_STUB + "fs.writeFileSync(path.join(dir, 'php'), PHP);\nfs.chmodSync(path.join(dir, 'php'), 0o755);\n", [5]),
        (JS_STUB + "await fs.promises.writeFile('x.sh', STUB);\n", [5]),
        (JS_STUB + "await fs.promises.writeFile('x.sh', PHP);\n", [5]),
        ("fs.writeFileSync('a', 'echo hi', { mode: 0o755 });\n", [1]),
        ("writeFile('a', '<?php echo 1;', cb);\n", [1]),
        ("fs.writeFileSync('a', `#!/bin/sh\\necho ${name}`);\n", [1]),
        ("fs.writeFileSync(p, /* utf8 */ '#!/bin/sh\\necho hi\\n');\n", [1]),
        ("fs.writeFileSync('a', 'echo hi', { mode: 493 });\n", [1]),
    ],
)
def test_javascript_writes_of_programs_are_findings_on_the_write_line(source, expected):
    assert js_lines(source) == expected


@pytest.mark.parametrize(
    "source",
    [
        "fs.writeFileSync('cfg.yml', 'a: 1\\n');\n",
        "fs.writeFileSync('cfg.json', JSON.stringify({ a: 1 }));\n",
        "fs.writeFileSync('note.txt', 'hello world');\n",
        "fs.writeFileSync('a.js', 'let a = 1;\\n');\n",
        "fs.writeFileSync('run.js', 'let a = 1;\\nconsole.log(a)\\n');\n",
        "fs.writeFileSync('x.sh', 'echo hi\\n');\n",
        "fs.writeFileSync('a', 'echo hi', { mode: 0o644 });\nfs.chmodSync('a', 0o644);\n",
        "fs.writeFileSync('x.sh', '');\n",
        "// fs.writeFileSync('a.sh', '#!/bin/sh\\necho hi\\n');\n",
        "log(\"fs.writeFileSync('a', '#!/bin/sh')\");\n",
        JS_STUB + "function writeFile(path, STUB) {\n}\n",
        "fs.writeFileSync('a', 'echo hi', { mode: 436 });\n",
    ],
)
def test_javascript_data_and_plain_text_writes_stay_clean(source):
    assert js_lines(source) == []
