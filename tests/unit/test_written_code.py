import ast
import itertools

import pytest

from quality.adapters.builtin import file_bodies
from quality.embedded.written.javascript import javascript_written
from quality.embedded.written.python import python_written
from tests.unit.deep.support import snapshot_of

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
TOKENS = ("writeFile", "(", ")", "{", "}", "[", "]", ".", "=", "=>", ";", ",", ":", "for", "const", "a", "`", "${", "'", "/")


def lines_of(found: list) -> list:
    return [line for line, _, _ in found]


def python_lines(source: str) -> list:
    return lines_of(python_written(ast.parse(source)))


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
        ('(root / f"{stem}.sh").write_text("echo a\\necho b\\n")\n', [1]),
        ('(root / "%s.sh" % stem).write_text("echo a\\necho b\\n")\n', [1]),
        ('Path("{}.sh".format(stem)).resolve().write_text("echo a\\necho b\\n")\n', [1]),
        ('def f():\n    stub = "#!/bin/sh\\n"\n    def g(path):\n        path.write_text(stub)\n', [4]),
        ('Path("a").write_text(data="#!/bin/sh")\n', [1]),
        ('open(file="x.sh", mode="w").write("echo a\\necho b\\n")\n', [1]),
        ('Path("a").write_text("echo")\nos.chmod(mode=0o755, path=Path("a"))\n', [1]),
        ('def f(path):\n    path.write_text("echo")\n    def fix():\n        path.chmod(mode=0o755)\n', [2]),
        ('with open("a", "w") as h:\n    def emit():\n        h.write("#!/bin/sh")\n', [3]),
        ('name = "x.sh"\nwith open(name, "w") as h:\n    def emit(name):\n        h.write("echo a\\necho b\\n")\n', [4]),
        ('Path("a").write_text(textwrap.dedent("""\n    #!/bin/sh\n    echo\n"""))\n', [1]),
        ('with NamedTemporaryFile("w", suffix=".sh") as f:\n    f.write("echo a\\necho b\\n")\n', [2]),
        ('with tempfile.TemporaryFile("w") as f:\n    f.write("#!/bin/sh")\n', [2]),
        ('async def f():\n    async with aiofiles.open("x.sh", "w") as h:\n        await h.write("echo a\\necho b\\n")\n', [3]),
        ('io.open("x.sh", "w").write("echo a\\necho b\\n")\n', [1]),
        ('SRC = "bin/x.sh"\n(out / os.path.basename(SRC)).write_text("echo a\\necho b\\n")\n', [2]),
        ('from os import chmod\npath.write_text("echo")\nchmod(path, 0o755)\n', [2]),
        ('import os\nimport os.path\nopen(os.path.join(d, "a"), "w").write("echo")\nos.chmod(os.path.join(d, "a"), 0o755)\n', [3]),
        ('for f in names:\n    pass\nwith open("x.sh", "w") as f:\n    g = f\n    f.write("echo a\\necho b\\n")\n', [5]),
        ('with open("x.sh", "w") as f:\n    f.write("echo a\\necho b\\n")\n    with open("b.yml", "w") as f:\n        f.write("a: 1\\nb: 2\\n")\n', [2]),
        ('for index in (1, 2):\n    paths[index].write_text("echo")\npaths[2].write_text("echo")\nos.chmod(paths[2], 0o755)\n', [3]),
        ('paths[2].write_text("echo")\npaths["0x3"].write_text("echo")\nos.chmod(paths[3], 0o755)\nos.chmod(paths[0x2], 0o755)\n', [1]),
    ],
)
def test_python_writes_of_programs_are_findings_on_the_write_line(source, expected):
    assert python_lines(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('def f(STUB=Path("a").write_text(STUB)):\n    pass\n', [2]),
        ('@mark(Path("a").write_text(STUB))\ndef f(STUB):\n    pass\n', [2]),
        ('names = [STUB for STUB in ("hello",)]\nPath("a").write_text(STUB)\n', [3]),
        ('[Path(name).write_text(STUB) for name in names]\n', [2]),
        ('class A:\n    STUB = "hello"\n    def save(self):\n        Path("a").write_text(STUB)\nPath("b").write_text(STUB)\n', [5, 6]),
        ('A = B = STUB\nPath("a").write_text(B)\n', [3]),
        ('text: str = STUB\nPath("a").write_text(text)\n', [3]),
        ('text: str\ntext = STUB\nPath("a").write_text(text)\n', [4]),
        ('[STUB for STUB in [Path("a").write_text(STUB)]]\n', [2]),
        ('[STUB for STUB in names for each in [Path("a").write_text(STUB)]]\n', []),
        ('def f():\n    global STUB\n    return STUB\nPath("a").write_text(STUB)\n', [5]),
        ('def f():\n    global STUB\n    Path("a").write_text(STUB)\n', [4]),
        ('def f():\n    STUB = "hello"\n    def g():\n        global STUB\n        def h():\n            Path("a").write_text(STUB)\n', [7]),
        ('def f():\n    STUB = "#!/bin/sh"\n    def g():\n        global STUB\n        STUB = ""\n    Path("a").write_text(STUB)\nPath("b").write_text(STUB)\n', [7]),
        ('def f():\n    copy = STUB\n    def g():\n        nonlocal copy\n        Path("a").write_text(copy)\n', [6]),
        ('def f():\n    copy = STUB\n    def g():\n        nonlocal copy\n        copy = ""\n    Path("a").write_text(copy)\n', []),
    ],
)
def test_a_python_constant_is_read_where_its_scope_reaches(source, expected):
    assert python_lines('STUB = "#!/bin/sh"\n' + source) == expected


@pytest.mark.parametrize(
    "body",
    [
        "from os import name as STUB",
        "import STUB.part",
        "def STUB():\n        pass",
        "class STUB:\n        pass",
        "any((STUB := each) for each in value)",
        "STUB = value",
        "global STUB\n    STUB = value",
        "match value:\n        case [STUB, *_]:\n            pass",
        "match value:\n        case {**STUB}:\n            pass",
        "try:\n        run()\n    except Error as STUB:\n        pass",
    ],
)
def test_a_python_name_the_function_binds_itself_is_not_the_constant(body):
    assert python_lines(f'STUB = "#!/bin/sh"\ndef f(value):\n    {body}\n    Path("a").write_text(STUB)\n') == []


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
        '(Path("x.sh").parent / "cfg.yml").write_text("a: 1\\nb: 2\\n")\n',
        'name = "x.yml"\npath = name\ndef f():\n    name = "x.sh"\n    open(path, "w").write("a: 1\\nb: 2\\n")\n',
        'with open("x.sh", "w") as f:\n    with socket() as f:\n        f.write("a: 1\\nb: 2\\n")\n',
        'Path("lib.rs").write_text("#![no_std]\\nfn main() {}\\n")\n',
        'STUB = "#!/bin/sh"\nclass A:\n    STUB = "hello"\n    Path("a").write_text(STUB)\n',
        'with open("a", "w") as h:\n    def emit(h):\n        h.write("#!/bin/sh")\n',
        'def f(path):\n    path.write_text("echo")\ndef g(path):\n    path.chmod(0o755)\n',
        'Path("a").write_text(encoding="utf-8")\n',
        '(out / name.removesuffix(".sh")).write_text("a: 1\\nb: 2\\n")\n',
        'self.log_for("install.sh").write_text("started\\nfinished\\n")\n',
        'with NamedTemporaryFile("w", suffix=".yml") as f:\n    f.write("a: 1\\nb: 2\\n")\n',
        'STUB = "#!/bin/sh"\ntry:\n    from local import STUB\nexcept ImportError:\n    pass\nPath("a").write_text(STUB)\n',
        'with open("x.sh", "w") as f, open("cfg.yml", "w") as g:\n    f = g\n    f.write("a: 1\\nb: 2\\n")\n',
    ],
)
def test_python_data_and_plain_text_writes_stay_clean(source):
    assert python_lines(source) == []


@pytest.mark.parametrize("source", ["this is not python (", "x = " + "lambda: " * 20000 + "1\n"], ids=["syntax", "depth"])
def test_python_the_parser_cannot_read_has_no_body_and_does_not_stop_the_rule(tmp_path, source):
    assert file_bodies(snapshot_of(tmp_path, {"a.py": source}), "a.py") == []


def test_a_written_program_counts_its_lines_and_is_named():
    assert python_written(ast.parse(STUBS)) == [(10, "written program", 4), (12, "written program", 3)]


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
        ("fs.writeFileSync('a', 'echo hi', { flag: 'w', 'mode': '755' });\n", [1]),
        ("fs.writeFileSync(`${dir}/x.sh`, 'echo a\\necho b\\n');\n", [1]),
        ("const TARGET = 'x.sh';\nfs.writeFileSync(join(dir, TARGET), 'echo a\\necho b\\n');\n", [2]),
        ("const page = <p>Don't</p>;\nfs.writeFileSync('a', '#!/bin/sh\\n');\n", [2]),
        ('const quote = /[/"]/g; fs.writeFileSync("a", "#!/bin/sh");\n', [1]),
        ("const half = size / 2; fs.writeFileSync('a', '#!/bin/sh'); x = b / c;\n", [1]),
        ("const out = `${fs.writeFileSync('a', '#!/bin/sh')}`;\n", [1]),
        ("const out = `${[`${a}`, fs.writeFileSync('a', `#!/bin/sh\n${b}`)]}`;\n", [1]),
        ("fs.writeFileSync('a', 'echo hi'); fs.chmodSync(\"a\", 0o755);\n", [1]),
        ("fs.writeFileSync(join(dir, 'a'), 'echo'); fs.chmodSync(join( dir,\n  `a` ), 0755);\n", [1]),
        ("fs.writeFileSync('a', 'echo hi', { \"mode\": 0x1ed });\n", [1]),
        ("const mode = 0o755;\nfs.writeFileSync('a', 'echo hi', { mode });\n", [2]),
        ("const STUB = '#!/bin/sh' as const;\nfs.writeFileSync('a', STUB);\n", [2]),
        ("export const A = 1,\n  STUB: string = '#!/bin/sh'\nfs.writeFileSync('a', STUB)\n", [3]),
        ("for (const f of a) { fs.writeFileSync(f, 'x'); fs.chmodSync(f, 0o755); }\n" * 2, [1, 2]),
        ("function f() {\n  { var file = 'x.sh'; }\n  fs.writeFileSync(file, 'echo a\\necho b\\n');\n}\n", [3]),
        ("function a(p) { fs.writeFileSync(p, 'echo'); run(() => fs.chmodSync(p, 0o755)); }\n", [1]),
        ("fs.writeFileSync(join(\n  dir, 'a',\n), 'echo'); fs.chmodSync(join(dir, 'a'), 0o755);\n", [1]),
        ("fs.writeFileSync(new URL('./x.sh', import.meta.url), 'echo a\\necho b\\n');\n", [1]),
        ("const SRC = 'bin/x.sh';\nfs.writeFileSync(path.join(out, path.basename(SRC)), 'echo a\\necho b\\n');\n", [2]),
        ("fs.writeFileSync('a', 'echo', { mode: 0o755 } satisfies Options);\n", [1]),
        ("let done: () => void\nconst STUB = '#!/bin/sh'\nfs.writeFileSync('a', STUB)\n", [3]),
        ("let cache: Map<string, string>\nconst STUB = '#!/bin/sh'\nfs.writeFileSync('a', STUB)\n", [3]),
        ("run(\n  fs.promises\n    .writeFile('a', '#!/bin/sh'),\n);\n", [2]),
        ("await open(file)\n  .writeFile('a', '#!/bin/sh');\n", [1]),
        ("const digit = '5';\nfs.writeFileSync('a', 'echo', { mode: `64${digit}` });\n", [2]),
        ("fs.writeFileSync('a', 'echo');\nfs.chmodSync('a', `64${digit}`);\n", [1]),
        ("fs.writeFileSync('a', 'echo', { ['mode']: 0o755 });\n", [1]),
        ("file = 'a'; fs.writeFileSync(file, 'echo'); fs.chmodSync(file, 0o755);\n", [1]),
        ("function save(p) { var p; fs.writeFileSync(p, 'echo'); fs.chmodSync(p, 0o755); }\n", [1]),
        ("const NAME = 'x.sh';\nif (known) {\n  var target = NAME;\n}\nfs.writeFileSync(target, 'echo a\\necho b\\n');\n", [5]),
        ("const half = sizes.with(0, 1) / 2; fs.writeFileSync('a', '#!/bin/sh'); x = b / c;\n", [1]),
        ("const half = await (size) / 2; fs.writeFileSync('a', '#!/bin/sh'); x = b / c;\n", [1]),
    ],
)
def test_javascript_writes_of_programs_are_findings_on_the_write_line(source, expected):
    assert js_lines(source) == expected


def test_a_javascript_mode_too_long_for_a_number_counts_as_executable():
    assert js_lines(f"fs.writeFileSync('a', 'echo');\nfs.chmodSync('a', {'9' * 5000});\n") == [1]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("function other() { const STUB = 'data'; }\nfs.writeFileSync('a', STUB);\n", [3]),
        ("function save(file) { fs.writeFileSync(file, STUB); }\n", [2]),
        ("class A { STUB() {} save() { fs.writeFileSync('a', STUB); } }\n", [2]),
        ("{ const COPY = STUB; fs.writeFileSync('a', COPY); }\n", [2]),
        ("function save(STUB) { fs.writeFileSync('a', STUB); }\n", []),
        ("const save = STUB => fs.writeFileSync('a', STUB);\n", []),
        ("const save = async ({ STUB }, file) => { await fs.promises.writeFile(file, STUB); };\n", []),
        ("const save = (file: string, STUB = 'x'): void => fs.writeFileSync(file, STUB);\n", []),
        ("class A { save(STUB: string): { ok: boolean } { fs.writeFileSync('a', STUB); } }\n", []),
        ("const save = (STUB: string): Map<string, Set<number>> => { fs.writeFileSync('a', STUB); };\n", []),
        ("function save(STUB: string): Promise<{ ok: true } | { ok: false }> { fs.writeFileSync('a', STUB); }\n", []),
        ("function save(STUB: string): void { fs.writeFileSync('a', STUB); }\n", []),
        ("function save(STUB: string): (file: string) => void { fs.writeFileSync('a', STUB); }\n", []),
        ("if (known(STUB)) { fs.writeFileSync('a', STUB); }\n", [2]),
        ("const small = A < B, COPY = STUB; fs.writeFileSync('a', COPY);\n", [2]),
        ("const done = known(STUB) ? { size: fs.writeFileSync('a', STUB) } : {};\n", [2]),
        ("function outer() { function STUB() {} fs.writeFileSync('a', STUB); }\n", []),
        ("{ const STUB = read(); fs.writeFileSync('a', STUB); }\n", []),
        ("{ const [STUB] = read(); fs.writeFileSync('a', STUB); }\n", []),
        ("for (const STUB of all) fs.writeFileSync('a', STUB);\n", []),
        ("try { run(); } catch (STUB) { fs.writeFileSync('a', STUB); }\n", []),
        ("STUB = 'hello'; fs.writeFileSync('a', STUB);\n", []),
        ("[STUB, other] = read(); fs.writeFileSync('a', STUB);\n", []),
        ("STUB += read(); fs.writeFileSync('a', STUB);\n", []),
        ("class A { STUB = ''; }\nfs.writeFileSync('a', STUB);\n", [3]),
        ("class A extends mixin(B)<{ b: 1 }> { STUB = ''; }\nfs.writeFileSync('a', STUB);\n", [3]),
        ("class A { static STUB = ''; }\nfs.writeFileSync('a', STUB);\n", [3]),
        ("enum Kind { STUB = 'sh' }\nfs.writeFileSync('a', STUB);\n", [3]),
        ("const page = <Field STUB='q' />;\nfs.writeFileSync('a', STUB);\n", [3]),
        ("class A { save() { STUB = 'hello'; } }\nfs.writeFileSync('a', STUB);\n", []),
        ("class A { static { STUB = 'hello'; } }\nfs.writeFileSync('a', STUB);\n", []),
        ("class A { with(value) { STUB = value; } }\nfs.writeFileSync('a', STUB);\n", []),
        ("const tags = { class: function () { STUB = 'hello'; } };\nfs.writeFileSync('a', STUB);\n", []),
        ("const page = <ul class='q'>{all.map((each) => { STUB = each; })}</ul>;\nfs.writeFileSync('a', STUB);\n", []),
        ("if (known) STUB = 'hello';\nfs.writeFileSync('a', STUB);\n", []),
        ("let done: () => void\nSTUB = 'hello'\nfs.writeFileSync('a', STUB)\n", []),
        ("function other() { let STUB = ''; STUB = 'data'; }\nfs.writeFileSync('a', STUB);\n", [3]),
        ("function other(STUB) { STUB = 'data'; }\nfs.writeFileSync('a', STUB);\n", [3]),
        ("function a() { let x; function b() { STUB = 'data'; } }\nfs.writeFileSync('a', STUB);\n", []),
        ("function save(value: typeof STUB) { fs.writeFileSync('a', STUB); }\n", [2]),
        ("function save(value: { STUB: string }, done: (STUB: string) => void) { fs.writeFileSync('a', STUB); }\n", [2]),
        ("function save(value: string = STUB) { fs.writeFileSync('a', STUB); }\n", [2]),
        ("function save(STUB?: string) { fs.writeFileSync('a', STUB); }\n", []),
        ("class A { constructor(@Inject(STUB) value: string) { fs.writeFileSync('a', STUB); } }\n", [2]),
        ("let other: typeof STUB = read();\nfs.writeFileSync('a', STUB);\n", [3]),
        ("function save({ STUB: other }) { fs.writeFileSync('a', STUB); }\n", [2]),
        ("function save({ other: STUB }) { fs.writeFileSync('a', STUB); }\n", []),
        ("function save({ STUB: { other } }) { fs.writeFileSync('a', STUB); }\n", [2]),
        ("function save({ STUB = a ? b : c }) { fs.writeFileSync('a', STUB); }\n", []),
        ("({ STUB: other } = read());\nfs.writeFileSync('a', STUB);\n", [3]),
        ("({ other: STUB } = read());\nfs.writeFileSync('a', STUB);\n", []),
        ("function save(file = fs.writeFileSync('a', STUB)) { let STUB; }\n", [2]),
        ("function save(STUB, file = fs.writeFileSync('a', STUB)) {}\n", []),
        ("const page = <Field id={1} STUB='q' />;\nfs.writeFileSync('a', STUB);\n", [3]),
        ("const page = (\n  <Field\n    id='1'\n    STUB='q'\n  />\n);\nfs.writeFileSync('a', STUB);\n", [8]),
        ("const page = <Field data-STUB='q' />;\nfs.writeFileSync('a', STUB);\n", [3]),
        ("const small = a < b; STUB = 'hello';\nfs.writeFileSync('a', STUB);\n", []),
        ("for (const STUB of all)\n  fs.writeFileSync('a', STUB)\nfs.writeFileSync('b', STUB)\n", [4]),
        ("if (known)\n  STUB = 'hello'\nfs.writeFileSync('a', STUB)\n", []),
        ("if (known) [STUB] = read()\nfs.writeFileSync('a', STUB)\n", []),
        ("for (STUB of all) fs.writeFileSync('a', STUB);\n", []),
        ("for (STUB in all) fs.writeFileSync('a', STUB);\n", []),
        ("async function f() { for await (STUB of all) fs.writeFileSync('a', STUB); }\n", []),
        ("for (const each of STUB) fs.writeFileSync('a', STUB);\n", [2]),
        ("for (let i = 0; i < STUB.length; i += 1) fs.writeFileSync('a', STUB);\n", [2]),
    ],
)
def test_a_javascript_name_is_the_constant_only_where_nothing_else_binds_or_changes_it(source, expected):
    assert js_lines("let STUB = '#!/bin/sh';\n" + source) == expected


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
        "fs.writeFileSync('a', 'echo hi', { other: { mode: 0o755 } });\n",
        "fs.writeFileSync(join('x.sh', '..', 'cfg.yml'), 'a: 1\\nb: 2\\n');\n",
        "function a() { const s = 'data'; fs.writeFileSync('a', s); }\nfunction b() { const s = '#!/bin/sh\\n'; }\n",
        (
            "function a() { const p = 'cfg.yml'; fs.writeFileSync(p, 'a: 1'); }\n"
            "function b() { const p = 'run'; fs.chmodSync(p, 0o755); }\n"
        ),
        "const STUB = '#!/bin/sh' + getText();\nfs.writeFileSync('a', STUB);\n",
        "const STUB = '#!/bin/sh'\n  + getText();\nfs.writeFileSync('a', STUB);\n",
        "const value = '';\nconst TEXT = `${value}\\necho hi`;\nfs.writeFileSync('x.sh', TEXT);\n",
        "const re = /fs.writeFileSync('a', '#!\\/bin\\/sh')/;\n",
        "const page = `fs.writeFileSync('a', '#!/bin/sh') ${name}`;\n",
        "fs.writeFileSync(paths['x.sh'].target, 'a: 1\\nb: 2\\n');\n",
        "fs.writeFileSync(paths['x.sh'], 'a: 1\\nb: 2\\n');\n",
        "fs.writeFileSync(path.join(out, path.basename(file, '.sh')), 'a: 1\\nb: 2\\n');\n",
        "fs.writeFileSync('a', 'echo', { mode: 0o644 as const });\n",
        "fs.writeFileSync('a', 'echo', { mode: '644' });\nfs.chmodSync('a', `644`);\n",
        "fs.writeFileSync('a', 'echo', { [mode]: 0o755 });\n",
        "file = 'a'; fs.writeFileSync(file, 'echo'); file = 'b'; fs.chmodSync(file, 0o755);\n",
        "const NAME = 'x.sh';\n{\n  const NAME = 'cfg.yml';\n  var target = NAME;\n}\nfs.writeFileSync(target, 'a: 1\\nb: 2\\n');\n",
        "if (ok) /writeFileSync('a', '#!\\/bin\\/sh')/.test(input);\n",
    ],
)
def test_javascript_data_and_plain_text_writes_stay_clean(source):
    assert js_lines(source) == []


def test_no_text_behind_a_javascript_write_hides_it_or_stops_the_reader():
    tails = itertools.product(TOKENS, repeat=3)
    assert all(js_lines(f"writeFile('a', '#!/bin/sh');\n{' '.join(tail)}") == [1] for tail in tails)


@pytest.mark.parametrize(
    ("name", "source"),
    [
        ("a.py", 'Path("a").write_text("#!/bin/sh")\n'),
        *((name, "fs.writeFileSync('a', '#!/bin/sh');\n") for name in ("a.js", "a.ts", "a.tsx")),
    ],
)
def test_the_rule_reads_the_written_programs_of_each_language(tmp_path, name, source):
    assert file_bodies(snapshot_of(tmp_path, {name: source}), name) == [(1, "written program", 2)]
