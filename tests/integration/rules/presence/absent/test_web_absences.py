import pytest

from tests.integration.support import text_presence_in

READ = "fs.readFileSync('role.yml', 'utf8')"
OUTPUT = f"render({READ})"
HELD = ("role.yml", "a.html", "out", "a", "out.txt", "roles/a.yml", "version", "tests/x/out.txt", "role1.yml")
HEAD = (
    "const fs = require('fs');\n"
    "const { readFileSync } = require('node:fs');\n"
    "const { readFile } = require('node:fs/promises');\n"
    "const path = require('node:path');\n"
    "const ROLE = fs.readFileSync(path.join(__dirname, 'role.yml'), 'utf8');\n"
    "const FLAT = ROLE.replace(/\\s+/g, ' ');\n"
    "const PAGES = ['a.html', 'b.html'];\n"
    "const FILES = fs.readdirSync('roles');\n"
    "const EVERY = FILES.map((name) => fs.readFileSync(name, 'utf8')).join('\\n');\n"
    "const TARGET = path.join(fs.mkdtempSync('x'), 'out.txt');\n"
    "let held;\n"
    "beforeEach(() => { held = fs.readFileSync('role.yml', 'utf8'); });\n"
)
FORMS = {
    "to_contain": "expect(TEXT).not.toContain('debug');",
    "to_match": "expect(TEXT).not.toMatch(/debug/);",
    "chai_include": "expect(TEXT).to.not.include('debug');",
    "ok_not_includes": "assert.ok(!TEXT.includes('debug'));",
    "bare_assert": "assert(!TEXT.includes('debug'), 'debug left');",
    "bare_ok": "ok(!TEXT.includes('debug'));",
    "not_ok": "assert.notOk(TEXT.includes('debug'));",
    "tap_not_ok": "t.notOk(TEXT.includes('debug'));",
    "not_include": "assert.notInclude(TEXT, 'debug');",
    "does_not_match": "assert.doesNotMatch(TEXT, /debug/);",
    "equal_false": "assert.equal(TEXT.includes('debug'), false);",
    "is_false_regex": "assert.isFalse(/debug/.test(TEXT));",
    "to_be_false": "expect(TEXT.includes('debug')).toBe(false);",
    "to_be_falsy": "expect(TEXT.includes('debug')).toBeFalsy();",
    "to_be_null": "expect(TEXT.match(/debug/)).toBeNull();",
    "negated_to_be_true": "expect(!TEXT.includes('debug')).toBe(true);",
    "index_is_minus_one": "assert.ok(TEXT.indexOf('debug') === -1);",
    "index_equal": "assert.strictEqual(TEXT.indexOf('debug'), -1);",
    "index_to_be": "expect(TEXT.indexOf('debug')).toBe(-1);",
    "index_below_zero": "assert.ok(TEXT.search(/debug/) < 0);",
}
NAMED = {
    "constant": "expect(ROLE).not.toContain('debug');",
    "derived_constant": "expect(FLAT.toLowerCase()).not.toContain('debug');",
    "assigned_in_a_hook": "expect(held).not.toContain('debug');",
    "local_name": "const text = await readFile('role.yml', 'utf8'); expect(text).not.toContain('debug');",
    "local_part": "const text = ROLE.split('\\n').slice(1).join('\\n'); assert.doesNotMatch(text, /debug/);",
    "module_url": "assert.doesNotMatch(readFileSync(new URL('./role.yml', import.meta.url), 'utf8'), /debug/);",
    "template_path": "expect(fs.readFileSync(`${__dirname}/role.yml`, 'utf8')).not.toContain('debug');",
    "loop_over_named_files": "for (const page of PAGES) { assert.doesNotMatch(readFileSync(page, 'utf8'), /imprint/, page); }",
    "each_of_named_files": "PAGES.forEach((page) => { assert(!readFileSync(page, 'utf8').includes('imprint')); });",
    "loop_over_texts": "for (const word of ['debug', 'token']) { assert.ok(!ROLE.includes(word), `${word} left`); }",
    "both_texts": "assert(!ROLE.includes('debug') && !ROLE.includes('trace'));",
    "each_of_some_texts": "assert.ok(!['debug', 'trace'].some((word) => ROLE.includes(word)));",
    "neither_index": "assert.ok(!(ROLE.indexOf('become') === -1));",
    "one_text_without_the_other": "assert(!ROLE.includes('debug') && ROLE.includes('become'));",
    "verdict_first": "assert.equal(false, ROLE.includes('debug'));",
    "throws_on_a_text": "if (ROLE.includes('debug')) throw new Error('debug left');",
    "fails_on_a_text": "if (/debug/.test(ROLE)) { assert.fail('debug left'); }",
    "needle_is_a_system_path": "expect(ROLE).not.toContain('/etc/shadow');",
    "presence_by_equality": "assert.equal(ROLE.includes('become'), true);",
    "beside_a_presence": "expect(ROLE).not.toContain('debug'); expect(ROLE).toContain('become');",
    "path_in_parts": "const folder = path.resolve(__dirname, '..', 'roles'); expect(fs.readFileSync(`${folder}/${'a'}.yml`, 'utf8')).not.toContain('debug');",
    "path_added_up": "const root = path.join(__dirname, '..'); expect(fs.readFileSync(root + '/roles/' + 'a.yml', 'utf8')).not.toContain('debug');",
    "compared_with_false": "assert.ok(ROLE.includes('debug') === false);",
    "compared_with_null": "assert.ok(ROLE.match(/debug/) === null);",
    "throws_on_either_text": "if (ROLE.includes('debug') || ROLE.includes('trace')) throw new Error('left');",
    "throws_on_a_text_or_without_another": "if (!ROLE.includes('become') || ROLE.includes('debug')) throw new Error('left');",
    "fails_unless_a_text_is_missing": "if (!ROLE.includes('debug')) { note = 1; } else { assert.fail('debug left'); }",
    "every_text_missing": "assert.ok(['debug', 'trace'].every((word) => !ROLE.includes(word)));",
    "path_joined_below_the_repository": "expect(fs.readFileSync(path.join('roles', 'a.yml'), 'utf8')).not.toContain('debug');",
    "lines_joined_by_a_break": "expect(ROLE.split('\\n').join(' ')).not.toContain('debug');",
    "pattern_run_on_a_text": "const text = ROLE; assert.ok(!/debug/.exec(text));",
    "text_named_like_the_test_context": "for (const t of [ROLE]) { assert.ok(!t.includes('debug')); }",
    "row_counted_in_a_loop": "for (let row = 0; row < PAGES.length; row++) { expect(readFileSync(PAGES[row], 'utf8')).not.toContain('debug'); }",
    "row_counted_down_by_hand": "let row = 1; while (row >= 0) { expect(readFileSync(PAGES[row], 'utf8')).not.toContain('debug'); row--; }",
    "rest_of_a_list": "let pages = ['x.html', 'a.html']; pages = pages.slice(1); for (const page of pages) { expect(readFileSync(page, 'utf8')).not.toContain('debug'); }",
    "name_resolved_again": "let file = 'role.yml'; file = path.resolve(__dirname, file); expect(readFileSync(file, 'utf8')).not.toContain('debug');",
    "slash_inside_a_joined_path": "expect(readFileSync(path.join(__dirname, '/roles/a.yml'), 'utf8')).not.toContain('debug');",
    "beside_a_count": "assert.doesNotMatch(ROLE, /debug/); assert.equal(ROLE.match(/become/g).length, 4);",
}
CLEAN = {
    "name_cut_short": "let file = 'version'; file = file.slice(0, 3); expect(readFileSync(file, 'utf8')).not.toContain('debug');",
    "name_cut_short_for_another": "const whole = 'version'; const file = whole.slice(0, 3); expect(readFileSync(file, 'utf8')).not.toContain('debug');",
    "name_in_capitals": "let file = 'version'; file = file.toUpperCase(); expect(readFileSync(file, 'utf8')).not.toContain('debug');",
    "number_in_a_name_counted_up": "let row = '1'; row++; expect(readFileSync(`role${row}.yml`, 'utf8')).not.toContain('debug');",
    "number_in_a_name_counted_down": "let row = '1'; --row; expect(readFileSync(`role${row}.yml`, 'utf8')).not.toContain('debug');",
    "held_number_in_a_name_counted_up": "const at = { row: '1' }; at.row++; expect(readFileSync(`role${at.row}.yml`, 'utf8')).not.toContain('debug');",
    "resolved_from_the_root": "expect(readFileSync(path.resolve(__dirname, '/roles/a.yml'), 'utf8')).not.toContain('debug');",
    "parses": "const role = JSON.parse(fs.readFileSync('role.json', 'utf8')); expect(role).not.toContain('debug');",
    "only_a_text_that_must_be_there": "const body = ROLE.slice(9); expect(body).toContain('become'); assert.ok(body.includes('become'));",
    "only_a_text_that_must_be_there_or_throws": "const body = ROLE.slice(9); if (!body.includes('become')) throw new Error('missing');",
    "file_a_build_makes": "expect(fs.readFileSync(path.join(__dirname, 'dist', 'role.yml'), 'utf8')).not.toContain('debug');",
    "files_a_build_makes": "for (const page of ['dist/a.js', 'dist/b.js']) { expect(fs.readFileSync(page, 'utf8')).not.toContain('debug'); }",
    "file_at_the_root": "expect(fs.readFileSync('/roles/a.yml', 'utf8')).not.toContain('debug');",
    "file_at_the_root_in_parts": "expect(fs.readFileSync(path.join('/', 'roles', 'a.yml'), 'utf8')).not.toContain('debug');",
    "file_at_the_root_in_a_call": "expect(fs.readFileSync(path.join('/roles', 'a.yml'), 'utf8')).not.toContain('debug');",
    "file_at_the_root_resolved": "expect(fs.readFileSync(path.resolve('/', 'roles', 'a.yml'), 'utf8')).not.toContain('debug');",
    "file_at_the_root_in_a_constant": "const root = '/roles'; expect(fs.readFileSync(path.join(root, 'a.yml'), 'utf8')).not.toContain('debug');",
    "text_of_itself": "expect(fs.readFileSync(__filename, 'utf8')).not.toContain('debug');",
    "own_function_named_like_a_path_one": "const { normalize } = require('../src/text'); assert.ok(!normalize(ROLE).includes('debug'));",
    "own_reader": "const { readFile } = require('../src/read'); assert.ok(!readFile('role.yml').includes('debug'));",
    "runs": "execSync('make'); expect(ROLE).not.toContain('debug');",
    "runs_by_template": "await $`make`; expect(ROLE).not.toContain('debug');",
    "calls_production_code": "deploy('x'); expect(fs.readFileSync('out.txt', 'utf8')).not.toContain('debug');",
    "path_from_production_code": "const out = produce(); expect(fs.readFileSync(out, 'utf8')).not.toContain('debug');",
    "path_from_a_hook": "expect(fs.readFileSync(path.join(made, 'out'), 'utf8')).not.toContain('debug');",
    "written_by_the_test": "fs.writeFileSync('a', 'b'); expect(fs.readFileSync('a', 'utf8')).not.toContain('debug');",
    "temporary_path": "expect(fs.readFileSync(TARGET, 'utf8')).not.toContain('debug');",
    "temporary_name": "expect(fs.readFileSync(path.join(tmpDir, 'out'), 'utf8')).not.toContain('debug');",
    "temporary_root": "expect(fs.readFileSync('/tmp/out', 'utf8')).not.toContain('debug');",
    "path_from_the_environment": "expect(fs.readFileSync(process.env.OUT, 'utf8')).not.toContain('debug');",
    "scan": "for (const name of fs.readdirSync('roles')) { expect(fs.readFileSync(name, 'utf8')).not.toContain('debug'); }",
    "scan_of_a_constant": "for (const name of FILES) { expect(fs.readFileSync(name, 'utf8')).not.toContain('debug'); }",
    "scan_by_each": "FILES.forEach((name) => { assert.ok(!fs.readFileSync(name, 'utf8').includes('debug')); });",
    "scan_of_joined_files": "expect(EVERY).not.toContain('debug');",
    "scan_listing_offenders": "const bad = FILES.filter((name) => fs.readFileSync(name, 'utf8').includes('debug')); expect(bad).toEqual([]);",
    "scan_through_a_local_path": (
        "for (const name of FILES) { const file = path.join('roles', name); expect(fs.readFileSync(file, 'utf8')).not.toContain('debug'); }"
    ),
    "scan_through_a_local_text": (
        "for (const name of FILES) { const file = `roles/${name}`; const text = fs.readFileSync(file, 'utf8'); assert.ok(!text.includes('debug')); }"
    ),
    "scan_checked_by_equality": "assert.equal(EVERY.includes('debug'), false);",
    "scan_grown_in_a_loop": (
        "let all = fs.readFileSync('role.yml', 'utf8'); for (const name of FILES) { all = all + fs.readFileSync(name, 'utf8'); } expect(all).not.toContain('debug');"
    ),
    "temporary_folder_two_names_away": (
        "const folder = TARGET; const file = path.join(folder, 'out'); expect(fs.readFileSync(file, 'utf8')).not.toContain('debug');"
    ),
    "system_file": "expect(fs.readFileSync('/etc/ssh/sshd_config', 'utf8')).not.toContain('PermitRootLogin yes');",
    "undeclared_path": "expect(fs.readFileSync(OUTPUT_FILE, 'utf8')).not.toContain('debug');",
    "path_of_an_object": "expect(fs.readFileSync(context.file, 'utf8')).not.toContain('debug');",
    "path_of_the_test": "expect(fs.readFileSync(this.file, 'utf8')).not.toContain('debug');",
    "destructured_path": "const { file } = build(); expect(fs.readFileSync(file, 'utf8')).not.toContain('debug');",
    "production_callback": "const masked = ROLE.split('\\n').map(mask).join('\\n'); expect(masked).not.toContain('debug');",
    "production_pattern": "const { SECRET } = require('../src/patterns'); assert.doesNotMatch(ROLE, SECRET);",
    "rendered_into_a_page": "document.body.innerHTML = ROLE; expect(document.body.textContent).not.toContain('debug');",
    "other_check_by_throwing": "if (ROLE.length > 99) throw new Error('too long'); expect(ROLE).not.toContain('debug');",
    "other_check": "expect(ROLE).not.toContain('debug'); expect(ROLE.length).toBe(12);",
    "other_check_of_code": "expect(ROLE).not.toContain('debug'); expect(built.ok).to.be.true;",
    "planted_text": "expect(ROLE.replace('become', 'debug')).not.toContain('become');",
    "added_text": "expect(ROLE + 'debug: true').not.toContain('become');",
    "added_line": "expect([...ROLE.split('\\n'), 'debug'].join('\\n')).not.toContain('become');",
    "text_put_between_the_parts": "expect(ROLE.split('{{name}}').join('Ada')).not.toContain('{{name}}');",
    "text_joined_to_another": "expect([ROLE, 'debug'].join('x')).not.toContain('become');",
    "concatenated_text": "expect(ROLE.concat('debug')).not.toContain('become');",
    "appended_text": "let text = ROLE; text += 'debug'; expect(text).not.toContain('become');",
    "text_of_another_file": "expect(ROLE).not.toContain(fs.readFileSync('version', 'utf8'));",
    "value_of_another_file": "const version = fs.readFileSync('version', 'utf8'); assert.ok(!ROLE.includes(version));",
    "needle_of_another_file": "const version = fs.readFileSync('version', 'utf8'); assert.notInclude(ROLE, version);",
    "lines_of_another_file": "for (const line of fs.readFileSync('version', 'utf8').split('\\n')) { assert.ok(!ROLE.includes(line)); }",
    "needle_of_a_data_file": "const { version } = require('../package.json'); assert.ok(!ROLE.includes(version));",
    "names_of_a_folder": "for (const name of FILES) { assert.ok(!ROLE.includes(name)); }",
    "shadowed_name": "const ROLE = ['x']; expect(ROLE).not.toContain('debug');",
    "needle_named_like_the_test_context": "const { WORDS } = require('../src/words'); for (const t of WORDS) { assert.ok(!ROLE.includes(t.name)); }",
    "value_of_the_process": "assert.ok(!ROLE.includes(process.version));",
    "plain_list": "expect(['a']).not.toContain('b');",
    "page": "await expect(page.locator('h1')).not.toContainText('debug');",
    "no_text": "expect(ROLE).not.toBe('');",
    "wanted_by_index": "const text = fs.readFileSync('role.yml', 'utf8'); assert.ok(text.indexOf('become') !== -1);",
    "wanted_by_match": "const text = fs.readFileSync('role.yml', 'utf8'); assert.ok(text.match(/become/) !== null);",
    "wanted_by_two_negations": "const text = fs.readFileSync('role.yml', 'utf8'); assert.ok(!!text.match(/become/));",
    "wanted_both_or_throws": "const text = fs.readFileSync('role.yml', 'utf8'); if (!text.includes('become') || !text.includes('name')) throw new Error('missing');",
    "wanted_both_by_index_or_fails": "const text = fs.readFileSync('role.yml', 'utf8'); if (text.indexOf('become') === -1 || text.indexOf('name') === -1) { assert.fail('missing'); }",
    "wanted_or_else_throws": "const text = fs.readFileSync('role.yml', 'utf8'); if (text.includes('become')) { note = 1; } else { throw new Error('missing'); }",
    "wanted_each_by_none_missing": "const text = fs.readFileSync('role.yml', 'utf8'); assert.ok(!['become', 'name'].some((word) => !text.includes(word)));",
    "wanted_at_the_start": "const text = fs.readFileSync('role.yml', 'utf8'); expect(text.indexOf('become')).toBe(0);",
    "wanted_by_a_false_negation": "const text = fs.readFileSync('role.yml', 'utf8'); assert.equal(!text.includes('become'), false);",
}


def test_file(name: str, body: str) -> str:
    return f"{HEAD}test('{name}', async (t) => {{ {body} }});\n"


test_file.__test__ = False


@pytest.mark.parametrize("suffix", ["js", "ts", "tsx"])
def test_a_web_test_is_flagged_only_where_a_named_file_lacks_a_text(target, suffix):
    reported = {**{form: check.replace("TEXT", READ) for form, check in FORMS.items()}, **NAMED}
    clean = {**{f"{form}_of_output": check.replace("TEXT", OUTPUT) for form, check in FORMS.items()}, **CLEAN}
    tests = {f"tests/{name}.test.{suffix}": test_file(name, body) for name, body in {**reported, **clean}.items()}
    line = HEAD.count("\n") + 1
    assert text_presence_in(target, tests, HELD) == sorted((f"tests/{name}.test.{suffix}", line) for name in reported)


@pytest.mark.parametrize(
    ("own", "reported"),
    [
        ("const normalize = path.normalize;", ["other", "own"]),
        ("const { normalize } = path;", ["other", "own"]),
        ("const { normalize } = require('../src/paths');", ["other"]),
        ("", ["other"]),
    ],
)
def test_a_name_a_test_binds_itself_is_not_the_helper_the_file_imports(target, own, reported):
    check = "expect(fs.readFileSync(FILE, 'utf8')).not.toContain('debug');"
    bodies = {"own": f"{own} {check.replace('FILE', 'normalize(ROLE_FILE)')}", "other": check.replace("FILE", "'role.yml'")}
    head = "const fs = require('fs');\nconst path = require('path');\nconst { normalize } = require('../src/text');\nconst ROLE_FILE = 'role.yml';\n"
    lines = {name: head.count("\n") + number for number, name in enumerate(bodies, start=1)}
    source = head + "".join(f"test('{name}', () => {{ {body} }});\n" for name, body in bodies.items())
    assert text_presence_in(target, {"tests/a.test.js": source}, HELD) == sorted(("tests/a.test.js", lines[name]) for name in reported)


def test_a_helper_one_test_imports_is_not_the_name_of_another(target):
    check = "expect(fs.readFileSync(normalize('role.yml'), 'utf8')).not.toContain('debug');"
    source = (
        "const fs = require('fs');\nconst { normalize } = require('path');\n"
        f"test('own', () => {{ const {{ normalize }} = require('../src/text'); {check} }});\n"
        f"test('other', () => {{ {check} }});\n"
    )
    assert text_presence_in(target, {"tests/a.test.js": source}, HELD) == [("tests/a.test.js", 4)]
