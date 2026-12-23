import pytest

from tests.integration.hard.support import SECRET_LINE, SECRET_RULE
from tests.integration.hardening.decisions.support import apply, judged, places
from tests.integration.support import (
    coverage,
    edit_yaml,
    findings_of_rule,
    report,
    rule_for,
    rules_copy,
)

F401 = rule_for("F401")
DASH_RULE = "clean.em-dash"
SIZE_RULE = "security.oversized-code"
UNUSED_IMPORT = "import os\n"
WAIVED_DASH = f'title: "a \N{EM DASH} b"  # nocheck: {DASH_RULE} -- quoted text'


COMMENT = "clean.comment"
FILE_LINES = "clean.file-lines"


def limited(directory) -> str:
    """
    Args:
        directory: Where the copy of the rule data goes.

    Returns:
        Fast rule data whose size limit is the size of UNUSED_IMPORT, for --rules.
    """
    rules = rules_copy(directory / "rules")
    edit_yaml(rules / "limits.yml", lambda document: document.update(blob_max_bytes=len(UNUSED_IMPORT)))
    return str(rules)


def unchecked_names(target, rules: str) -> list:
    notes = report(target.check("--staged", "--json", "--rules", rules))["notes"]
    return [note.split(": ")[1] for note in notes if note.startswith("unchecked: ")]


def test_a_secret_is_found_in_every_wide_encoding(target):
    for name in ("utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
        (target.path / f"{name}.env").write_bytes(f"\ufeff{SECRET_LINE}".encode(name))
    target.commit()
    result = target.check("--all", "--json")
    assert findings_of_rule(result, SECRET_RULE) == [(f"utf-{name}.env", 1) for name in ("16-be", "16-le", "32-be", "32-le")]
    assert report(result)["unchecked"] == []


def test_a_damaged_object_stops_the_check_with_a_message(target):
    target.write("a.py", "".join(f"value_{index} = {index * index}\n" for index in range(400)))
    target.write("b.py", UNUSED_IMPORT)
    target.stage()
    blob = target.git("rev-parse", ":a.py").stdout.strip()
    stored = target.path / ".git/objects" / blob[:2] / blob[2:]
    stored.chmod(0o644)
    stored.write_bytes(stored.read_bytes()[:-200])
    result = target.check("--all")
    assert (result.returncode, result.stdout) == (2, "")
    assert result.stderr.startswith("quality: error: git ")


def test_a_file_at_the_size_limit_is_read_and_one_byte_more_is_not(target, tmp_path):
    apply(target, {"b_fits.py": UNUSED_IMPORT, "c_over.py": f"{UNUSED_IMPORT}\n", "a_over.txt": f"{UNUSED_IMPORT}\n"})
    target.stage()
    document = report(target.check("--staged", "--json", "--rules", limited(tmp_path)))
    assert places(document, F401) == [("b_fits.py", 1)]
    assert places(document, SIZE_RULE) == [("c_over.py", None)]
    assert document["unchecked"] == ["a_over.txt", "c_over.py"]


def test_only_an_untouched_file_with_a_control_character_in_its_name_is_noted(target, tmp_path):
    apply(target, {"seed.py": "x = 1\n", "over.py": f"{UNUSED_IMPORT}\n", "x\ny.txt": "a\n"})
    target.commit()
    commit = target.git("rev-parse", "HEAD").stdout.strip()
    for oid, name in (("1" * len(commit), "module"), (commit, "x\nz")):
        target.git("update-index", "--add", "--cacheinfo", f"160000,{oid},{name}")
    target.git("commit", "-q", "-m", "submodules")
    target.write("new.py", "x = 1\n")
    target.git("add", "new.py")
    rules = limited(tmp_path)
    assert unchecked_names(target, rules) == ["x\ny.txt", "x\nz"]
    target.git("rm", "-q", "x\ny.txt")
    assert unchecked_names(target, rules) == ["x\nz"]
    whole = target.check("--all")
    assert (whole.returncode, "cannot check a file whose name holds a control character" in whole.stderr) == (2, True)


def test_the_first_name_with_a_control_character_is_the_one_a_refusal_shows(target):
    target.start_feature("base")
    for letter in "bac":
        apply(target, {f"{letter}\t.txt": "a\n"})
        target.commit()
    result = target.check("--base", "main")
    assert (result.returncode, "a control character: a" in result.stderr) == (2, True)


def test_a_file_with_a_control_character_in_its_name_is_the_original_of_no_copy(target):
    static = "server {\n  listen 80;\n  root /srv;\n}\n"
    apply(target, {"seed.py": "x = 1\n", "conf/si\nte.conf": static})
    target.commit()
    apply(target, {"tests/data/site.conf": static})
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), "test.fixture-copy") == []


def test_the_census_counts_a_file_over_the_size_limit_by_its_name(target, tmp_path):
    apply(target, {"fits.py": UNUSED_IMPORT, "over.py": f"{UNUSED_IMPORT}\n", "over.xyz": f"{UNUSED_IMPORT}\n", "script": f"#!/bin/bash\n{UNUSED_IMPORT}"})
    target.commit()
    kinds = coverage(target.path, "--rules", limited(tmp_path))["kinds"]
    assert {kind: row["files"] for kind, row in kinds.items()} == {"python": 2, "unclassified *.xyz": 1, "unclassified script": 1}


@pytest.mark.parametrize("name", [".qualityignore.yml", "sub/.nocheck"])
def test_a_waiver_file_over_the_size_limit_is_refused(target, tmp_path, name):
    apply(target, {"sub/a.py": UNUSED_IMPORT, name: f"# {UNUSED_IMPORT}"})
    target.stage()
    result = target.check("--staged", "--rules", limited(tmp_path))
    assert (result.returncode, result.stdout) == (2, "")
    assert f"{name} must be a regular file under the size limit" in result.stderr


@pytest.mark.parametrize("name", ["page.yml", "page.yml.j2"])
@pytest.mark.parametrize("text", [WAIVED_DASH, f"{WAIVED_DASH}\n", f"\n{WAIVED_DASH}"], ids=["no-newline", "newline", "blank-first"])
def test_a_nocheck_on_the_last_line_counts(target, name, text):
    document = judged(target, "staged", {}, {name: text})
    assert places(document, DASH_RULE) == []
    assert [item["path"] for item in document["nocheck"]] == [name]


FIXED_AND_NEW = {
    "both on the first line": ({"a.py": "import os\nx = 1\n"}, {"a.py": "x = 1\n", "b.py": "import re\ny = 1\n"}, ("b.py", 1)),
    "both on the last line": ({"a.py": "x = 1\nimport os\n"}, {"a.py": "x = 1\n", "b.py": "y = 1\nimport re\n"}, ("b.py", 2)),
    "beside an old one on the same line of another file": (
        {"a.py": "import os\n", "c.py": "import json\n"},
        {"a.py": "import os\nx = 1\n", "b.py": "import re\n", "c.py": "z = 1\n"},
        ("b.py", 1),
    ),
    "beside an old one in the same file": (
        {"a.py": "import os\nimport json\n"},
        {"a.py": "import os\nx = 1\nimport re\n"},
        ("a.py", 3),
    ),
}


@pytest.mark.parametrize("case", FIXED_AND_NEW.values(), ids=FIXED_AND_NEW.keys())
def test_a_fixed_finding_never_pays_for_a_new_one(target, case):
    before, after, new = case
    assert places(judged(target, "staged", before, after), F401) == [new]


@pytest.mark.parametrize("before", ["import os", "import os\n", "x = 1\nimport os\n"], ids=["only-line", "first-line", "last-line"])
def test_an_old_finding_that_moves_to_the_middle_of_another_file_stays_old(target, before):
    document = judged(target, "staged", {"a.py": before}, {"a.py": "x = 1\n", "b.py": "y = 1\nimport os\n\nz = 1\n"})
    assert places(document, F401) == []


@pytest.mark.parametrize("name", [".qualityignore.yml", "sub/.nocheck"])
def test_a_waiver_file_in_a_submodules_place_is_refused(target, name):
    apply(target, {"a.py": UNUSED_IMPORT})
    commit = target.commit()
    target.git("update-index", "--add", "--cacheinfo", f"160000,{commit},{name}")
    result = target.check("--staged")
    assert (result.returncode, f"{name} must be a regular file under the size limit" in result.stderr) == (2, True)


def test_a_waiver_file_that_is_a_link_is_refused_whatever_its_target_is_called(target):
    apply(target, {"a.py": UNUSED_IMPORT, "[]": ""})
    (target.path / ".qualityignore.yml").symlink_to("[]")
    target.stage()
    result = target.check("--staged")
    assert (result.returncode, ".qualityignore.yml must be a regular file" in result.stderr) == (2, True)


def test_a_finding_past_the_last_line_is_reported(target):
    document = judged(target, "staged", {"old.py": "x = (\n"}, {"old.py": "x = (\n\n", "new.py": "x = (\n"})
    assert ("new.py", 2) in places(document, "coding.syntax-error")


def test_a_last_line_without_a_line_break_counts_as_a_line(target, tmp_path):
    rules = rules_copy(tmp_path / "rules")
    edit_yaml(rules / "clean.yml", lambda document: next(rule for rule in document if rule["id"] == FILE_LINES)["metric"].update(limit=2))
    two, three = "x = 1\ny = 2", "x = 1\ny = 2\nz = 3"
    apply(target, {"empty.py": "", "open_fits.py": two, "closed_fits.py": f"{two}\n", "open.py": three, "closed.py": f"{three}\n"})
    target.stage()
    document = report(target.check("--all", "--json", "--rules", str(rules)))
    found = [(item["path"], item["value"]) for item in document["findings"] if item["rule"] == FILE_LINES]
    assert found == [("closed.py", 3), ("open.py", 3)]


def test_only_a_blank_line_between_cuts_a_comment_off_its_exception(target):
    block = "x = 1\n# Exception: a trip-wire\n%s# that continues\n"
    apply(target, {"before.py": f"y = 1\n\n{block % ''}", "after.py": f"{block % ''}\ny = 2\n", "between.py": block % "  \n"})
    target.stage()
    assert findings_of_rule(target.check("--staged", "--json"), COMMENT) == [("between.py", 4)]
