from pathlib import Path
from types import SimpleNamespace

from quality.ignorefile import folder_entries
from quality.ignorefile import parse as parse_ignore
from quality.optout import (
    checked_entries,
    disabled_tools,
    not_covered_notes,
    silenced,
    switch_off,
    without_tools,
)
from quality.ruledata import load, locate
from quality.scanning import EMPTY, parse

DATA = load(locate(str(Path(__file__).resolve().parents[2] / "rules")))
SEMGREP_OFF = b"tools:\n  semgrep: {enabled: false, reason: no JavaScript here}\n  ruff: {enabled: true, reason: kept}\n"


def test_no_file_switches_nothing_off():
    assert disabled_tools(EMPTY, DATA.tools) == {}


def test_a_tool_switched_off_with_a_reason_is_disabled():
    assert disabled_tools(parse(SEMGREP_OFF), DATA.tools) == {"semgrep": "no JavaScript here"}


def test_a_name_outside_tools_yml_is_left_to_its_owner():
    scanning = parse(b"tools:\n  coderabbit: {enabled: false, reason: private repository}\n")
    assert disabled_tools(scanning, DATA.tools) == {}


def test_a_disabled_tool_prints_as_not_covered_with_its_reason():
    assert not_covered_notes({"semgrep": "no JavaScript here"}) == ["not_covered: tool semgrep: no JavaScript here"]


def test_a_switched_off_tool_loses_every_binding_and_the_others_keep_theirs():
    kept = without_tools(DATA, {"semgrep"}).bindings()
    assert "semgrep" not in kept
    assert set(kept) == set(DATA.bindings()) - {"semgrep"}
    assert [len(kept[tool]) for tool in sorted(kept)] == [len(DATA.bindings()[tool]) for tool in sorted(kept)]


def test_an_ignore_entry_of_a_switched_off_tool_is_not_judged_stale():
    entries = parse_ignore(b"- rule: security.static-analysis\n  reason: x\n- rule: coding.unused-import\n  reason: y\n", DATA)
    assert [entry.rule for entry in checked_entries(DATA, entries, {"semgrep": "off"}, set())] == ["coding.unused-import"]
    assert len(checked_entries(DATA, entries, {}, set())) == 2


def test_a_group_entry_whose_member_lost_its_only_tool_is_not_judged_stale():
    entries = parse_ignore(b"- rule: test\n  reason: x\n", DATA) + folder_entries({"": b"# nocheck: test -- y\n"}, DATA)
    assert [entry.rule for entry in entries] == ["test", "test"]
    assert checked_entries(DATA, entries, {"passledger": "passledger not on PATH"}, set()) == []
    assert checked_entries(DATA, entries, {}, set()) == entries


def test_an_entry_of_a_rule_that_judges_nothing_here_is_not_judged_stale():
    entries = parse_ignore(b"- rule: repo.bots.missing-config\n  reason: x\n- rule: coding.unused-import\n  reason: y\n", DATA)
    assert checked_entries(DATA, entries, {}, {"repo.bots.missing-config"}) == entries[1:]
    assert checked_entries(DATA, entries, {}, set()) == entries


def test_silenced_names_every_rule_a_disabled_tool_enforces():
    bindings = DATA.bindings()
    for tool, items in bindings.items():
        assert silenced(DATA, {tool}) == {binding.rule.id for binding in items}
    assert silenced(DATA, set(bindings)) == {binding.rule.id for items in bindings.values() for binding in items}
    assert silenced(DATA, set()) == set()


def test_switch_off_strips_the_collector_and_reports_the_reason():
    snapshot = SimpleNamespace(irregular=set(), unchecked=[], files={".quality/scanning.yml": None}, data=lambda _name: SEMGREP_OFF, unjudged=set())
    collector = SimpleNamespace(data=DATA)
    assert switch_off(collector, snapshot) == {"semgrep": "no JavaScript here"}
    assert snapshot.unjudged == silenced(DATA, {"semgrep"})
    assert "semgrep" not in collector.data.bindings()
