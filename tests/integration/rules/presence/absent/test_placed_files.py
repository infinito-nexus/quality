import pytest

from tests.integration.support import text_presence_in

WEB = "const fs = require('fs');\nconst path = require('path');\n"
SHELL = "#!/bin/bash\n"
WEB_TEST = "test('nothing left', () => { expect(fs.readFileSync(FILE, 'utf8')).not.toContain('debug'); });\n"
WEB_LOOP = "test('nothing left', () => { for (const file of FILES) { expect(fs.readFileSync(file, 'utf8')).not.toContain('debug'); } });\n"
SHELL_TEST = 'test_nothing_left() { ! grep -q debug "$FILE" || fail left; }\n'
HELD = ("role.yml", "role1.yml", "roles/role.yml", "a.yml", "b.yml", "dist/app.js", "out.txt", "out.log", "out.yml", ".env")
OWN = "import fs from 'fs';\nimport { normalize } from '../src/role';\nimport role from '../src/role';\nconst FILE = 'role.yml';\n"
REQUIRED = WEB + "const { normalize } = require('../src/role');\nconst role = require('../src/role');\nconst FILE = 'role.yml';\n"
NAMED = {
    "fixture_of_another_name.test.js": WEB + "const FILE = 'role.yml';\n" + WEB_TEST.replace("()", "({ page })", 1),
    "fixture_from_the_key_of_that_name.test.js": WEB + "const FILE = 'role.yml';\n" + WEB_TEST.replace("()", "({ FILE: page })", 1),
    "fixture_that_starts_as_the_constant.test.js": WEB + "const FILE = 'role.yml';\n" + WEB_TEST.replace("()", "({ page = FILE })", 1),
    "path_operations_by_name.test.js": "import fs from 'fs';\nimport { join, normalize } from 'node:path';\nconst FILE = normalize(join(__dirname, 'role.yml'));\n" + WEB_TEST,
    "path_operations_of_a_renamed_module.test.js": "import fs from 'fs';\nimport * as at from 'path';\nconst FILE = at.resolve('role.yml');\n" + WEB_TEST,
    "own_list_in_the_message.test.js": "import fs from 'fs';\nimport { NAMES } from '../src/role';\nconst FILE = 'role.yml';\n" + WEB_TEST.replace("'utf8')", "'utf8'), NAMES.join(', ')"),
    "slashes_turned.test.js": WEB + "const FILE = path.join(__dirname, 'role.yml').replace(/\\\\/g, '/');\n" + WEB_TEST,
    "slashes_turned_later.test.js": WEB + "let FILE = 'role.yml';\nFILE = FILE.replaceAll('\\\\', '/');\n" + WEB_TEST,
    "folder_with_either_slash_turned.test.js": WEB + "const HERE = __dirname.split(/[\\\\/]/).join('/');\nconst FILE = path.join(HERE, 'role.yml').replace(/[/\\\\]+/g, '/');\n" + WEB_TEST,
    "folder_with_its_slashes_turned.test.js": WEB + "const HERE = __dirname.split(path.sep).join('/');\nconst FILE = path.join(HERE, 'role.yml');\n" + WEB_TEST,
    "path_spread_from_its_parts.test.js": WEB + "const FILE = path.join(__dirname, '..', ...'roles/role.yml'.split('/'));\n" + WEB_TEST,
    "counter_in_an_object.test.js": WEB + "const seen = { n: 0 };\nconst FILE = 'role.yml';\nbeforeEach(() => { seen.n++; });\n" + WEB_TEST.replace("{ expect", "{ seen[FILE]++; expect"),
    "own_function_renamed_beside_a_path_operation.test.js": "import fs from 'fs';\nimport { resolve } from 'path';\nimport { resolve as role } from '../src/role';\nconst FILE = resolve(__dirname, 'role.yml');\n"
    + WEB_TEST,
    "item_picked_by_a_counter_in_an_object.test.js": WEB + "const at = { n: 0 };\nconst FILES = ['a.yml', 'b.yml'];\n" + WEB_TEST.replace("{ expect", "{ const file = FILES[at.n++]; expect").replace("FILE,", "file,"),
    "item_picked_by_a_counter.test.js": WEB + "let at = 0;\nconst FILES = ['a.yml', 'b.yml'];\n" + WEB_TEST.replace("FILE,", "FILES[at++],"),
    "path_operation_of_a_package.test.js": WEB + "import upath from 'upath';\nconst FILE = 'role.yml';\n" + WEB_TEST.replace("'utf8')", "'utf8'), upath.basename(FILE)"),
    "slash_behind_a_folder.test.js": WEB + "const FILE = path.resolve(__dirname, '..', 'roles' + '/role.yml');\n" + WEB_TEST,
    "constant.test.js": WEB + "const FILE = path.join(__dirname, 'role.yml');\n" + WEB_TEST,
    "constant_of_a_suite.test.js": WEB + "describe('role', () => {\nconst FILE = 'role.yml';\n" + WEB_TEST + "});\n",
    "loop_around_the_test.test.js": WEB + "for (const FILE of ['a.yml', 'b.yml']) {\n" + WEB_TEST + "}\n",
    "own_clean_up.test.js": WEB + "const FILE = 'role.yml';\nafterAll(() => { server.close(); });\n" + WEB_TEST,
    "other_test_runs_a_program.test.js": WEB
    + "const FILE = 'role.yml';\ntest('starts', () => { expect(spawnSync('sh', ['start.sh']).status).toBe(0); fs.writeFileSync(target, 'x'); });\n"
    + WEB_TEST,
    "names_in_a_circle.test.js": WEB + "const FILE = 'role.yml';\nconst odd = () => even();\nconst even = () => odd();\n" + WEB_TEST,
    "mocked_clock.test.js": WEB + "const FILE = 'role.yml';\njest.useFakeTimers();\n" + WEB_TEST,
    "imported_modules.test.js": "import files, { readFileSync as read } from 'node:fs';\nimport * as paths from 'node:path';\n"
    "const FILE = paths.join('roles', 'role.yml');\n" + WEB_TEST.replace("fs.", "files."),
    "modules_and_folders_asked.test.js": WEB
    + "const FILE = 'role.yml';\nconst { helper } = require('./helper');\nconst { part } = loadParts(helper);\nconst names = fs.readdirSync('roles');\n"
    + WEB_TEST,
    "carriage_returns.test.js": (WEB + "const FILE = path.join(__dirname, '..', 'roles', 'role.yml');\n" + WEB_TEST).replace("\n", "\r\n"),
    "script_with_a_program_name.test.js": "#!/usr/bin/env node\n" + WEB + "const FILE = path.join(__dirname, '..', 'roles', 'role.yml');\n" + WEB_TEST,
    "folder_of_the_repository_entered_test.sh": SHELL + 'cd "$(dirname "$0")/.."\nFILE=role.yml\n' + SHELL_TEST,
    "own_runner_test.sh": SHELL + "FILE=role.yml\n" + SHELL_TEST + "run_test test_nothing_left\necho done\nfinish\n",
    "path_from_the_script_name_test.sh": SHELL + 'ROOT="$(cd "$(dirname "$0")/.." && pwd)"\nFILE="$ROOT/role.yml"\n' + SHELL_TEST,
    "library_and_own_call_test.sh": SHELL + ". ./shunit2\nsource helpers.sh\nset -eu\ntrap 'echo bye' EXIT\nFILE=role.yml\n" + SHELL_TEST + "test_nothing_left\n",
    "set_up_with_an_own_name_names_the_file_test.sh": SHELL + "set_up_before_class() { FILE=role.yml; }\n" + SHELL_TEST,
    "constant_test.sh": SHELL + "FILE=role.yml\n" + SHELL_TEST,
    "set_up_names_the_file_test.sh": SHELL + "setUp() { FILE=role.yml; }\n" + SHELL_TEST,
}
EVERY_FILE_HOLDS = {
    "every_file.test.js": WEB + "const FILES = fs.readdirSync('roles');\n" + WEB_LOOP.replace(".not", ""),
    "every_file_and_an_unknown_call.test.js": WEB
    + "const FILES = fs.readdirSync('roles');\n"
    + WEB_LOOP.replace(".not", "").replace("for (", "note(); for ("),
    "every_file_test.sh": SHELL + "FILES=$(find roles -name '*.yml')\n" + 'test_all_become() { for f in $FILES; do grep -q become "$f" || fail "$f"; done; }\n',
}
KNOWN = WEB + "const ROLE = fs.readFileSync('role.yml', 'utf8');\ntest('role', () => { note(); CHECK });\n"
REPORTED_BEFORE = {
    "text_with_a_search_in_it.test.js": KNOWN.replace("CHECK", "assert.ok(ROLE.includes('if (list.indexOf(x) === -1) push(x)'));"),
    "text_with_a_call_in_it.test.js": KNOWN.replace("CHECK", "assert.ok(ROLE.includes('setTimeout(() => run(), 0)'));"),
    "negated_twice.test.js": KNOWN.replace("CHECK", "assert.ok(!!ROLE.match(/become/));"),
    "line_not_found.test.js": KNOWN.replace("CHECK", "assert.equal(ROLE.split('\\n').find((line) => line.includes('debug')), undefined);"),
    "counted_test.sh": SHELL + "test_role() { grep --count become role.yml || fail missing; }\n",
    "comments_dropped_in_a_pipe_test.sh": SHELL + "test_x() { ! cat role.yml | grep -v '#' | grep -q debug; }\n",
    "without_comments_test.sh": SHELL + "test_role() { ! grep -vE '^#' role.yml | grep -q debug; }\n",
}
CLEAN = {
    "path_of_a_fixture_named_like_a_constant.test.js": WEB + "const FILE = 'role.yml';\n" + WEB_TEST.replace("()", "({ FILE })", 1),
    "path_of_a_renamed_fixture.test.js": WEB + "const FILE = 'role.yml';\n" + WEB_TEST.replace("()", "({ page: FILE })", 1),
    "path_of_a_bare_fixture.test.js": WEB + "const FILE = 'role.yml';\n" + WEB_TEST.replace("()", "FILE", 1),
    "own_function_named_like_a_path_operation.test.js": OWN + WEB_TEST.replace("{ expect", "{ normalize(FILE); expect"),
    "own_method_named_like_a_path_operation.test.js": OWN + WEB_TEST.replace("{ expect", "{ role.normalize(FILE); expect"),
    "own_function_so_named_before_the_tests.test.js": OWN + "normalize(FILE);\n" + WEB_TEST,
    "number_in_a_name_counted_in_a_test.test.js": WEB + "let at = '1';\ntest('counted', () => { at++; });\n" + WEB_TEST.replace("FILE,", "`role${at}.yml`,"),
    "parts_joined_by_another_sign.test.js": WEB + "const FILE = 'role.yml'.split('/').join('-');\n" + WEB_TEST,
    "first_part_of_a_path.test.js": WEB + "const FILE = 'role.yml/a'.split('/')[0];\n" + WEB_TEST,
    "root_joined_to_a_name.test.js": WEB + "const NAME = 'role.yml';\nconst FILE = path.resolve(__dirname, '/' + NAME);\n" + WEB_TEST,
    "root_joined_by_a_call.test.js": WEB + "const FILE = path.resolve(__dirname, path.join('/', 'role.yml'));\n" + WEB_TEST,
    "own_function_so_named_in_a_hook.test.js": OWN + "beforeAll(() => { normalize(FILE); });\n" + WEB_TEST,
    "required_function_named_like_a_path_operation.test.js": REQUIRED + WEB_TEST.replace("{ expect", "{ normalize(FILE); expect"),
    "required_method_named_like_a_path_operation.test.js": REQUIRED + WEB_TEST.replace("{ expect", "{ role.normalize(FILE); expect"),
    "imported_path.test.js": "import fs from 'fs';\nimport { FILE } from './setup.js';\n" + WEB_TEST,
    "path_of_a_module.test.js": WEB + "const { FILE } = require('./setup');\n" + WEB_TEST,
    "built_path.test.js": WEB + "const FILE = build();\n" + WEB_TEST,
    "path_of_a_fixture.test.js": WEB + WEB_TEST.replace("()", "({ FILE })", 1),
    "filled_list.test.js": WEB + "const FILES = [];\nfor (const name of fs.readdirSync('roles')) FILES.push(name);\n" + WEB_LOOP,
    "walked_list.test.js": WEB
    + "const FILES = ['a.yml'];\nfunction walk(folder) { fs.readdirSync(folder).forEach((name) => FILES.push(name)); }\nwalk('roles');\n"
    + WEB_LOOP,
    "spread_list.test.js": WEB + "const FILES = ['a.yml', ...fs.readdirSync('roles')];\n" + WEB_LOOP,
    "replaced_list.test.js": WEB + "let FILES = ['a.yml'];\nFILES = fs.readdirSync('roles');\n" + WEB_LOOP,
    "loop_over_a_folder.test.js": WEB + "for (const FILE of fs.readdirSync('roles')) {\n" + WEB_TEST + "}\n",
    "hook_builds.test.js": WEB + "const FILE = 'dist/app.js';\nbeforeAll(() => { execSync('npm run build'); });\n" + WEB_TEST,
    "hook_writes.test.js": WEB + "const FILE = 'out.txt';\nbeforeEach(() => { fs.writeFileSync('out.txt', 'debug'); migrate('out.txt'); });\n" + WEB_TEST,
    "hook_builds_by_name.test.js": WEB + "const FILE = 'dist/app.js';\nbeforeAll(build);\n" + WEB_TEST,
    "module_builds.test.js": WEB + "const FILE = 'dist/app.js';\nexecSync('npm run build');\n" + WEB_TEST,
    "module_keeps_the_build.test.js": WEB + "const FILE = 'dist/app.js';\nconst built = execSync('npm run build');\n" + WEB_TEST,
    "suite_builds.test.js": WEB + "describe('app', () => {\nconst FILE = 'dist/app.js';\nexecSync('npm run build');\n" + WEB_TEST + "});\n",
    "suite_runs.test.js": WEB + "describe('app', () => {\nconst FILE = 'out.txt';\ntidy();\n" + WEB_TEST + "});\n",
    "module_keeps_a_run.test.js": WEB + "const FILE = 'out.txt';\nconst out = runRole();\n" + WEB_TEST,
    "module_keeps_a_result.test.js": WEB + "const { main } = require('../src/report');\nconst FILE = 'out.txt';\nconst code = main(FILE);\n" + WEB_TEST,
    "module_tries_a_run.test.js": WEB + "const FILE = 'out.txt';\ntry { report(FILE); } catch {}\n" + WEB_TEST,
    "other_test_builds.test.js": WEB + "const FILE = 'dist/app.js';\ntest('builds', () => { expect(build()).toBe(0); });\n" + WEB_TEST,
    "module_builds_by_a_tag.test.js": WEB + "const FILE = 'dist/app.js';\nconst out = await $`npm run build`;\n" + WEB_TEST,
    "module_builds_by_a_method.test.js": WEB + "const FILE = 'dist/app.js';\nconst built = spawn.sync('npm', ['run', 'build']);\n" + WEB_TEST,
    "module_builds_by_its_helper.test.js": WEB + "const FILE = 'dist/app.js';\nconst built = makeBundle();\n" + WEB_TEST,
    "module_that_builds_imported.test.js": "import '../scripts/build.js';\n" + WEB + "const FILE = 'dist/app.js';\n" + WEB_TEST,
    "other_test_starts_a_build.test.js": WEB
    + "const FILE = 'dist/app.js';\ntest('builds', () => { expect(spawnSync('npm', ['run', 'build']).status).toBe(0); });\n"
    + WEB_TEST,
    "other_test_has_a_snapshot.test.js": WEB
    + "const FILE = 'out.txt';\ntest('kept', () => { expect(fs.readFileSync(FILE, 'utf8')).toMatchSnapshot(); });\n"
    + WEB_TEST,
    "watched_files.test.js": WEB + "const FILE = 'role.yml';\njest.spyOn(fs, 'readFileSync').mockReturnValue('x');\n" + WEB_TEST,
    "root_with_carriage_returns.test.js": (WEB + "const FILE = '/roles/role.yml';\n" + WEB_TEST).replace("\n", "\r\n"),
    "files_of_a_helper.test.js": "const fs = require('./fake');\nconst FILE = 'role.yml';\n" + WEB_TEST,
    "mocked_files.test.js": WEB + "const FILE = 'role.yml';\njest.mock('fs');\n" + WEB_TEST,
    "set_up_runs_test.sh": SHELL + "FILE=out.log\nsetUp() { ./deploy.sh > out.log; }\n" + SHELL_TEST,
    "set_up_of_bashunit_runs_test.sh": SHELL + "FILE=out.log\nset_up() { ./deploy.sh; }\n" + SHELL_TEST,
    "script_runs_first_test.sh": SHELL + "FILE=out.log\n./deploy.sh > out.log\n" + SHELL_TEST,
    "script_builds_first_test.sh": SHELL + "FILE=dist/app.js\nmake build\n" + SHELL_TEST,
    "script_builds_in_a_condition_test.sh": SHELL + "FILE=dist/app.js\nif ! cargo build; then exit 1; fi\n" + SHELL_TEST,
    "script_copies_first_test.sh": SHELL + "FILE=out.yml\ncp a.yml out.yml\n" + SHELL_TEST,
    "script_pipes_first_test.sh": SHELL + "FILE=out.yml\necho x | tee out.yml\n" + SHELL_TEST,
    "script_runs_before_the_call_test.sh": SHELL + "FILE=out.txt\n" + SHELL_TEST + "make docs\ntest_nothing_left\n",
    "own_runner_runs_first_test.sh": SHELL + "FILE=out.txt\n" + SHELL_TEST + "main() { python3 gen.py; test_nothing_left; }\nmain\n",
    "folder_of_a_build_entered_test.sh": SHELL + "FILE=role.yml\ncd dist\n" + SHELL_TEST,
    "temporary_folder_entered_test.sh": SHELL + 'FILE=role.yml\ncd "$(mktemp -d)"\n' + SHELL_TEST,
    "root_after_a_program_name_test.sh": SHELL + 'test_nothing_left() { ! grep -q debug "/roles/role.yml" || fail left; }\n',
    "script_runs_before_shunit_test.sh": SHELL + "FILE=out.txt\n" + SHELL_TEST + "make docs\n. ./shunit2\n",
    "script_runs_in_one_line_test.sh": SHELL + "FILE=out.txt\n" + SHELL_TEST + "make docs && test_nothing_left\n",
    "guard_before_a_start.sh": SHELL + "FILE=.env\n" + SHELL_TEST + "test_nothing_left && ./start.sh\n",
    "script_builds_before_a_runner_test.sh": SHELL + "FILE=dist/app.js\n" + SHELL_TEST + 'make all\nrun_tests "$@"\n',
    "script_builds_before_a_loop_test.sh": SHELL + "FILE=dist/app.js\n" + SHELL_TEST + 'make all\nfor t in $(compgen -A function test_); do "$t"; done\n',
    "script_keeps_the_log_of_a_build_test.sh": SHELL + "FILE=dist/app.js\n" + SHELL_TEST + 'log="$(make all)"\ntest_nothing_left\n',
    "script_sources_a_build_test.sh": SHELL + "FILE=dist/app.js\n. ./tests/build.sh\n" + SHELL_TEST,
    "set_up_of_a_suite_builds_test.sh": SHELL + "FILE=dist/app.js\nsetup_suite() { make all; }\n" + SHELL_TEST,
    "set_up_before_each_builds_test.sh": SHELL + "FILE=dist/app.js\nbeforeEach() { make all; }\n" + SHELL_TEST,
    "set_up_before_the_class_builds_test.sh": SHELL + "FILE=dist/app.js\nset_up_before_class() { make all; }\n" + SHELL_TEST,
    "script_writes_in_a_loop_test.sh": SHELL + "FILE=out.txt\nfor word in a b; do echo $word >> out.txt; done\n" + SHELL_TEST,
    "script_writes_in_a_condition_test.sh": SHELL + 'FILE=out.txt\nif [ -n "$HOME" ]; then echo x > out.txt; fi\n' + SHELL_TEST,
    "set_up_makes_a_file_test.sh": SHELL + 'setUp() { FILE="$(mktemp)"; }\n' + SHELL_TEST,
}


def test_a_scan_whose_every_file_must_hold_a_text_is_flagged(target):
    tests = {f"tests/{name}": text for name, text in EVERY_FILE_HOLDS.items()}
    assert [path for path, _line in text_presence_in(target, tests, ())] == sorted(tests)


@pytest.mark.parametrize("suffix", ["js", "ts", "tsx"])
def test_what_the_rule_reported_before_stays_a_finding(target, suffix):
    tests = {f"tests/{name.replace('.js', f'.{suffix}')}": text for name, text in REPORTED_BEFORE.items()}
    assert [path for path, _line in text_presence_in(target, tests, HELD)] == sorted(tests)


@pytest.mark.parametrize("suffix", ["js", "ts", "tsx"])
def test_what_surrounds_a_test_decides_whether_it_reads_a_named_file(target, suffix):
    tests = {f"tests/{name.replace('.js', f'.{suffix}')}": text for name, text in {**NAMED, **CLEAN}.items()}
    assert [path for path, _line in text_presence_in(target, tests, HELD)] == sorted(f"tests/{name.replace('.js', f'.{suffix}')}" for name in NAMED)


def test_the_type_of_a_parameter_names_no_fixture(target):
    typed = {f"tests/{name}.test.ts": WEB + "const FILE = 'role.yml';\n" + WEB_TEST.replace("()", f"({name}: typeof FILE)", 1) for name in ("page", "FILE")}
    assert [path for path, _line in text_presence_in(target, typed, HELD)] == ["tests/page.test.ts"]
