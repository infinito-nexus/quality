import pytest

from tests.integration.hard.support import SECRET_LINE
from tests.integration.support import Target, edit_yaml, report, rules_copy

COMMENT = "clean.comment"
PARSE_GAP = "coding.parse-incomplete"
READ_LIMIT = 4096
BROKEN = "export function run( {\n  debugger;\n}\n"
WIDE = "def wide(a, b, c, d, e, f):\n    return a\n"
LETTERS = "abcdefg"


def told(item: dict) -> str:
    """
    Args:
        item: One finding of the JSON report.

    Returns:
        What the text report says about it.
    """
    place = item["path"] if item["line"] is None else f"{item['path']}:{item['line']}"
    extras = [f" ({key} {item[key]})" for key in ("value", "commit", "lens") if item[key] is not None]
    return f"{place}: {item['rule']} [{item['severity']}] {item['summary']}{''.join(extras)}"


def lines_with(text: str, prefix: str) -> list:
    return [line for line in text.splitlines() if line.startswith(prefix)]


def test_text_and_json_name_the_same_findings_by_path_line_and_rule(target):
    target.write("seed.py", "x = 1\n")
    target.start_feature("base")
    target.write("lib/a.py", "eval('1')  # why\n\n\n" + WIDE)
    target.write("lib/b.py", "import os\n")
    target.write("note.py", SECRET_LINE)
    secret = target.commit()
    target.write("note.py", "x = 1\n")
    target.commit()
    document = report(target.judge("base", "--json"))
    text = target.judge("base")
    findings = document["findings"]
    assert [(item["path"], item["line"], item["rule"]) for item in findings] == [
        ("lib/a.py", None, "coding.implicit-namespace"),
        ("lib/a.py", 1, COMMENT),
        ("lib/a.py", 1, "security.eval-exec"),
        ("lib/a.py", 4, "clean.parameters"),
        ("lib/b.py", None, "coding.implicit-namespace"),
        ("lib/b.py", 1, "coding.unused-import"),
        ("note.py", 1, "security.secret"),
    ]
    assert [item["value"] for item in findings if item["rule"] == "clean.parameters"] == [6]
    assert [item["commit"] for item in findings if item["rule"] == "security.secret"] == [secret]
    lines = text.stdout.splitlines()
    assert lines[: len(findings)] == [told(item) for item in findings]
    assert lines[-1] == f"quality: {len(findings)} finding(s)"
    assert text.returncode == 1


def small_reads(directory) -> str:
    rules = rules_copy(directory)
    edit_yaml(rules / "limits.yml", lambda document: document.update(blob_max_bytes=READ_LIMIT))
    return str(rules)


def test_a_change_names_its_own_unread_files_and_a_full_scan_all_of_them(target, tmp_path, mode):
    rules = small_reads(tmp_path / "rules")
    big = "x" * (READ_LIMIT + 1)
    target.write("old.dat", big)
    target.start_feature(mode)
    fresh = [f"{letter}.dat" for letter in LETTERS]
    for name in fresh:
        target.write(name, big)
    target.advance(mode)
    result = target.judge(mode, "--json", "--rules", rules)
    assert report(result)["unchecked"] == fresh
    assert result.returncode == 0
    text = target.judge(mode, "--rules", rules).stdout
    assert [line.split()[1] for line in lines_with(text, "unchecked: ")] == fresh
    assert report(target.check("--all", "--json", "--rules", rules))["unchecked"] == [*fresh, "old.dat"]


def broken_scripts(target: Target) -> list:
    names = [f"{letter}.js" for letter in LETTERS]
    for name in names:
        target.write(name, BROKEN)
    target.write("sound.js", "export const a = 1;\n// why\n")
    target.commit()
    return names


def test_a_full_scan_tells_each_file_read_in_part_once(target, tmp_path):
    names = broken_scripts(target)
    told_once = [f"parse incomplete: {name}" for name in names]
    assert lines_with(target.check("--all").stdout, "parse incomplete: ") == told_once
    rules = rules_copy(tmp_path / "rules")
    edit_yaml(rules / "coding.yml", lambda entries: next(entry for entry in entries if entry["id"] == PARSE_GAP).update(file_level=True))
    document = report(target.check("--all", "--json", "--rules", str(rules)))
    assert [note for note in document["notes"] if note.startswith("parse incomplete: ")] == told_once
    assert document["parse_incomplete"] == names
    assert {item["path"] for item in document["findings"]} == {"sound.js"}
    assert lines_with(target.check("--all", "--rules", str(rules)).stdout, "parse incomplete: ") == told_once


@pytest.mark.parametrize(("source", "code"), [("x = 1\n", 2), ("import os\n", 1)], ids=["clean", "a finding"])
def test_a_full_scan_never_calls_itself_clean_while_a_rule_waits_for_its_tool(target, tmp_path, source, code):
    rules = rules_copy(tmp_path / "rules")
    edit_yaml(rules / "clean.yml", lambda entries: next(entry for entry in entries if entry["id"] == COMMENT).update(pending=True, tier="fast"))
    target.write("a.py", source)
    target.commit()
    result = target.check("--all", "--json", "--rules", str(rules))
    assert (result.returncode, report(result)["incomplete"]) == (code, [COMMENT])
    text = target.check("--all", "--rules", str(rules))
    assert text.returncode == code
    assert [COMMENT in line for line in lines_with(text.stdout, "incomplete: ")] == [True]
