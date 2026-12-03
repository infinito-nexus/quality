from pathlib import Path

import pytest

from quality import QualityError
from quality.gate import Hit
from quality.ignorefile import entry_lines, folder_entries, parse
from quality.optout import checked_entries
from quality.ruledata import (
    FIXTURE_COPY,
    REFUSED_WAIVER,
    UNUSED_NOCHECK,
    build_rule,
    load,
    locate,
)
from quality.waivers import finding_notes, suppressed
from tests.integration.support import catalogue
from tests.unit.deep.support import snapshot_of

DATA = load(locate(str(Path(__file__).resolve().parents[2] / "rules")))
UNWAIVABLE = DATA.runner_rule(FIXTURE_COPY).id
REFUSED = DATA.runner_rule(REFUSED_WAIVER).id
UNUSED = DATA.runner_rule(UNUSED_NOCHECK).id
WAIVABLE = "coding.unused-import"
GROUP = UNWAIVABLE.split(".")[0]
FIXTURE = "tests/fixtures/github.yml"
ENTRY = {"id": "coding.print-call", "severity": "low", "summary": "s", "enforcer": {"python": {"tool": "ruff", "codes": ["T201"]}}}


def rule_named(rule_id: str):
    return next(rule for rule in DATA.rules if rule.id == rule_id)


def hit(rule_id: str, path: str, line: int) -> Hit:
    return Hit(rule_named(rule_id), path, line, "", "", None, "", None, False, frozenset(), ())


def outcome(root: Path, files: dict, hits: list) -> tuple:
    snapshot = snapshot_of(root, files)
    entries = parse(files[".qualityignore.yml"].encode(), DATA) if ".qualityignore.yml" in files else []
    folders = folder_entries({"tests": files["tests/.nocheck"].encode()}, DATA) if "tests/.nocheck" in files else []
    kept, generated, _ignored, _nocheck, _pairs = suppressed(DATA, snapshot, list(files), hits, (entries + folders, entries))
    return sorted((item.rule.id, item.path, item.line) for item in kept + generated)


@pytest.mark.parametrize(("value", "unwaivable"), [(False, True), (True, False)])
def test_the_loader_reads_waivable_as_a_boolean(value, unwaivable):
    assert build_rule({**ENTRY, "waivable": value}, "fixture.yml", {}).unwaivable is unwaivable


def test_an_entry_without_waivable_stays_waivable():
    assert build_rule(ENTRY, "fixture.yml", {}).unwaivable is False


@pytest.mark.parametrize("value", ["false", "no", 0, None, []])
def test_the_loader_refuses_a_waivable_other_than_a_boolean(value):
    with pytest.raises(QualityError, match="coding.print-call sets waivable other than a boolean"):
        build_rule({**ENTRY, "waivable": value}, "fixture.yml", {})


INLINE = 'entrypoint: "a\\nb\\nc"  # nocheck: {name} -- the runner reads this copy\n'


@pytest.mark.parametrize(
    ("name", "rule_id", "expected"),
    [
        (UNWAIVABLE, UNWAIVABLE, [(REFUSED, FIXTURE, 1), (UNWAIVABLE, FIXTURE, 1)]),
        (WAIVABLE, WAIVABLE, []),
        (GROUP, UNWAIVABLE, [(UNUSED, FIXTURE, 1), (UNWAIVABLE, FIXTURE, 1)]),
    ],
    ids=["refused", "waivable control", "group name neither waives nor is refused"],
)
def test_an_inline_nocheck_of_an_unwaivable_rule_is_refused(tmp_path, name, rule_id, expected):
    files = {FIXTURE: INLINE.format(name=name)}
    assert outcome(tmp_path, files, [hit(rule_id, FIXTURE, 1)]) == expected


def test_a_refused_nocheck_without_a_finding_is_not_also_an_unused_one(tmp_path):
    files = {FIXTURE: INLINE.format(name=UNWAIVABLE)}
    assert outcome(tmp_path, files, []) == [(REFUSED, FIXTURE, 1)]


IGNORE = "- rule: {waivable}\n  reason: why\n- rule: {name}\n  paths: [tests/]\n  reason: the runner reads this copy\n"


@pytest.mark.parametrize(
    ("name", "rule_id", "expected"),
    [
        (UNWAIVABLE, UNWAIVABLE, [(REFUSED, ".qualityignore.yml", 3), (UNWAIVABLE, FIXTURE, 2)]),
        (WAIVABLE, WAIVABLE, []),
        (GROUP, UNWAIVABLE, [(UNWAIVABLE, FIXTURE, 2)]),
    ],
    ids=["refused", "waivable control", "group name neither waives nor is refused"],
)
def test_an_ignore_entry_of_an_unwaivable_rule_is_refused(tmp_path, name, rule_id, expected):
    files = {".qualityignore.yml": IGNORE.format(waivable=WAIVABLE, name=name), FIXTURE: "a: 1\nb: 2\n"}
    assert outcome(tmp_path, files, [hit(rule_id, FIXTURE, 2)]) == expected


MERGED = "- rule: {waivable}\n  reason: why\n- <<: {{rule: {name}}}\n  paths: [tests/]\n  reason: the runner reads this copy\n"


@pytest.mark.parametrize(
    ("name", "rule_id", "expected"),
    [
        (UNWAIVABLE, UNWAIVABLE, [(REFUSED, ".qualityignore.yml", 3), (UNWAIVABLE, FIXTURE, 2)]),
        (WAIVABLE, WAIVABLE, []),
    ],
    ids=["refused", "waivable control"],
)
def test_an_ignore_entry_naming_an_unwaivable_rule_through_a_merge_key_is_refused(tmp_path, name, rule_id, expected):
    files = {".qualityignore.yml": MERGED.format(waivable=WAIVABLE, name=name), FIXTURE: "a: 1\nb: 2\n"}
    assert outcome(tmp_path, files, [hit(rule_id, FIXTURE, 2)]) == expected


@pytest.mark.parametrize(
    ("name", "rule_id", "expected"),
    [
        (UNWAIVABLE, UNWAIVABLE, [(REFUSED, "tests/.nocheck", 2), (UNWAIVABLE, FIXTURE, 2)]),
        (WAIVABLE, WAIVABLE, []),
    ],
    ids=["refused", "waivable control"],
)
def test_a_folder_nocheck_of_an_unwaivable_rule_is_refused(tmp_path, name, rule_id, expected):
    files = {"tests/.nocheck": f"# fixtures\n# nocheck: {name} -- the runner reads this copy\n", FIXTURE: "a: 1\nb: 2\n"}
    assert outcome(tmp_path, files, [hit(rule_id, FIXTURE, 2)]) == expected


@pytest.mark.parametrize(("name", "refused"), [(UNWAIVABLE, True), (WAIVABLE, False)], ids=["refused", "waivable control"])
def test_a_note_names_the_rule_a_refused_entry_names(tmp_path, name, refused):
    files = {".qualityignore.yml": IGNORE.format(waivable=WAIVABLE, name=name), FIXTURE: "a: 1\nb: 2\n"}
    snapshot = snapshot_of(tmp_path, files)
    entries = parse(files[".qualityignore.yml"].encode(), DATA)
    generated = suppressed(DATA, snapshot, list(files), [], (entries, entries))[1]
    expected = [f"{REFUSED}: .qualityignore.yml:3 names {UNWAIVABLE}, which takes no waiver"] if refused else []
    assert finding_notes(generated) == expected


def test_an_ignore_entry_naming_only_unwaivable_rules_is_never_stale():
    entries = parse(f"- rule: {UNWAIVABLE}\n  reason: why\n- rule: {WAIVABLE}\n  reason: why\n".encode(), DATA)
    assert [entry.rule for entry in checked_entries(DATA, entries, {})] == [WAIVABLE]


@pytest.mark.parametrize("content", [b"- rule: \xff\n", b"- rule: a\x00\n"], ids=["invalid UTF-8", "NUL"])
def test_an_unreadable_ignore_file_names_no_waiver(content):
    assert entry_lines(content) == []


def test_only_catalogue_entries_setting_waivable_false_refuse_waivers():
    marked = {entry["id"] for entry in catalogue() if entry.get("waivable") is False}
    assert DATA.unwaivable_ids() == marked
