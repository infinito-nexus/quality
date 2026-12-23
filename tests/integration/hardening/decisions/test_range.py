import os

import pytest

from tests.integration.hardening.decisions.support import places
from tests.integration.support import (
    SECRET,
    SECRET_ENV_LINE,
    edit_yaml,
    path_with,
    report,
    rule_for,
    rules_copy,
)
from tests.unit.stubs import install_stub

F401 = rule_for("F401")
SECRET_RULE = "security.secret"
BINARY_RULE = "security.binary-code"
RAW = "ux.raw-value"
CLONES = "clean.clones"
BINARY = b"\x7fELF\x00\x01\x02\x03" * 64
OLD_RULE = "a {\n  color: #abc;\n}\n"
NEW_RULE = "b {\n  color: #def;\n}\n"
PADDING = "".join(f".name-{number} {{\n  display: none;\n}}\n" for number in range(8))
COPIED = (
    "export function collected(items, limit) {\n"
    "  const found = [];\n"
    "  for (const item of items) {\n"
    "    if (item.size > limit && item.name.length > 3) {\n"
    "      found.push({ name: item.name, size: item.size * 2 });\n"
    "    }\n"
    "  }\n"
    "  return found.filter((entry) => entry.size !== limit).map((entry) => entry.name);\n"
    "}\n"
)


def committed(target) -> list:
    """
    Args:
        target: Repository on a branch off main.

    Returns:
        Rule, path and commit of each finding against main, in report order.
    """
    document = report(target.check("--base", "main", "--json"))
    return [(item["rule"], item["path"], item["commit"]) for item in document["findings"]]


def test_a_file_put_back_as_the_base_holds_it_is_not_new(target):
    target.write("legacy.env", SECRET_ENV_LINE)
    target.start_feature("base")
    target.git("rm", "-q", "legacy.env")
    target.write("a.py", "x = 1\n")
    target.commit()
    target.write("legacy.env", SECRET_ENV_LINE)
    target.commit()
    assert committed(target) == []


def test_a_secret_added_twice_counts_once_with_its_first_commit(target):
    target.write("a.py", "x = 1\n")
    target.start_feature("base")
    target.write("new.env", SECRET_ENV_LINE)
    first = target.commit()
    target.git("rm", "-q", "new.env")
    target.commit()
    target.write("new.env", SECRET_ENV_LINE)
    target.commit()
    assert committed(target) == [(SECRET_RULE, "new.env", first)]


def test_a_secret_hides_no_other_finding_of_its_line(target):
    target.write("a.py", "x = 1\n")
    target.start_feature("base")
    target.write("a.py", f'import os; TOKEN = "{SECRET}"\n')
    added = target.commit()
    found = committed(target)
    assert (F401, "a.py", None) in found
    assert [item for item in found if item[0] == SECRET_RULE] == [(SECRET_RULE, "a.py", added)]


def test_a_version_older_than_the_base_a_merge_keeps_is_reported_beside_the_secrets_of_the_range(target):
    target.write("old.env", SECRET_ENV_LINE)
    target.commit()
    target.git("checkout", "-q", "-b", "side")
    target.write("old.env", f"{SECRET_ENV_LINE}OTHER=1\n")
    edited = target.commit()
    target.git("checkout", "-q", "-b", "feature", "main")
    target.write("new.env", SECRET_ENV_LINE)
    added = target.commit()
    target.git("checkout", "-q", "main")
    target.write("old.env", "OTHER=1\n")
    target.commit()
    target.git("checkout", "-q", "feature")
    target.git("merge", "-q", "--no-edit", "-s", "ours", "main", "side")
    assert sorted(committed(target), key=str) == sorted(
        [(SECRET_RULE, "new.env", added), (SECRET_RULE, "old.env", None), (SECRET_RULE, "old.env", edited)], key=str
    )


def test_what_only_a_commit_of_the_range_held_unread_is_named_when_the_history_is_scanned(target):
    target.write("a.py", "x = 1\n")
    target.start_feature("base")
    for name in ("gone.py", "gone.dat"):
        (target.path / name).write_bytes(BINARY)
    (target.path / "gone").mkdir()
    target.git("update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},gone")
    added = target.commit()
    target.git("rm", "-q", "-r", "--cached", "gone", "gone.py", "gone.dat")
    for name in ("gone.py", "gone.dat"):
        (target.path / name).unlink()
    (target.path / "gone").rmdir()
    target.commit()
    document = report(target.check("--base", "main", "--json"))
    assert [(item["rule"], item["path"], item["commit"]) for item in document["findings"]] == [(BINARY_RULE, "gone.py", added)]
    assert document["unchecked"] == ["gone", "gone.dat", "gone.py"]
    assert report(target.check("--base", "main", "--json", "--rule", F401))["unchecked"] == []


def test_a_scanner_failing_on_a_commit_of_the_range_stops_the_check(target, tmp_path):
    target.write("a.py", "x = 1\n")
    target.start_feature("base")
    target.write("new.env", SECRET_ENV_LINE)
    target.commit()
    target.git("rm", "-q", "new.env")
    target.commit()
    shims = tmp_path / "shims"
    install_stub(shims, "gitleaks", "shell/tool.sh", {"exit": 2})
    result = target.check("--base", "main", "--rule", SECRET_RULE, path_value=path_with(shims))
    assert result.returncode == 2
    assert "gitleaks" in result.stderr


@pytest.mark.parametrize("budget", [None, 1], ids=["one command line", "one command line per file"])
def test_a_finding_counts_on_the_lines_the_change_adds(target, mode, tmp_path, budget):
    rules = rules_copy(tmp_path / "rules")
    if budget is not None:
        edit_yaml(rules / "limits.yml", lambda document: document.update(argv_max_bytes=budget))
    for name in ("edited", "before", "moved"):
        target.write(f"{name}.css", OLD_RULE + PADDING)
    target.start_feature(mode)
    target.write("edited.css", OLD_RULE + PADDING + NEW_RULE)
    target.write("added.css", NEW_RULE)
    os.rename(target.path / "moved.css", target.path / "same.css")
    (target.path / "before.css").unlink()
    target.write("after.css", OLD_RULE + PADDING + NEW_RULE)
    target.advance(mode)
    result = target.judge(mode, "--json", "--rules", str(rules), "--rule", RAW)
    last = len((OLD_RULE + PADDING).splitlines()) + 2
    assert places(report(result), RAW) == [("added.css", 2), ("after.css", last), ("edited.css", last)]


def test_a_copy_added_to_a_waived_file_is_reported_at_its_other_half(target, tmp_path):
    target.write("known.js", COPIED)
    target.write("plain.js", "export const one = 1;\n")
    target.write(".qualityignore.yml", f"- rule: {CLONES}\n  paths: [plain.js]\n  reason: fixture\n")
    target.start_feature("base")
    target.write("plain.js", f"export const one = 1;\n{COPIED}")
    target.write("known.js", f"{COPIED}export const two = 2;\n")
    target.advance("base")
    rules = rules_copy(tmp_path / "rules", True)
    result = target.judge("base", "--json", "--rules", str(rules), "--rule", CLONES)
    assert places(report(result), CLONES) == [("known.js", 1)]
