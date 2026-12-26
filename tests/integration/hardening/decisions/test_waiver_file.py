import pytest

from tests.integration.hardening.decisions.support import apply, entry, judged, places
from tests.integration.support import (
    add_rules,
    findings_of_rule,
    report,
    rule_for,
    rules_copy,
)

F401 = rule_for("F401")
COMPLEXITY = "clean.complexity"
UNWAIVABLE = "test.text-presence"
REFUSED = "clean.refused-waiver"
GAP = "security.fixture-gap"
IGNORE = ".qualityignore.yml"
SCANNING = ".quality/scanning.yml"
UNUSED = "import os\n"
EMPTY_EXCEPT = "coding.empty-except"
UNUSED_NOCHECK = "clean.unused-nocheck"
GAP_RULE = {
    "id": GAP,
    "severity": "high",
    "summary": "Fixture gap",
    "changed_only": True,
    "file_level": True,
    "enforcer": {"python": {"tool": "rg", "pattern": "FIXTUREGAP"}},
}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("5\n", "top level must be a list"),
        (f"rule: {F401}\nreason: fixture\n", "top level must be a list"),
        ("- text\n", "entry 1 must be a mapping"),
        (f"{entry(F401)}- rule: {F401}\n  reason: '  '\n", "entry 2 needs a non-empty reason"),
        (entry(F401, "a.py", "3"), "entry 1 paths must be a list of strings"),
        (f"{entry(F401)}  zone: 1\n  area: 2\n", "unknown keys ['area', 'zone']"),
    ],
    ids=["number", "mapping", "text entry", "blank reason", "number as path", "unknown keys"],
)
def test_a_malformed_waiver_file_stops_the_check_and_names_the_place(target, text, message):
    apply(target, {"a.py": UNUSED, IGNORE: text})
    target.stage()
    result = target.check("--staged")
    assert result.returncode == 2
    assert message in result.stderr


@pytest.mark.parametrize(
    "broken",
    ["- rule: [\n", f"- text\n- reason: fixture\n- rule: [coding]\n  reason: fixture\n{entry(F401)}"],
    ids=["no YAML", "entries without a rule name"],
)
def test_a_waiver_file_broken_on_the_base_side_can_be_repaired(target, mode, broken):
    before = {"a.py": UNUSED, IGNORE: broken}
    document = judged(target, mode, before, {"a.py": f"{UNUSED}x = 1\n", "b.py": UNUSED, IGNORE: entry(COMPLEXITY)})
    assert places(document, F401) == [("b.py", 1)]


def test_the_last_rule_of_an_entry_is_the_one_a_refused_waiver_names(target):
    text = f"- rule: {F401}\n  rule: {UNWAIVABLE}\n  reason: fixture\n- rule: {UNWAIVABLE}\n  rule: {F401}\n  reason: fixture\n"
    assert places(judged(target, "staged", {}, {IGNORE: text}), REFUSED) == [(IGNORE, 2)]


def test_an_entry_is_listed_once_and_the_outermost_folder_waives_first(target):
    waiver = f"# nocheck: {F401} -- %s\n"
    document = judged(
        target,
        "staged",
        {},
        {"+x/.nocheck": waiver % "inner", ".nocheck": waiver % "outer", "+x/a.py": UNUSED, "+x/b.py": UNUSED},
    )
    assert places(document, F401) == []
    assert document["ignored"] == [{"rule": F401, "paths": [], "reason": "outer"}]


def test_the_audit_lines_of_a_range_follow_the_rule_names(target):
    names = ("alpha", "beta", "delta", "gamma", "omega")
    before = "".join(f"- rule: {kind}.{name}\n  reason: old\n" for name in reversed(names) for kind in ("changed", "removed"))
    after = "".join(f"- rule: {kind}.{name}\n  reason: new\n" for name in reversed(names) for kind in ("changed", "added"))
    document = judged(target, "base", {IGNORE: before}, {IGNORE: after})
    audit = [note.split()[2:4] for note in document["notes"] if note.startswith("audit: ")]
    assert audit == [[kind, f"rule={kind}.{name}"] for kind in ("removed", "added", "changed") for name in names]


def test_a_gap_of_a_whole_file_is_waived_by_its_own_rule_and_literal_path_only(target, tmp_path):
    rules = rules_copy(tmp_path / "rules")
    add_rules(rules, [GAP_RULE])
    flags = ("--staged", "--json", "--rules", str(rules), "--rule", GAP)
    target.write("seed.py", "x = 1\n")
    target.commit()
    apply(target, {"gap.py": "FIXTUREGAP = 1\n", "whole.py": "x = 1\n", IGNORE: entry("coding", "gap.py")})
    target.stage()
    assert findings_of_rule(target.check(*flags), GAP) == [("gap.py", None)]
    target.write(IGNORE, entry("security", "gap.py"))
    target.stage()
    assert findings_of_rule(target.check(*flags), GAP) == []
    target.write(IGNORE, entry(GAP, "gap.py", "whole.py"))
    target.stage()
    stale = target.check(*flags)
    assert stale.returncode == 2
    assert f"stale {IGNORE} entry" in stale.stderr


def test_an_entry_counts_as_stale_only_when_every_rule_it_names_ran(target):
    apply(target, {"a.py": "x = 1\n", IGNORE: entry("coding") + entry(COMPLEXITY)})
    target.stage()
    assert target.check("--all", "--rule", F401).returncode == 0
    target.write(IGNORE, entry(F401))
    target.stage()
    stale = target.check("--all", "--rule", F401)
    assert (stale.returncode, f"stale {IGNORE} entry" in stale.stderr) == (2, True)


def test_tools_switched_off_are_listed_by_name_and_a_malformed_list_stops_the_check(target):
    off = "{enabled: false, reason: fixture}"
    apply(target, {"a.py": "x = 1\n", SCANNING: f"tools:\n  ruff: {off}\n  rg: {off}\n  lizard: {off}\n"})
    target.stage()
    notes = report(target.check("--all", "--json"))["notes"]
    assert [note for note in notes if note.startswith("not_covered: tool ")] == [
        f"not_covered: tool {name}: fixture" for name in ("lizard", "rg", "ruff")
    ]
    target.write(SCANNING, "tools: [ruff]\n")
    target.stage()
    result = target.check("--all")
    assert result.returncode == 2
    assert SCANNING in result.stderr


def test_a_waiver_of_a_rule_that_lost_one_of_its_tools_is_never_judged_unused(target):
    broad = "def f():\n    try:\n        g()\n        h()\n    except Exception:\n        pass\n"
    inline = broad.replace("pass", f"pass  # nocheck: {EMPTY_EXCEPT} -- best effort")
    apply(target, {"a.py": inline, "b.py": broad, IGNORE: entry(EMPTY_EXCEPT, "b.py")})
    target.write(SCANNING, "tools:\n  ruff: {enabled: false, reason: fixture}\n")
    target.stage()
    result = target.check("--all", "--json")
    assert findings_of_rule(result, UNUSED_NOCHECK) == []
    assert result.returncode == 0
    target.write(SCANNING, "tools:\n  hadolint: {enabled: false, reason: fixture}\n")
    apply(target, {"a.py": "x = 1\n", "b.py": "x = 1\n"})
    target.stage()
    assert f"stale {IGNORE} entry" in target.check("--all").stderr
