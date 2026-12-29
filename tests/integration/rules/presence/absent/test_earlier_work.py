import pytest

from tests.integration.support import text_presence_in

HEAD = "const fs = require('fs');\nconst path = require('path');\n"
ABSENT = "test('nothing left', () => { expect(fs.readFileSync(FILE, 'utf8')).not.toContain('debug'); });\n"
PRESENT = "test('role', () => { assert.ok(ROLE.includes('become')); });\n"
READ = "const ROLE = fs.readFileSync('role.yml', 'utf8');\n"
FILE = "const FILE = 'dist/app.js';\n"
MODULE = HEAD.replace("const fs = require('fs');", "import fs from 'node:fs';").replace("const path = require('path');", "import path from 'node:path';")
HELD = ("role.yml", "dist/app.js", "out.txt")
BUILDS = (
    "npx webpack-cli --mode production",
    "npx vite@5",
    "node node_modules/webpack/bin/webpack.js",
    "node scripts/dist.js",
    "./dist.sh",
    "npm run -s dist",
    "npm run prod:dist",
    "yarn workspace web dist",
    "cp -r src dist",
)
READS = ("npm ls webpack", "npm install --save-dev vite", "yarn why rollup", "tsc -v", "npx webpack --version", "cat webpack.config.js", "node dist/cli.js")
OWN_CALLS = (
    "resolve('out');\n",
    "{ resolve('out'); }\n",
    "export const out = resolve('out');\n",
    "while (resolve('out')) { }\n",
    "switch (resolve('out')) { default: }\n",
)
RUNS_FIRST = {
    "object_that_writes": HEAD + FILE + "new Report('out.txt');\n" + ABSENT,
    "object_that_is_kept": HEAD + FILE + "const report = new Report('out.txt');\n" + ABSENT,
    "exported_run": MODULE + FILE + "export const done = await run();\n" + ABSENT,
    "bare_block": HEAD + FILE + "{ deploy(); }\n" + ABSENT,
    "bare_block_of_a_suite": HEAD + "describe('app', () => {\n" + FILE + "{ const code = deploy(); }\n" + ABSENT + "});\n",
    "loop_without_a_list": HEAD + FILE + "while (pending()) { }\n" + ABSENT,
    "choice_of_a_run": HEAD + FILE + "switch (process.platform) { default: deploy(); }\n" + ABSENT,
    "load_that_renders": HEAD + FILE + "loadAndRender('out.txt');\n" + ABSENT,
    "load_that_renders_and_is_kept": HEAD + FILE + "const page = loadAndRender('out.txt');\n" + ABSENT,
    "load_whose_value_is_dropped": HEAD + FILE + "await loadSite('out.txt');\n" + ABSENT,
    "module_awaited": MODULE + FILE + "await import('../scripts/build.js');\n" + ABSENT,
    "module_started": MODULE + FILE + "import(`../scripts/build.js`);\n" + ABSENT,
    "promise_of_a_module": MODULE + "import { ready } from '../scripts/build.js';\n" + FILE + "await ready;\n" + ABSENT,
    "promise_of_an_object": MODULE + "import site from '../scripts/build.js';\n" + FILE + "const out = await site.ready;\n" + ABSENT,
    "other_test_runs_dist": HEAD + FILE + "test('builds', () => { execSync('npm run dist'); });\n" + ABSENT,
    "other_test_runs_a_bundler": HEAD + FILE + "test('builds', () => { expect(spawnSync('npx', ['vite', '--mode', 'test']).status).toBe(0); });\n" + ABSENT,
    "other_test_calls_a_bundler": HEAD + FILE + "test('builds', async () => { await webpack(config); });\n" + ABSENT,
    "other_test_calls_a_bundler_by_a_method": HEAD + FILE + "test('builds', async () => { const out = await tools.rollup(config); });\n" + ABSENT,
    "module_started_and_forgotten": MODULE + FILE + "void import('../scripts/build.js');\n" + ABSENT,
    "module_awaited_behind_a_directive": MODULE + FILE + "await import(/* webpackIgnore: true */ '../scripts/build.js');\n" + ABSENT,
    "module_awaited_by_its_address": MODULE + FILE + "await import(new URL('../scripts/build.js', import.meta.url));\n" + ABSENT,
    "other_test_runs_dist_by_a_list": HEAD + FILE + "test('builds', () => { spawnSync('npm', ['run', 'dist']); });\n" + ABSENT,
    "other_test_runs_a_bundler_by_its_path": HEAD + FILE + "test('builds', () => { execSync('node_modules/.bin/webpack --mode production'); });\n" + ABSENT,
    "exported_class_that_starts": MODULE + FILE + "export class Site { static { deploy(); } }\n" + ABSENT,
    "class_that_starts": HEAD + FILE + "const Site = class { static out = deploy(); };\n" + ABSENT,
    "other_test_runs_a_command_in_backticks": HEAD + FILE + "test('builds', async () => { await $`vite`; });\n" + ABSENT,
    "other_test_checks_the_types_and_bundles": HEAD + FILE + "test('builds', () => { execSync('tsc --noEmit && npx webpack'); });\n" + ABSENT,
    "other_test_starts_what_it_made": HEAD + FILE + "test('builds', () => { execSync('tsc -p a && node dist/cli.js --help'); });\n" + ABSENT,
    **{
        f"other_test_builds_by_command_{number}": HEAD + FILE + f"test('builds', () => {{ execSync('{command}'); }});\n" + ABSENT
        for number, command in enumerate(BUILDS)
    },
    **{
        f"own_function_named_like_a_path_operation_{number}": MODULE + "import { resolve } from '../src/role.js';\n" + FILE + call + ABSENT
        for number, call in enumerate(OWN_CALLS)
    },
    "other_test_compiles_the_types": HEAD + FILE + "test('builds', () => { execSync('tsc && node check.js'); });\n" + ABSENT,
}
OWN_PARAMETER = {
    "fixture_of_a_path": HEAD + FILE + ABSENT.replace("()", "({ FILE })", 1),
    "fixture_among_others": HEAD + FILE + ABSENT.replace("()", "async ({ page, FILE }, info)", 1),
    "fixture_under_another_name": HEAD + FILE + ABSENT.replace("()", "({ page: FILE })", 1),
    "fixture_without_brackets": HEAD + FILE + ABSENT.replace("()", "FILE", 1),
    "fixture_of_a_function": HEAD + FILE + ABSENT.replace("() =>", "function ({ FILE })", 1),
    "fixture_of_a_text": HEAD + READ + PRESENT.replace("()", "({ ROLE })", 1),
    "fixture_of_a_text_compared": HEAD + READ + "test('role', async ({ ROLE }) => { assert.equal(ROLE.split('x')[0], 'become'); });\n",
    "fixture_with_a_default": HEAD + READ + PRESENT.replace("()", "({ ROLE = '' })", 1),
    "fixture_of_a_list": HEAD + READ + PRESENT.replace("()", "([, ROLE])", 1),
}
ONLY_NAMED = {
    "address_and_date": HEAD + FILE + "const base = new URL('.', 'file:///a/');\nconst now = new Date();\nconst reader = new TextDecoder();\n" + ABSENT,
    "exported_path": MODULE + "export const FILE = path.join('dist', 'app.js');\n" + ABSENT,
    "block_of_constants": HEAD + FILE + "{ const other = path.join('dist', 'app.js'); }\n" + ABSENT,
    "block_around_the_test": HEAD + FILE + "{\n" + ABSENT + "}\n",
    "parts_that_are_loaded": HEAD + FILE + "const { part } = loadParts('dist');\nconst other = loadParts('dist').other;\n" + ABSENT,
    "module_that_is_kept": MODULE + FILE + "const { helper } = await import('./helper.js');\n" + ABSENT,
    "module_of_a_package": MODULE + FILE + "await import('dotenv/config');\n" + ABSENT,
    "other_test_runs_a_linter": HEAD + FILE + "test('lints', () => { execSync('npm run lint'); });\n" + ABSENT,
    "other_test_names_a_bundler": HEAD + FILE + "test('config', () => { expect(webpackConfig('prod').mode).toBe('webpack'); });\n" + ABSENT,
    "other_fixture": HEAD + FILE + ABSENT.replace("()", "async ({ page }, info)", 1),
    "fixture_of_another_test": HEAD + FILE + ABSENT.replace("()", "({ FILE })", 1).replace("nothing left", "own") + ABSENT,
    "objects_that_only_hold": HEAD + FILE + "const query = new URLSearchParams('a=b');\nconst bytes = new Uint8Array(4);\nconst bus = new events.EventEmitter();\nconst weak = new WeakRef({});\nnew Blob([]);\n" + ABSENT,
    "guard_that_throws": HEAD + FILE + "if (!FILE) throw new TypeError('no file');\n" + ABSENT,
    "exported_function_without_a_name": MODULE + FILE + "export default function () { deploy(); }\n" + ABSENT,
    "exported_arrow_without_a_name": MODULE + FILE + "export default () => deploy();\n" + ABSENT,
    "exported_class": MODULE + FILE + "export class Site { go = () => { deploy(); } }\n" + ABSENT,
    "other_test_lists_the_folder": HEAD + FILE + "test('lists', () => { execSync('ls dist'); execSync('ls', { cwd: 'dist' }); execa('cat', ['dist/app.js']); });\n" + ABSENT,
    "other_test_starts_the_made_file": HEAD + FILE + "test('starts', () => { execSync('node dist/cli.js --version'); });\n" + ABSENT,
    "other_test_checks_the_types": HEAD + FILE + "test('types', () => { execSync('tsc --noEmit'); });\n" + ABSENT,
    "other_test_checks_a_setting": HEAD + FILE + "test('lints', () => { execSync('eslint vite.config.js'); });\n" + ABSENT,
    **{
        f"other_test_reads_by_command_{number}": HEAD + FILE + f"test('reads', () => {{ execSync('{command}'); }});\n" + ABSENT
        for number, command in enumerate(READS)
    },
    "class_with_a_method": HEAD + FILE + "const Site = class { static go = () => { deploy(); }; out = deploy(); stop() { deploy(); } };\n" + ABSENT,
    "parameter_of_a_default_only": HEAD + READ + PRESENT.replace("()", "(t, pick = (ROLE) => 1)", 1),
    "default_that_is_the_text": HEAD + READ + PRESENT.replace("()", "(t, text = ROLE)", 1),
    "default_of_a_fixture_that_is_the_text": HEAD + READ + PRESENT.replace("()", "({ text = ROLE })", 1),
    "fixture_named_by_the_constant": HEAD + FILE + READ + PRESENT.replace("()", "({ [ROLE]: text })", 1),
    "text_of_the_file": HEAD + READ + PRESENT,
    "text_of_the_file_beside_a_fixture": HEAD + READ + PRESENT.replace("()", "({ page })", 1),
}


def test_the_type_of_the_text_is_no_parameter_of_that_name(target):
    tests = {f"tests/typed.test.{suffix}": HEAD + READ + PRESENT.replace("()", "(text: typeof ROLE)", 1) for suffix in ("ts", "tsx")}
    assert [path for path, _line in text_presence_in(target, tests, HELD)] == sorted(tests)


@pytest.mark.parametrize("suffix", ["js", "ts", "tsx"])
def test_work_before_a_test_and_its_own_parameters_leave_it_clean(target, suffix):
    tests = {f"tests/{name}.test.{suffix}": text for name, text in {**RUNS_FIRST, **OWN_PARAMETER, **ONLY_NAMED}.items()}
    assert [path for path, _line in text_presence_in(target, tests, HELD)] == sorted(f"tests/{name}.test.{suffix}" for name in ONLY_NAMED)
