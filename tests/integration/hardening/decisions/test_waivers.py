import pytest

from tests.integration.hardening.decisions.support import judged, offline_notes, places
from tests.integration.support import report, rules_copy

COMMENTS = ".quality/comments.yml"
IDLE = "# nocheck: coding.undefined-name -- idle\n"
IGNORE = ".qualityignore.yml"
REFUSED = "clean.refused-waiver"
UNUSED = "clean.unused-nocheck"
UNUSED_IMPORT = "coding.unused-import"


def reasons(document: dict) -> list:
    return [entry["reason"] for entry in document["ignored"]]


def test_the_ignore_file_answers_before_a_folder_nocheck(target):
    files = {
        IGNORE: f"- rule: {UNUSED_IMPORT}\n  reason: ignore file\n",
        "pkg/__init__.py": "",
        "pkg/.nocheck": f"# nocheck: {UNUSED_IMPORT} -- folder\n",
        "pkg/a.py": "import os\n",
    }
    document = judged(target, "staged", {}, files)
    assert document["findings"] == []
    assert reasons(document) == ["ignore file"]


def test_an_entry_is_reported_once_whatever_it_waives(target):
    files = {
        IGNORE: f"- rule: {UNUSED}\n  paths: [b.py]\n  reason: idle nochecks\n- rule: clean\n  reason: group\n",
        "a.py": f"x = 1\n# narration of the next line\ny = 2\nz = 3  {IDLE}",
        "b.py": f"x = 1  {IDLE}",
    }
    document = judged(target, "staged", {}, files)
    assert document["findings"] == []
    assert reasons(document) == ["group", "idle nochecks"]


def test_a_refused_waiver_is_named_and_an_example_of_one_is_not(target):
    files = {
        IGNORE: "- rule: test.fixture-copy  # nocheck: test.value-pinning -- beside an entry\n  reason: example\n",
        "docs/example.yml": "- rule: test.fixture-copy\n  reason: example\n",
        "z.py": "import os\n",
    }
    document = judged(target, "staged", {}, files)
    assert places(document, REFUSED) == [(IGNORE, 1), (IGNORE, 1)]
    assert places(document, UNUSED_IMPORT) == [("z.py", 1)]
    assert offline_notes(document)[-2:] == [
        f"{REFUSED}: {IGNORE}:1 names test.fixture-copy, which takes no waiver",
        f"{REFUSED}: {IGNORE}:1 names test.value-pinning, which takes no waiver",
    ]


def test_a_waiver_only_github_asks_for_is_not_unused_elsewhere(target, mode):
    waiver = "# nocheck: repo.bots.automerge-gate -- the operator starts it"
    files = {".github/workflows/merge.yml": f"on: workflow_dispatch  {waiver}\n", "a.py": f"x = 1  {IDLE}"}
    assert places(judged(target, mode, {}, files), UNUSED) == [("a.py", 1)]
    alone = report(target.judge(mode, "--json", "--rule", UNUSED))
    assert places(alone, UNUSED) == []


def test_an_old_finding_the_new_entry_waives_makes_no_copy_of_it_old(target, mode):
    entry = f"- rule: {UNUSED_IMPORT}\n  paths: [a.py]\n  reason: legacy\n"
    document = judged(target, mode, {"a.py": "import os\n"}, {IGNORE: entry, "a.py": "import os\n\nx = 1\n", "b.py": "import os\n"})
    assert places(document, UNUSED_IMPORT) == [("b.py", 1)]


def test_only_a_nocheck_idle_on_the_old_side_is_an_old_one(target):
    waiver = f"  # nocheck: {UNUSED_IMPORT} -- fixture\n"
    before = {"idle.py": f"x = 1{waiver}", "used.py": f"import os{waiver}"}
    after = {"idle.py": f"x = 1{waiver}y = 2\n", "used.py": f"x = 1{waiver}"}
    assert places(judged(target, "staged", before, after), UNUSED) == [("used.py", 1)]


def test_waivers_the_old_side_cannot_read_are_noted_and_make_nothing_old(target):
    before = {IGNORE: f"- rule: {UNUSED_IMPORT}\n", COMMENTS: "directive: []\n", "a.py": f"x = 1  {IDLE}"}
    after = {IGNORE: "", COMMENTS: "directives: []\n", "a.py": f"x = 1  {IDLE}y = 2\n"}
    document = judged(target, "staged", before, after)
    assert places(document, UNUSED) == [("a.py", 1)]
    assert [note.split(": ")[0] for note in document["notes"] if note.startswith("base side failed, so its")] == [
        f"base side failed, so its {IGNORE} and .nocheck files waive no soft finding",
        "base side failed, so its unused nochecks are not judged",
    ]


@pytest.mark.parametrize(("rule", "code"), [(UNUSED_IMPORT, 2), ("coding", 0)], ids=["read from the head", "a member read from the base"])
def test_with_waivers_from_the_base_an_idle_entry_is_stale_only_where_the_head_is_read(target, rule, code):
    target.write("a.py", "x = 1\n")
    target.start_feature("base")
    target.write(IGNORE, f"- rule: {rule}\n  reason: idle\n")
    target.commit()
    result = target.check("--all", "--json", "--waivers-from", "main")
    assert result.returncode == code
    assert ("stale" in result.stderr) == (code == 2)


@pytest.mark.parametrize("content", ["sections: [Args]\n", ""], ids=["other keys only", "empty"])
def test_a_rule_catalogue_without_a_comment_marker_is_refused(target, tmp_path, content):
    rules = rules_copy(tmp_path / "rules")
    (rules / "comments.yml").write_text(content, encoding="utf-8")
    target.write("a.py", "x = 1\n")
    target.stage()
    result = target.check("--staged", "--rules", str(rules))
    assert result.returncode == 2
    assert "rule data: comments.yml is missing key 'marker'" in result.stderr


@pytest.mark.parametrize("remote", ["https://github.com/example/app.git", "https://git.example.org/app.git"], ids=["github", "elsewhere"])
def test_an_entry_of_a_bot_rule_is_not_stale_where_the_rule_judges_nothing(target, remote):
    target.git("remote", "add", "origin", remote)
    target.write("a.py", "x = 1\n")
    target.write(IGNORE, "- rule: repo.bots.missing-config\n  reason: fixture\n")
    target.stage()
    result = target.check("--all", "--json")
    assert (result.returncode, report(result)["findings"]) == (0, [])


@pytest.mark.parametrize("behind", ["", "\t# why"], ids=["plain", "tab"])
def test_an_entry_that_waives_nothing_is_reported_whatever_reads_the_file(target, mode, behind):
    files = {IGNORE: f"- rule: test.text-presence{behind}\n  reason: the runner reads this copy\n", "a.py": "x = 1\n"}
    assert places(judged(target, mode, {}, files), REFUSED) == [(IGNORE, 1)]
