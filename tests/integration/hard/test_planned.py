import pytest

from tests.integration.support import (
    report,
    rule_for,
    rule_ids,
    rules_without_pending,
)

EVAL, UNUSED_IMPORT = "security.eval-exec", rule_for("F401")
PARTIAL, UNREAD = "security.partial-scan", "security.unread-python"
IGNORE = ".qualityignore.yml"
EVAL_LINE = "X = eval(input())\n"
PLANNED = "  planned: true\n"


def entry(rule: str, paths: str) -> str:
    return f"- rule: {rule}\n  paths: {paths}\n  reason: accepted\n"


@pytest.fixture
def scan(target, tmp_path):
    rules = str(rules_without_pending(tmp_path / "rules"))
    return lambda *flags: target.check("--all", "--rules", rules, "--json", *flags)


@pytest.fixture
def planned(target):
    target.write("a.py", "x = 1\n")
    target.write(IGNORE, entry(EVAL, "[new.py]") + PLANNED)
    target.commit()
    return target


def test_a_planned_entry_is_named_until_its_file_is_there(planned, scan):
    result = scan()
    assert result.returncode == 0, result.stderr
    assert [note for note in report(result)["notes"] if note.startswith("planned") and "new.py" in note]


def test_the_change_that_adds_the_file_is_green_when_it_makes_the_entry_a_plain_one(planned, scan):
    planned.git("checkout", "-q", "-b", "feature/x")
    planned.write("new.py", EVAL_LINE)
    planned.write(IGNORE, entry(EVAL, "[new.py]"))
    planned.commit()
    assert planned.check("--base", "main").returncode == 0
    for flags in ((), ("--waivers-from", "main")):
        result = scan(*flags)
        assert result.returncode == 0, result.stderr
        assert [found["reason"] for found in report(result)["ignored"]] == ["accepted"]


def test_an_entry_that_stays_planned_beside_its_file_is_refused(planned, scan):
    planned.git("checkout", "-q", "-b", "feature/x")
    planned.write("new.py", EVAL_LINE)
    planned.commit()
    for flags in ((), ("--waivers-from", "main")):
        result = scan(*flags)
        assert result.returncode == 2
        assert "remove planned" in result.stderr


@pytest.mark.parametrize("named", ["new.py", "/pkg", "pkg"])
def test_a_planned_entry_is_refused_beside_any_file_it_waives(target, scan, named):
    target.write("a.py", "x = 1\n")
    target.write("pkg/new.py", EVAL_LINE)
    target.write(IGNORE, entry(EVAL, f"[{named}]") + PLANNED)
    target.commit()
    result = scan()
    assert result.returncode == 2
    assert "'pkg/new.py'" in result.stderr


@pytest.mark.parametrize(
    ("rule", "named", "code"),
    [
        (PARTIAL, "#new.py", 2),
        (UNREAD, "#new.py", 2),
        (UNREAD, "/#new.py", 2),
        (UNREAD, "new.py", 0),
        (EVAL, "#new.py", 0),
        ("security", "#new.py", 2),
        ("security", "new.py", 2),
    ],
)
def test_a_planned_entry_waits_as_long_as_it_waives_no_file(target, scan, rule, named, code):
    for path in ("#new.py", "pkg/new.py", "pkg/__init__.py"):
        target.write(path, "")
    target.write(IGNORE, entry(rule, f'["{named}"]') + PLANNED)
    target.commit()
    assert scan().returncode == code


def test_a_planned_entry_named_from_the_root_waits_beside_a_file_of_the_same_name(target, scan):
    target.write("pkg/__init__.py", "")
    target.write("pkg/new.py", "x = 1\n")
    target.write(IGNORE, entry(EVAL, "[/new.py]") + PLANNED)
    target.commit()
    result = scan()
    assert result.returncode == 0, result.stderr
    target.write("pkg/new.py", EVAL_LINE)
    target.commit()
    assert EVAL in rule_ids(scan())


@pytest.mark.parametrize(("before", "after", "said"), [(PLANNED, "", False), ("", PLANNED, True)])
def test_the_audit_names_a_change_of_planned(target, before, after, said):
    target.write("a.py", "x = 1\n")
    target.write(IGNORE, entry(EVAL, "[new.py]") + before)
    target.start_feature("base")
    target.write(IGNORE, entry(EVAL, "[new.py]") + after)
    target.commit()
    (line,) = [note for note in report(target.check("--base", "main", "--json"))["notes"] if note.startswith("audit: ")]
    assert " changed " in line
    assert ("planned" in line) is said


def test_a_change_cannot_plan_an_entry_for_its_own_finding(target, scan):
    target.write("a.py", "x = 1\n")
    target.start_feature("base")
    target.write("new.py", EVAL_LINE)
    target.write(IGNORE, entry(EVAL, "[other.py]") + PLANNED + entry(EVAL, "[new.py]"))
    target.commit()
    for result in (target.check("--base", "main", "--json"), scan("--waivers-from", "main")):
        assert result.returncode == 1
        assert EVAL in rule_ids(result)


@pytest.mark.parametrize(
    ("text", "said"),
    [
        (entry(EVAL, "[new.py]") + "  planned: false\n", "must be true or absent"),
        (entry(EVAL, "[new.py]") + "  planned: soon\n", "must be true or absent"),
        (entry(EVAL, "[new/*.py]") + PLANNED, "literal file paths"),
        (entry(EVAL, "[new/]") + PLANNED, "literal file paths"),
        (entry(UNUSED_IMPORT, "[new.py]") + PLANNED, "can bring the entry"),
    ],
)
def test_an_entry_that_is_planned_without_need_or_without_its_files_is_refused(target, scan, text, said):
    target.write("a.py", "x = 1\n")
    target.write(IGNORE, text)
    target.commit()
    result = scan()
    assert result.returncode == 2
    assert said in result.stderr
