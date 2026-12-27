import os
from datetime import datetime, timedelta, timezone

import pytest

from quality.db import tree_digest, write_manifest
from tests.integration.hard.support import BINARY_RULE, SECRET_RULE
from tests.integration.hardening.decisions.support import (
    apply,
    entry,
    judged,
    offline_notes,
    places,
)
from tests.integration.support import (
    SECRET_ENV_LINE,
    Target,
    add_rules,
    branchy,
    edit_yaml,
    findings_of_rule,
    git,
    path_with,
    path_without,
    quality,
    report,
    rule_for,
    rules_copy,
)
from tests.unit.stubs import install_stub

F401 = rule_for("F401")
COMPLEXITY = "clean.complexity"
SIZE_RULE = "security.oversized-code"
FOLDER_RULE = "clean.folder-items"
BODY = "".join(f"value_{index} = {index}\n" for index in range(30))
BOTS = tuple(
    f"not_covered: repo.bots.{name}: "
    for name in ("missing-config", "config-drift", "automerge-gate", "merge-pin", "merge-signature", "workflow-owner")
)
OVER_LIMIT = "import os\n" + BODY
STATIC = "server {\n  listen 80;\n  root /srv;\n}\n"
IGNORE = ".qualityignore.yml"
SCANNING = ".quality/scanning.yml"
DECLARED = "test.declares-inputs"
DEEP_GAP = "security.fixture-gap"
DEEP_RULE = {
    "id": DEEP_GAP,
    "severity": "high",
    "summary": "Fixture gap",
    "tier": "deep",
    "changed_only": True,
    "file_level": True,
    "enforcer": {"python": {"tool": "rg", "pattern": "FIXTUREGAP"}},
}
LATER = {"severity": "low", "summary": "Fixture", "pending": True}
NEEDS_DATABASE = {
    "id": "fixture.known",
    "severity": "low",
    "summary": "Fixture",
    "tier": "deep",
    "enforcer": {"manifest": {"tool": "trivy", "files": ["Cargo.lock"]}},
}
FAST_NEED = "fixture.known-fast"
PENDING = [
    {**LATER, "id": "fixture.soon", "tier": "fast", "enforcer": {"python": {"tool": "soon"}}},
    {**LATER, "id": "fixture.later", "tier": "deep", "enforcer": {"python": {"tool": "later"}}},
]


def small_limit(directory) -> str:
    """
    Args:
        directory: Where the copy of the rule data goes.

    Returns:
        Fast rule data that leaves OVER_LIMIT unread, for --rules.
    """
    rules = rules_copy(directory / "rules")
    edit_yaml(rules / "limits.yml", lambda document: document.update(blob_max_bytes=len(BODY)))
    return str(rules)


def rules_with(directory, added: list) -> str:
    rules = rules_copy(directory / "rules")
    add_rules(rules, added)
    return str(rules)


def database(directory, age: int) -> str:
    """
    Args:
        directory: Where the database goes.
        age: Days since it was made.

    Returns:
        A database that holds nothing and names itself in the notes, for --db.
    """
    root = directory / f"db-{age}"
    root.mkdir()
    write_manifest(root, datetime.now(timezone.utc) - timedelta(days=age), tree_digest(root))
    return str(root)


def merged(target: Target, ours, theirs) -> None:
    """
    Args:
        target: Repository with one commit on main.
        ours: Called with the target, changes main after the split.
        theirs: Called with the target, changes the branch merged into it.
    """
    target.git("checkout", "-q", "-b", "feature")
    theirs(target)
    target.commit()
    target.git("checkout", "-q", "main")
    ours(target)
    target.commit()
    target.git("merge", "-q", "--no-commit", "--no-ff", "feature")


def note_order(document: dict, *starts: str) -> None:
    found = [next((start for start in starts if note.startswith(start)), note) for note in offline_notes(document)]
    assert found == list(starts)


@pytest.mark.parametrize("renamed_by", ["ours", "theirs", "nobody"])
def test_a_merge_blames_nobody_for_what_either_parent_holds(target, renamed_by):
    target.write("a.py", BODY)
    target.commit()

    def change(side: str, text: str):
        def run(repository: Target) -> None:
            repository.write("a.py", text)
            if side == renamed_by:
                repository.git("mv", "a.py", "b.py")

        return run

    merged(target, change("ours", f"import os\n{BODY}"), change("theirs", f"{BODY}import re\n"))
    path = "a.py" if renamed_by == "nobody" else "b.py"
    text = (target.path / path).read_text(encoding="utf-8")
    assert text == f"import os\n{BODY}import re\n"
    target.write(path, text.replace("value_9 = 9\n", "import csv\n"))
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), F401) == [(path, 11)]


def test_a_tool_failing_on_both_parents_is_named_once_and_makes_its_findings_new(target):
    target.write('a"b.py', branchy("branchy", 12))
    target.write("c.py", "import os\n")
    target.commit()
    merged(target, lambda repository: repository.write("d.py", "x = 1\n"), lambda repository: repository.write("e.py", "x = 1\n"))
    target.git("mv", 'a"b.py', "ab.py")
    target.write("c.py", "import os\nx = 1\n")
    target.stage()
    document = report(target.check("--staged", "--json"))
    assert (places(document, COMPLEXITY), places(document, F401)) == ([("ab.py", 1)], [])
    assert len([note for note in document["notes"] if note.startswith("base side failed, so every finding of that tool counts as new: ")]) == 1


def test_a_change_with_hard_findings_only_needs_no_base_side(target):
    document = judged(target, "staged", {'a"b.py': "x = 1\n"}, {'a"b.py': None, "ab.py": "x = 1\n", "k.env": SECRET_ENV_LINE})
    assert [(item["rule"], item["path"]) for item in document["findings"]] == [(SECRET_RULE, "k.env")]
    assert [note for note in document["notes"] if note.startswith("base side failed")] == []


def test_a_change_with_work_tree_findings_only_needs_no_base_side(target, tmp_path):
    apply(target, {"pyproject.toml": "[tool.passledger]\n", 'a"b.py': "x = 1\n"})
    target.commit()
    target.git("mv", 'a"b.py', "ab.py")
    install_stub(tmp_path / "shims", "passledger", "shell/tool.sh", {"stdout": "ab.py: no mirrored test\n", "exit": 1})
    document = report(target.check("--staged", "--json", path_value=path_with(tmp_path / "shims")))
    assert [(item["rule"], item["path"]) for item in document["findings"]] == [(DECLARED, "ab.py")]
    assert [note for note in document["notes"] if note.startswith("base side failed")] == []


def test_an_empty_change_is_not_judged(target):
    apply(target, {"a.py": "import os\n", "x\ny.txt": "a\n"})
    target.commit()
    document = report(target.check("--staged", "--json"))
    assert (document["findings"], offline_notes(document)) == ([], [])


def test_a_finding_of_a_deleted_file_is_not_new_where_its_line_went(target):
    before = {"old.py": f"import os\n{BODY}", "gone.py": "import re\n"}
    after = {"old.py": None, "gone.py": None, "new.py": "x = 1\nimport os\nimport csv\n"}
    assert places(judged(target, "staged", before, after), F401) == [("new.py", 3)]


def test_the_notes_of_a_change_keep_their_order(target, mode, tmp_path):
    rules = rules_with(tmp_path, [NEEDS_DATABASE, *PENDING])
    apply(target, {"seed.py": "x = 1\n", "x\ny.txt": "a\n", 'a"b.py': branchy("branchy", 12), "conf/site.conf": STATIC})
    target.start_feature(mode)
    target.git("mv", 'a"b.py', "ab.py")
    apply(target, {"requirements.txt": "some-lib==1.0\n", "tests/data/site.conf": STATIC, IGNORE: entry(F401, "ab.py")})
    target.advance(mode)
    document = report(target.judge(mode, "--json", "--rules", rules, "--db", database(tmp_path, 0)))
    first = ["not checked: fixture.soon needs soon", "not_covered: fixture.known: runs only with --base or --all"]
    if mode == "base":
        later = [*first[:1], "not checked: fixture.later needs later"]
        first = ["vulnerability database: ", "audit: .qualityignore.yml added", *later]
    note_order(
        document,
        *first,
        "unchecked: x\ny.txt: ",
        "unchecked: requirements.txt:1: ",
        *BOTS,
        "base side failed, so every finding of that tool",
        "test.fixture-copy: tests/data/site.conf:1 copies conf/site.conf",
    )


def test_a_file_a_tool_skips_is_named_before_a_rule_no_tool_checks(target, tmp_path):
    apply(target, {"pyproject.toml": "[tool.passledger]\n", "other.js": "run();\n", IGNORE: entry(DECLARED, "other.js")})
    (target.path / os.fsdecode(b"caf\xe9.js")).write_text("run();\n", encoding="utf-8")
    target.stage()
    rules = str(rules_copy(tmp_path / "rules", True))
    selected = ("--rule", "clean.clones", "--rule", DECLARED)
    result = target.check("--all", "--json", "--rules", rules, *selected, path_value=path_without(tmp_path / "bin", "passledger"))
    note_order(report(result), "unchecked: caf", f"not_covered: {DECLARED}: ")


def test_the_notes_of_a_whole_scan_keep_their_order(target, tmp_path):
    rules = rules_with(tmp_path, [NEEDS_DATABASE, DEEP_RULE, *PENDING])
    apply(
        target,
        {
            SCANNING: "tools:\n  shellcheck: {enabled: false, reason: generated}\n",
            IGNORE: entry("coding.shell-lint", "run.sh"),
            "run.sh": "#!/bin/bash\necho $1\n",
            "requirements.txt": "some-lib==1.0\n",
            "conf/site.conf": STATIC,
            "tests/data/site.conf": STATIC,
            "a.py": "import os\n",
            "gap.py": "FIXTUREGAP = 1\n",
        },
    )
    target.commit()
    target.commit()
    git(tmp_path, "clone", "-q", "--depth", "1", f"file://{target.path}", str(tmp_path / "clone"))
    result = Target(tmp_path / "clone").check("--all", "--json", "--rules", rules, "--db", database(tmp_path, 0))
    document = report(result)
    note_order(
        document,
        "vulnerability database: ",
        "not_covered: tool shellcheck: generated",
        "not checked: fixture.soon needs soon",
        "not checked: fixture.later needs later",
        "parse incomplete: gap.py",
        "unchecked: requirements.txt:1: ",
        "HEAD only: history not scanned",
        *BOTS,
        "test.fixture-copy: tests/data/site.conf:1 copies conf/site.conf",
    )
    assert (result.returncode, places(document, F401)) == (1, [("a.py", 1)])
    assert document["incomplete"] == ["fixture.soon", "fixture.later"]


def test_a_range_names_each_unread_file_waiver_and_finding_once(target, tmp_path):
    waivers = entry(SECRET_RULE, "kept.env") + entry(SECRET_RULE, "gone.env")
    apply(target, {"old.py": OVER_LIMIT, "idle.py": OVER_LIMIT, IGNORE: waivers})
    target.start_feature("base")
    (target.path / "old.py").chmod(0o755)
    passing = {"kept.env": SECRET_ENV_LINE, "gone.env": SECRET_ENV_LINE, "open.env": SECRET_ENV_LINE, "passing.py": OVER_LIMIT, "stays.py": OVER_LIMIT}
    apply(target, passing)
    apply(target, {f"{letter}.txt": BODY + BODY for letter in "dbca"})
    first = target.commit()
    apply(target, {"gone.env": None, "passing.py": None, "soft.py": "import os\n"})
    target.commit()
    document = report(target.check("--base", "main", "--json", "--rules", small_limit(tmp_path)))
    found = [(item["rule"], item["path"], item["commit"]) for item in document["findings"]]
    assert found == [
        (SIZE_RULE, "old.py", None),
        (SECRET_RULE, "open.env", first),
        (SIZE_RULE, "passing.py", first),
        (F401, "soft.py", None),
        (SIZE_RULE, "stays.py", first),
    ]
    assert document["unchecked"] == [*(f"{letter}.txt" for letter in "abcd"), "old.py", "passing.py", "stays.py"]
    assert [entry["paths"] for entry in document["ignored"]] == [["kept.env"], ["gone.env"]]


SELECTED = {
    "size": ([SIZE_RULE], "over.py"),
    "binary": ([BINARY_RULE, SECRET_RULE], "binary.sh"),
    "secret": ([SECRET_RULE, COMPLEXITY], None),
    "folder": ([FOLDER_RULE], "many"),
    "import": ([F401], "soft.py"),
}


@pytest.mark.parametrize("flags", [("--staged",), ("--all",)], ids=["staged", "all"])
@pytest.mark.parametrize("case", SELECTED.values(), ids=SELECTED.keys())
def test_a_selected_rule_brings_no_other_check_along(target, tmp_path, flags, case):
    chosen, path = case
    apply(target, {f"many/f{index:02}.txt": f"{index}\n" for index in range(40)})
    apply(target, {"over.py": OVER_LIMIT, "soft.py": "import os\n"})
    (target.path / "binary.sh").write_bytes(b"echo\0\n")
    target.stage()
    selected = [part for rule in chosen for part in ("--rule", rule)]
    document = report(target.check(*flags, "--json", "--rules", small_limit(tmp_path), *selected))
    assert [(item["rule"], item["path"]) for item in document["findings"]] == ([] if path is None else [(chosen[0], path)])


def test_a_deep_rule_and_its_idle_waiver_count_only_where_the_deep_tier_runs(target, tmp_path):
    rules = rules_with(tmp_path, [DEEP_RULE])
    target.write("seed.py", "x = 1\n")
    target.start_feature("base")
    apply(target, {"gap.py": "FIXTUREGAP = 1\n", "whole.py": "x = 1\n", IGNORE: entry(DEEP_GAP, "whole.py")})
    target.stage()
    assert target.check("--staged", "--rules", rules).returncode == 0
    target.commit()
    stale = target.check("--base", "main", "--rules", rules)
    assert (stale.returncode, f"stale {IGNORE} entry" in stale.stderr) == (2, True)
    assert target.check("--base", "main", "--rules", rules, "--rule", F401).returncode == 0
    target.write(IGNORE, "")
    target.commit()
    assert findings_of_rule(target.check("--base", "main", "--json", "--rules", rules), DEEP_GAP) == [("gap.py", None)]


def test_an_unread_lockfile_is_a_finding_only_where_the_tier_that_reads_it_runs(target, tmp_path):
    rules = small_limit(tmp_path)
    add_rules(tmp_path / "rules", [NEEDS_DATABASE])
    target.write("seed.py", "x = 1\n")
    target.start_feature("base")
    target.write("Cargo.lock", BODY + BODY)
    target.stage()
    staged = report(target.check("--staged", "--json", "--rules", rules))
    assert (staged["findings"], staged["unchecked"]) == ([], ["Cargo.lock"])
    target.commit()
    whole = report(target.check("--base", "main", "--json", "--rules", rules, "--db", database(tmp_path, 0)))
    assert places(whole, SIZE_RULE) == [("Cargo.lock", None)]


def test_only_the_waived_folder_a_change_touches_is_listed(target):
    folders = {f"{folder}/f{index:02}.txt": f"{folder}{index}\n" for folder in ("left", "idle") for index in range(40)}
    before = {**folders, IGNORE: entry(FOLDER_RULE, "left") + entry(FOLDER_RULE, "idle")}
    document = judged(target, "staged", before, {"left/f00.txt": None, "moved.txt": "left0\n"})
    assert (document["findings"], [item["paths"] for item in document["ignored"]]) == ([], [["left"]])


def test_a_bot_switched_off_is_noted_with_the_reason_of_the_checked_side(target):
    target.git("remote", "add", "origin", "git@github.com:example/app.git")
    switched = "tools:\n  dependabot: {enabled: false, reason: %s}\n"
    document = judged(target, "staged", {SCANNING: switched % "before"}, {SCANNING: switched % "after"})
    notes = [note for note in document["notes"] if "dependabot: disabled" in note]
    assert [note.rsplit(": ", 1)[1] for note in notes] == ["after", "after"]


def test_a_database_is_needed_where_a_rule_of_the_running_tiers_reads_it(target, tmp_path):
    rules = rules_with(tmp_path, [NEEDS_DATABASE, {**NEEDS_DATABASE, "id": FAST_NEED, "tier": "fast"}])
    target.write("a.py", "x = 1\n")
    target.stage()
    flags = ("--staged", "--no-db-update", "--db", str(tmp_path / "missing"), "--rules", rules)
    assert target.check(*flags, "--rule", NEEDS_DATABASE["id"]).returncode == 0
    refused = target.check(*flags)
    assert (refused.returncode, "quality db update" in refused.stderr) == (2, True)


def test_a_database_about_to_expire_is_warned_of(target, tmp_path):
    rules = rules_with(tmp_path, [NEEDS_DATABASE])
    edit_yaml(tmp_path / "rules" / "limits.yml", lambda document: document.update(db_warn_age_days=2, db_max_age_days=4))
    target.write("a.py", "x = 1\n")
    target.stage()
    warned = [target.check("--all", "--rules", rules, "--db", database(tmp_path, age)) for age in (1, 3)]
    assert [(result.returncode, " expires on " in result.stderr) for result in warned] == [(0, False), (0, True)]


def test_a_tool_failing_on_the_checked_side_stops_the_check(target):
    target.write('a"b.py', branchy("branchy", 12))
    target.stage()
    result = target.check("--staged")
    assert (result.returncode, result.stdout) == (2, "")
    assert "lizard" in result.stderr


def test_a_database_place_named_by_hand_may_be_open_to_others(target, tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    path_value = path_without(tmp_path / "bin", "trivy")
    result = quality(target.path, "db", "update", "--db", str(shared / "db"), path_value=path_value)
    assert (result.returncode, "trivy" in result.stderr, "cache directory" in result.stderr) == (2, True, False)


def test_an_index_of_unread_files_only_is_judged(target, tmp_path):
    target.write("over.py", OVER_LIMIT)
    target.stage()
    result = target.check("--all", "--json", "--rules", small_limit(tmp_path))
    assert (result.returncode, findings_of_rule(result, SIZE_RULE)) == (1, [("over.py", None)])


def test_unparsed_files_are_named_in_order(target):
    names = [f"{letter}.js" for letter in "fbdaec"]
    documents = [judged(target, "staged", {}, dict.fromkeys(names, "function ( {\n")), report(target.check("--all", "--json"))]
    assert [document["parse_incomplete"] for document in documents] == [sorted(names)] * 2
