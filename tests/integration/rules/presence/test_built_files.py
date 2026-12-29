import pytest

from tests.integration.support import findings_of_rule

RULE = "test.text-presence"
COMMITTED = "expect(fs.readFileSync('role.yml', 'utf8')).toContain('become');"
UNTRACKED = "expect(fs.readFileSync('dist/main.js', 'utf8')).toContain('become');"
REPORTED = [
    COMMITTED,
    "expect(fs.readFileSync(buildPath('role.yml'), 'utf8')).toContain('become');",
    f"{UNTRACKED} {COMMITTED}",
    "expect(fs.readFileSync(ROLE, 'utf8')).toContain('main.js');",
    "expect(fs.readFileSync('role.yml', 'utf8')).toContain('outDir');",
    "const up = '..'; expect(fs.readFileSync(path.join(stats.outputPath, up, 'role.yml'), 'utf8')).toContain('become');",
    "let at = 'dist/main.js'; [at] = ['role.yml']; expect(fs.readFileSync(at, 'utf8')).toContain('become');",
    "expect(fs.readFileSync(new URL('../role.yml', stats.outputPath), 'utf8')).toContain('become');",
    "expect(fs.readFileSync(stats.outputPath.replace?.('dist', 'src') + '/role.yml', 'utf8')).toContain('become');",
]
CLEAN = [
    f"bundle('role'); {COMMITTED}",
    UNTRACKED,
    "expect(fs.readFileSync(path.join(stats.outputPath, 'role.yml'), 'utf8')).toContain('become');",
    "const sub = 'web'; expect(fs.readFileSync(path.join(stats.outputPath, sub, 'role.yml'), 'utf8')).toContain('become');",
    "expect(fs.readFileSync(new URL('./role.yml', stats.outputPath), 'utf8')).toContain('become');",
    "expect(fs.readFileSync(path.join(__dirname, 'role.yml'), 'utf8')).toContain('become');",
    "expect(fs.readFileSync(__filename, 'utf8')).toContain('become');",
]
WRITES = "fs.writeFileSync('role.yml', 'become: true');"
HOOKS = ("beforeAll", "beforeEach", "before", "test.beforeAll")


def group(hook: str, body: str) -> str:
    return f"describe('group', () => {{\n  {hook}(() => {{ {body} }});\n  it('names it', () => {{ {COMMITTED} }});\n}});\n"


def reported(target, name: str, source: str) -> list:
    target.write(name, source)
    target.write("role.yml", "become: true\n")
    target.commit()
    return [line for _path, line in findings_of_rule(target.check("--all", "--json"), RULE)]


@pytest.mark.parametrize("name", ["tests/role.test.js", "tests/role.test.ts", "tests/role.test.tsx"])
def test_a_test_of_a_file_its_build_wrote_is_clean(target, name):
    source = "".join(f"test('case', () => {{ {body} }});\n" for body in [*REPORTED, *CLEAN])
    assert reported(target, name, source) == list(range(1, len(REPORTED) + 1))


@pytest.mark.parametrize("name", ["role.test.js", "role.test.ts", "role.test.tsx"])
def test_a_hook_that_writes_the_file_clears_only_its_own_group(target, name):
    written = "// \u00e4\u20ac\n" + "".join(group(hook, WRITES) for hook in HOOKS)
    source = written + group("beforeAll", "connect();")
    assert reported(target, name, source) == [written.count("\n") + 3]
