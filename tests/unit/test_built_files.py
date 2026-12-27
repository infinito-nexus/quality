from types import SimpleNamespace

import pytest

from quality.adapters.builtfiles import built_groups, reads_built, within
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

TRACKED = frozenset({"role.yml", "web/page.html", "web/tests/data.json"})
SNAPSHOT = SimpleNamespace(tracked=TRACKED, basenames=frozenset(path.rpartition("/")[2] for path in TRACKED))
SIZE = 1_000


def judged(body: str) -> bool:
    return reads_built(f"it('main.js', () => {{ {body} }})", "web/tests/page.test.js", SNAPSHOT)


@pytest.mark.parametrize(
    "body",
    [
        "readFileSync('dist/main.js')",
        "Deno.readTextFile(`main.js`)",
        "readFileSync(path.join(__dirname, 'page.html'))",
        "readFileSync(path.join(__dirname, './page.html'))",
        "const at = 'out/main.js'; expect(readFileSync(at)).toContain('role.yml')",
        "assert.include(readFileSync('main.js'), 'x'); assert.include(text, 'role.yml')",
        r"say('it isn\'t'); readFileSync('main.js')",
        "readFileSync(join(stats.outputPath, 'page.html'))",
        "const at = join(OUT,\n  'main.js')\n  expect(readFileSync(at)).toContain('role.yml')",
        "let at: string = 'main.js'; readFileSync(at)",
        "readFileSync(root + '/main.js')",
        "readFileSync(new URL('./main.js', import.meta.url))",
        "readFileSync(path.join(ROOT, 'role.yml', 'main.js'))",
        "const outDir = stats?.outputPath; readFileSync(path.join(outDir, name))",
        "readFileSync(/* not role.yml, 'role.yml' */ 'main.js')",
        "const dir = stats.outputPath; const file = path.join(dir, 'role.yml'); readFileSync(file)",
        "readFileSync(stats.toJson().outputPath + '/role.yml')",
        "readFileSync(join(getRoot('a'), stats.outputPath, 'role.yml'))",
        "readFileSync(join(stats.outputPath, getName()))",
        "let at = 'main.js'; if (at === b && at == c) readFileSync(at)",
        "let at = 'main.js'; if (at != b && at >= c) readFileSync(at)",
        "readFileSync(join(__dirname, '..', stats.outputPath, 'index.html'))",
        "const dir = resolve(__dirname, '../..', config.outDir); readFileSync(join(dir, 'role.yml'))",
        "readFileSync(join(stats.outputPath, name.toLowerCase()))",
        r"readFileSync(join(stats.outputPath, name.replace('\\', '/')))",
        r"readFileSync(join(stats.outputPath, name.split('\\').join('/')))",
        "readFileSync(join(stats.outputPath, relative('..', file)))",
        "readFileSync(stats.outputPath + '/' + names[0])",
        "readFileSync(join(stats.outputPath, 'assets/../role.yml'))",
        "readFileSync(join(stats.outputPath, './a/b/../../role.yml'))",
        "readFileSync(stats.outputPath + '/assets/../role.yml')",
        "readFileSync(join(stats.outputPath, __dirname, 'data.json'))",
        "readFileSync(join(resolve(stats.outputPath, 'a'), __dirname, 'data.json'))",
        "readFileSync(resolve(__dirname, stats.outputPath, 'role.yml'))",
        "readFileSync(resolve(stats.outputPath, join('a', __dirname, 'data.json')))",
    ],
)
def test_a_file_no_commit_holds_was_built(body):
    assert judged(body)


@pytest.mark.parametrize(
    "body",
    [
        "readFileSync('role.yml')",
        "readFileSync(buildPath('role.yml'))",
        "readFileSync('../page.html')",
        "readFileSync(path.join(__dirname, 'data.json'))",
        "readFileSync(path.join(__dirname, '..', 'page.html'))",
        "readFileSync(path.resolve(__dirname, '../page.html'))",
        "readFileSync(`roles/${name}.js`)",
        "readFileSync('main.js'); readFileSync('role.yml')",
        "readFileSync(ROLE)",
        "expect(readFileSync(ROLE)).toMatch('main.js')",
        "assert.match(text, 'main.js'); readFileSync(ROLE)",
        "readFileSync(ROLE); visit('https://example.org/main.js')",
        "expect(ROLE).toContain('x'); say('main.js')",
        "expect(readFileSync('role.yml')).toContain('outDir')",
        "expect(readFileSync('role.yml')).toMatch(/outputPath/)",
        "expect(readFileSync(PAGE)).toMatch(/src='main.js'/)",
        "for (const key of ['spec.image', 'app.name']) check(readFileSync(ROLE), key)",
        "assert.include(readFileSync(ROLE, 'utf8'), 'main.js')",
        "readFileSync(join(ROLES, name + '.yml'))",
        "readFileSync('main.js' + suffix)",
        "readFileSync(ROLE.replace('.tpl', '.yml'))",
        "/* see 'main.js' */ readFileSync(ROLE)",
        "const at = 'main.js'; { const at = 'role.yml'; readFileSync(at) }",
        "const at = 'main.js'; readFileSync(paths.at)",
        "const at = 'main.js'; readFileSync(pick(() => { return at; }))",
        "readFileSync(readFileSync('main.js'))",
        "readFileSync(path.join(ROOT, 'nginx/conf.d', name))",
        "const dir = path.join(ROOT, 'nginx/conf.d'); readFileSync(path.join(dir, name))",
        "readFileSync(config.get('paths.role'))",
        "readFileSync(files['main.js'])",
        "let at = 'main.js'; at = 'role.yml'; readFileSync(at)",
        "let at = 'main.js'; at += '.yml'; readFileSync(at)",
        "let at = 'dist/main.js'; at &&= 'role.yml'; readFileSync(at)",
        "let at = 'dist/main.js'; at ||= 'role.yml'; readFileSync(at)",
        "let at = 'dist/main.js'; at ??= 'role.yml'; readFileSync(at)",
        "let dir = stats.outputPath; const at = join(dir, 'role.yml'); dir = ROLES; readFileSync(at)",
        "readFileSync(getSource(stats.outputPath))",
        "readFileSync(getSource(join(ROOT, stats.outputPath)))",
        "const dir = stats.outputPath; readFileSync(getSource(dir))",
        "readFileSync(files[stats.outputPath])",
        "readFileSync(join(stats.outputPath, '..', 'role.yml'))",
        "readFileSync(join(stats.outputPath, '../role.yml'))",
        "readFileSync(join(stats.outputPath, relative('..', file), '../role.yml'))",
        "readFileSync(join(stats.outputPath, 'assets/../../role.yml'))",
        "readFileSync(join(stats.outputPath, './../a/role.yml'))",
        "readFileSync(stats.outputPath + '/../role.yml')",
        "readFileSync(join(stats.outputPath, `${name}/../role.yml`))",
        "readFileSync(resolve(stats.outputPath, __dirname, 'data.json'))",
        "const dir = stats.outputPath; readFileSync(resolve(dir, __dirname, 'data.json'))",
        "readFileSync(resolve(join(stats.outputPath, 'a'), __dirname, 'data.json'))",
        "readFileSync(resolve(stats.outputPath, '/srv/role.yml'))",
        "readFileSync(resolve(stats.outputPath, join(__dirname, 'data.json')))",
        "readFileSync(resolve(stats.outputPath, resolve(__dirname, 'data.json')))",
        "readFileSync(path.resolve(stats.outputPath, path.join(__dirname, 'data.json')))",
        "readFileSync(resolve(join(stats.outputPath, '/assets'), __dirname, 'data.json'))",
        "readFileSync(stats.outputPath + '-old/../role.yml')",
        r"readFileSync(join(stats.outputPath, '\x2e\x2e/role.yml'))",
        "readFileSync(stats.outputPath.replace('dist', 'src') + '/role.yml')",
        "readFileSync(stats.outputPath?.replace('dist', 'src') + '/role.yml')",
        "readFileSync(stats.outputPath.split('/dist')[0] + '/role.yml')",
        "readFileSync(join(stats.outputPath, 'role.yml').replace('dist', 'src'))",
        "readFileSync((stats.outputPath + '/role.yml').replace('dist', 'src'))",
        "const dir = stats.outputPath; readFileSync(join(dir.replace('/dist', ''), 'role.yml'))",
        r"readFileSync('ro\x6ce.yml')",
        r"readFileSync('role\u002eyml')",
        "readFileSync(custom ? 'main.js' : ROLE)",
        "readFileSync(custom || 'main.js')",
        "const outputPath = path.join(ROOT, 'role.yml'); readFileSync(outputPath)",
        "readFileSync(new URL('../role.yml', import.meta.url))",
    ],
)
def test_any_other_text_may_be_a_committed_file(body):
    assert not judged(body)


def groups_of(text: str) -> list:
    return [text[start:end] for start, end in built_groups(text)]


@pytest.mark.parametrize(
    "hook",
    [
        "beforeAll(() => { fs.writeFileSync(at, QxQ); })",
        "before(async () => { await build(); })",
        "beforeEach(buildSite)",
        "test.beforeAll(bundle, 5000)",
        "beforeAll(() => { if (a) { spawn(QmakeQ); } })",
        "beforeAll(() => { build(a.replace(/[{]/, QQ).match(/[(]/g)); })",
        "beforeAll(() => { build(`server {\n  listen;`, x => /`{/); })",
        "beforeAll(() => { if (!/{/.test(a)) return /\\/[/{]/; build(a / b, c / d); })",
        "beforeAll(() => { build(); const ratio = a.return / 2; })",
    ],
)
def test_a_hook_that_builds_names_its_own_block(hook):
    hook = hook.replace("Q", "'")
    assert groups_of(f"a(() => {{ {hook}; b(); }}); c(() => {{ d(); }});") == [f"{{ {hook}; b(); }}"]
    assert groups_of(f"{hook}; a(() => {{ b(); }});") == [f"{hook}; a(() => {{ b(); }});"]


@pytest.mark.parametrize(
    "text",
    [
        "a(() => { beforeAll(() => { connect(); }); build(); });",
        "a(() => { beforeAll(() => { open(buildPath(at)); }); });",
        "a(() => { beforeAll(connect); buildSite; });",
        "a(() => { list.before(build); });",
        "a(() => { afterAll(() => { build(); }); });",
        "a(() => { beforeAll(() => { fits(/[(]/); }); it(1, () => { build(); }); });",
    ],
)
def test_any_other_block_stays_checked(text):
    assert groups_of(text) == []


def test_a_place_is_looked_up_in_the_ranges():
    spans = [(2, 5), (8, 9)]
    assert [place for place in range(11) if within(spans, place)] == [2, 3, 4, 8]


@pytest.mark.parametrize(
    "piece",
    [
        r"\"",
        '"',
        "`'\"",
        "/*",
        "readFileSync(",
        "readFileSync(a, ",
        "resolve(stats.outputPath, __dirname, ",
        "a/../",
        "const a = b + ",
        "const a = 'm.js'; readFileSync(a);",
        "beforeAll(() => { a(b); ",
        "beforeAll(() => { build(); }); ",
        "beforeAll(",
        "{ ",
        "buildbuild",
        "/[",
        "!/a[",
        "= / ",
        "`",
        "a = ",
    ],
)
def test_a_long_text_is_read_in_linear_time(piece):
    for judge in (judged, built_groups):
        found = slowdowns(judge, SIZE, lambda size: f"readFileSync({piece * size}")
        assert found[-1] < SLOWDOWN_LIMIT, found
