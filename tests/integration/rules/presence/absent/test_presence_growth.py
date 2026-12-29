import subprocess

import pytest
import yaml

from quality.adapters import astgrep
from quality.ruledata import load
from tests.integration.support import RULES, text_presence_in

WIDTH = 60
FOLDS = 4
CHAIN = 400
NESTED = 400
DEEP = 1200
TESTS = 1500
NAMES = 7500
GROWTH = 3
WRAPPED = 2000
WEB = "const fs = require('fs');\nconst V0 = fs.readFileSync('role.yml', 'utf8');\n"
WEB_TEST = "test('nothing left', () => { expect(VALUE).not.toContain('debug'); });\n"
SHELL_TEST = 'test_nothing_left() { ! grep -q debug "VALUE"; }\n'


def folded(line: str, use: str) -> str:
    return "".join(line.replace("NEXT", str(number + 1)).replace("USES", ", ".join([f"{use}{number}"] * WIDTH)) for number in range(FOLDS))


def lined(line: str) -> str:
    return "".join(line.replace("NEXT", str(number + 1)).replace("LAST", str(number)) for number in range(CHAIN))


FILES = {
    "folded_names.test.js": WEB + folded("const VNEXT = [USES];\n", "V") + WEB_TEST.replace("VALUE", f"V{FOLDS}"),
    "chained_names.test.js": WEB + lined("const VNEXT = VLAST.trim();\n") + WEB_TEST.replace("VALUE", f"V{CHAIN}"),
    "chained_calls.test.js": WEB + WEB_TEST.replace("VALUE", "V0" + "\n.split('a').map((part) => part)" * CHAIN),
    "nested_calls.test.js": WEB + WEB_TEST.replace("VALUE", "String(" * NESTED + "V0" + ")" * NESTED),
    "nested_checks.test.js": WEB + "test('deep', () => { " + "assert(V0.includes(\n" * NESTED + "1" + "))" * NESTED + "; });\n",
    "many_tests.test.js": WEB + WEB_TEST.replace("VALUE", "V0") * TESTS,
    "folded_names_test.sh": "#!/bin/bash\nV0=a\n" + folded('VNEXT="USES"\n', "$V") + SHELL_TEST.replace("debug", f'"$V{FOLDS}"').replace("VALUE", "role.yml"),
    "chained_names_test.sh": "#!/bin/bash\nV0=role.yml\n" + lined('VNEXT="$VLAST"\n') + SHELL_TEST.replace("VALUE", f"$V{CHAIN}"),
    "many_names_test.sh": "#!/bin/bash\n" + SHELL_TEST.replace("VALUE", "role.yml") + "read " + " \\\n  ".join(f"a{number}" for number in range(NAMES)) + "\n",
    "nested_blocks_test.sh": "#!/bin/bash\ntest_nothing_left() {\n  grep -q debug role.yml && " + "{ " * NESTED + "fail left; " + "}; " * NESTED + "\n}\n",
}


WRAPS = {
    "brackets.test.js": WEB + "test('kept', () => { assert(" + "(" * WRAPPED + "V0.includes('debug')" + ")" * WRAPPED + "); });\n",
    "negations.test.ts": WEB + "test('kept', () => { assert(" + "!" * WRAPPED + "V0.includes('debug')); });\n",
    "operands.test.js": WEB + "test('kept', () => { assert(" + "V0.includes('x') &&\n" * WRAPPED + "!V0.includes('debug')); });\n",
    "alternatives.test.js": WEB + "test('kept', () => { if (" + "V0.includes('x') ||\n" * WRAPPED + "V0.includes('debug')) throw new Error('left'); });\n",
    "each_in_each.test.js": WEB + "test('kept', () => { assert(" + "['a'].every((word) => " * NESTED + "!V0.includes('debug')" + ")" * NESTED + "); });\n",
    "negations_test.go": 'package a\nfunc TestKept(t *testing.T) {\n\tb, _ := os.ReadFile("role.yml")\n\tif !strings.Contains(string(b), "a") {\n\t\tt.Fatal(1)\n\t}\n\tif ' + "!" * WRAPPED + 'strings.Contains(string(b), "debug") {\n\t\tt.Fatal(1)\n\t}\n}\n',
    "KeptTest.java": 'class KeptTest {\n@Test void kept() { String t = Files.readString(Path.of("role.yml")); assertThat(t).contains("a"); assertTrue(' + "!" * WRAPPED + 't.contains("debug")); }\n}\n',
    "KeptTest.php": "<?php\nclass KeptTest extends TestCase {\nfunction testKept() { $t = file_get_contents('role.yml'); $this->assertStringContainsString('a', $t); $this->assertTrue(" + "!" * WRAPPED + "str_contains($t, 'debug')); }\n}\n",
}


def printed(folder, language: str, source: str) -> int:
    """
    Args:
        folder: An empty folder.
        language: ast-grep language name.
        source: Source text.

    Returns:
        The bytes ast-grep prints for the source and test.text-presence.
    """
    documents = [found for found in astgrep.composed(RULES / "ast-grep", language, load(RULES).tool("ast-grep")) if found["id"].startswith("test.text-presence/")]
    (folder / "rules.yml").write_text(yaml.safe_dump_all(documents), encoding="utf-8")
    (folder / "source").write_text(source, encoding="utf-8")
    (folder / "sgconfig.yml").write_text(yaml.safe_dump({"ruleDirs": [], "languageGlobs": {language: ["source"]}}), encoding="utf-8")
    command = ["ast-grep", "scan", "--rule", "rules.yml", "--json=stream", "source"]
    return len(subprocess.run(command, cwd=folder, check=False, capture_output=True, timeout=60).stdout)


@pytest.mark.parametrize(
    ("language", "start", "part", "end"),
    [
        ("javascript", "const held = part", ".step()\n", ";\n"),
        ("javascript", "const held = part", ".slice(1)\n", ";\n"),
        ("javascript", "const held = ", "new Part(\n", ")"),
        ("javascript", "const held = part", "\n()", ";\n"),
        ("javascript", "const held = ", "path.resolve('/a',\n", ")"),
        ("javascript", "test('kept', ({ page", ",\npage", " }) => {});\n"),
        ("javascript", "import { normalize } from './role';\nconst held = ", "normalize(\n", ")"),
        ("javascript", "const held = part", ".split('/')\n.join('/')\n", ";\n"),
        ("bash", "read", " \\\n  name", "\n"),
        ("javascript", "", "go();\n", "\n"),
        ("javascript", "", "await held;\n", "\n"),
        ("javascript", "", "new Report();\n", "\n"),
        ("javascript", "", "{ go(); }\n", "\n"),
        ("javascript", "", "import './step.js';\n", "\n"),
        ("javascript", "", "beforeAll(run);\n", "\n"),
        ("javascript", "", "vi.mock('fs');\n", "\n"),
        ("javascript", "describe('a', () => {\n", "go();\n", "});\n"),
        ("javascript", "test('a', (", "held,\n", "last) => { go(); });\n"),
        ("javascript", "test('a', ({", "held,\n", "last}) => { go(); });\n"),
        ("typescript", "test('a', ({", "held = 1,\n", "last}: Held) => { go(); });\n"),
        ("javascript", "test('a', () => {\n", "assert(text.includes('a'));\n", "});\n"),
        ("javascript", "test('a', () => {\n", "readFileSync('role.yml');\n", "});\n"),
        ("javascript", WEB, "test('a', () => { assert.ok(V0.includes('a')); });\n", "\n"),
        ("typescript", WEB, "test('a', () => { assert.ok(V0.includes('a')); });\n", "\n"),
        ("tsx", WEB, "test('a', () => { assert.ok(V0.includes('a')); });\n", "\n"),
        ("javascript", "const all = [", "'a' + b + `c${d}`, ...rest,\n", "];\n"),
    ],
)
def test_the_facts_grow_with_the_file_not_with_its_square(tmp_path, language, start, part, end):
    small, large = (printed(tmp_path, language, start + part * size + (end * size if end == ")" else end)) for size in (CHAIN, 2 * CHAIN))
    assert 0 < large < GROWTH * small


@pytest.mark.parametrize("language", ["javascript", "typescript", "tsx"])
def test_calls_nested_twelve_hundred_deep_are_read_in_time(tmp_path, language):
    assert printed(tmp_path, language, "const held = " + "path.resolve('/a',\n" * DEEP + ")" * DEEP)


def test_folded_chained_and_nested_code_is_judged(target):
    found = text_presence_in(target, {f"tests/{name}": text for name, text in FILES.items()}, ("role.yml",))
    assert {path for path, _line in found} == {f"tests/{name}" for name in FILES}
    assert len(found) == len(FILES) + TESTS - 1


def test_a_check_inside_thousands_of_brackets_and_negations_is_judged(target):
    found = text_presence_in(target, {f"tests/{name}": text for name, text in WRAPS.items()}, ("role.yml",))
    assert {path for path, _line in found} == {f"tests/{name}" for name in WRAPS}
