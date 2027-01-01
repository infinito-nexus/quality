import pytest

from tests.integration.support import report

LEVELS = 3_000
LIST = "or.sh"
LIST_LEVELS = 1_000
TEST = "const text = require('fs').readFileSync('role.yml', 'utf8');\ntest('kept', () => { assert(%s!text.includes('debug')%s); });\n"
RULE = "coding.parse-incomplete"
REASON = "unchecked: {}: the code nests more than {} levels deep, which no structural rule reads"
FORMS = {
    "sum.py": lambda count: "A = 1" + " + 1" * count + "\n",
    "list.py": lambda count: "A = " + "[" * count + "]" * count + "\n",
    "call.js": lambda count: "export const a = b" + ".c()" * count + ";\n",
    LIST: lambda count: "#!/usr/bin/env bash\nset -euo pipefail\n" + " || ".join(["false"] * count) + "\n",
    "list.json": lambda count: "[" * count + "]" * count + "\n",
    "list.yaml": lambda count: "a: " + "[" * count + "]" * count + "\n",
}


def deepest(path: str) -> int:
    return LIST_LEVELS if path == LIST else LEVELS


@pytest.mark.parametrize("path", FORMS)
def test_file_nested_deeper_than_the_limit_is_named_and_read_by_no_structural_rule(target, path: str):
    target.write(path, FORMS[path](deepest(path)))
    target.write("other.py", "def added(items=[]):\n    return items\n")
    target.git("add", "-A")
    document = report(target.check("--staged", "--json"))
    assert [item["path"] for item in document["findings"] if item["rule"] == RULE] == [path]
    assert path in document["parse_incomplete"]
    assert REASON.format(path, deepest(path)) in document["notes"]
    assert "clean.default-value" in {item["rule"] for item in document["findings"] if item["path"] == "other.py"}


@pytest.mark.parametrize("path", FORMS)
def test_file_nested_less_deep_is_read_as_before(target, path: str):
    target.write(path, FORMS[path](deepest(path) // 4))
    target.git("add", "-A")
    document = report(target.check("--staged", "--json"))
    assert RULE not in {item["rule"] for item in document["findings"]}
    assert document["parse_incomplete"] == []


def test_a_check_two_thousand_brackets_deep_is_still_judged(target):
    target.write("role.yml", "a: 1\n")
    target.write("tests/kept.test.js", TEST % ("(" * 2_000, ")" * 2_000))
    target.git("add", "-A")
    document = report(target.check("--staged", "--json"))
    assert ("test.text-presence", "tests/kept.test.js") in {(item["rule"], item["path"]) for item in document["findings"]}
    assert document["parse_incomplete"] == []


def test_waiver_with_a_reason_accepts_a_file_nested_too_deep(target):
    target.write("list.py", FORMS["list.py"](LEVELS))
    target.write(".qualityignore.yml", f"- rule: {RULE}\n  paths: [list.py]\n  reason: generated table\n")
    target.git("add", "-A")
    assert RULE not in {item["rule"] for item in report(target.check("--staged", "--json"))["findings"]}
