import time
from pathlib import Path

import pytest

from quality import QualityError
from quality.adapters.textpresence import text_presence
from quality.adapters.valuepinning import value_pinning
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
from quality.waivers import finding_notes, refused_waivers, suppressed
from tests.integration.support import catalogue
from tests.unit.deep.support import bound_of, snapshot_of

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
    return outcome_under(snapshot_of(root, files), files, hits, None)


def outcome_under(snapshot, files: dict, hits: list, added) -> tuple:
    """
    Args:
        snapshot: Snapshot of files.
        files: Path to content.
        hits: Findings to suppress.
        added: As for split_nocheck().

    Returns:
        (rule id, path, line) of each finding left and each generated one,
        sorted.
    """
    entries = parse(files[".qualityignore.yml"].encode(), DATA) if ".qualityignore.yml" in files else []
    folders = folder_entries({"tests": files["tests/.nocheck"].encode()}, DATA) if "tests/.nocheck" in files else []
    kept, generated, _ignored, _nocheck = suppressed(DATA, snapshot, list(files), hits, (entries + folders, entries, added))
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


GAP = "coding.parse-incomplete"
GAP_FILE = "gap.ts"
GAP_LINE = "x( // nocheck: coding.parse-incomplete -- grammar gap\n"


def gap_outcome(root: Path, lines: list, base: list) -> tuple:
    """
    Args:
        root: Folder the snapshot is written to.
        lines: Lines of GAP_FILE holding a finding of GAP.
        base: Lines of GAP_FILE the base side holds; the change adds the rest.

    Returns:
        As outcome_under(), GAP having run on GAP_FILE.
    """
    files = {GAP_FILE: GAP_LINE * 5}
    snapshot = snapshot_of(root, files)
    snapshot.ran[GAP_FILE] = {GAP}
    fresh = {GAP_FILE: set(range(1, 6)) - set(base)}
    return outcome_under(snapshot, files, [hit(GAP, GAP_FILE, line) for line in lines], lambda _gaps: fresh)


@pytest.mark.parametrize(
    ("lines", "base", "left"),
    [
        ([1], [], [1]),
        ([1, 2, 3], [], [1, 2, 3]),
        ([1, 3, 5], [], [1, 3, 5]),
        ([1], [1], []),
        ([1, 2, 3], [1, 2, 3], []),
        ([1, 2, 4], [2], [1, 4]),
    ],
    ids=[
        "one added line",
        "a region of added lines",
        "separate added lines",
        "one base side line",
        "a region of base side lines",
        "base side and added lines",
    ],
)
def test_a_nocheck_of_a_changed_only_rule_waives_only_a_line_the_base_side_holds(tmp_path, lines, base, left):
    found = gap_outcome(tmp_path, lines, base)
    assert [line for rule_id, _, line in found if rule_id == GAP] == left


def test_a_withheld_nocheck_is_no_unused_one_and_an_idle_one_still_is(tmp_path):
    found = gap_outcome(tmp_path, [1], [])
    assert found == sorted([(GAP, GAP_FILE, 1), *((UNUSED, GAP_FILE, line) for line in range(2, 6))])


def test_without_a_change_under_review_every_nocheck_of_a_changed_only_rule_applies(tmp_path):
    found = outcome(tmp_path, {GAP_FILE: GAP_LINE * 5}, [hit(GAP, GAP_FILE, line) for line in (1, 2, 3)])
    assert [item for item in found if item[0] == GAP] == []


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


@pytest.mark.parametrize(
    ("selected", "expected"),
    [([UNWAIVABLE], [(REFUSED, FIXTURE, 1)]), ([WAIVABLE], [])],
    ids=["the named rule selected", "another rule selected"],
)
def test_a_rule_selection_refuses_the_waivers_naming_a_selected_rule(tmp_path, selected, expected):
    snapshot = snapshot_of(tmp_path, {FIXTURE: INLINE.format(name=UNWAIVABLE)})
    found = refused_waivers(DATA.select(selected), snapshot, [FIXTURE])
    assert [(item.rule.id, item.path, item.line) for item in found] == expected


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
    generated = suppressed(DATA, snapshot, list(files), [], (entries, entries, None))[1]
    expected = [f"{REFUSED}: .qualityignore.yml:3 names {UNWAIVABLE}, which takes no waiver"] if refused else []
    assert finding_notes(generated) == expected


def test_an_ignore_entry_naming_only_unwaivable_rules_is_never_stale():
    entries = parse(f"- rule: {UNWAIVABLE}\n  reason: why\n- rule: {WAIVABLE}\n  reason: why\n".encode(), DATA)
    assert [entry.rule for entry in checked_entries(DATA, entries, {}, set())] == [WAIVABLE]


@pytest.mark.parametrize("content", [b"- rule: \xff\n", b"- rule: a\x00\n", b"[" * 3000], ids=["invalid UTF-8", "NUL", "too deep"])
def test_an_unreadable_ignore_file_names_no_waiver(content):
    assert entry_lines(content) == []


JUDGED_TEST = "tests/test_role.py"
JUDGED_HEAD = "import json\nfrom pathlib import Path\n\n\n"
JUDGED = {
    "test.text-presence": (text_presence, "def test_the_role_names_become():\n    assert 'become' in Path('role.yml').read_text()\n"),
    "test.value-pinning": (value_pinning, "def test_the_role_caps_three():\n    assert json.loads(Path('caps.json').read_text())['a'] == 3\n"),
}
JUDGED_WAIVER = "# nocheck: {name} -- the release notes quote this\n"


def judged_outcome(root: Path, rule_id: str, files: dict) -> tuple:
    """
    Args:
        root: Folder the snapshot is written to.
        rule_id: A rule whose builtin judges Python tests.
        files: Path to content, the test module under JUDGED_TEST.

    Returns:
        The findings and refused waivers left after suppression, with the
        def line of the module's test.
    """
    check, _body = JUDGED[rule_id]
    hits = check(bound_of(rule_id, "builtin", {JUDGED_TEST: "python"}), snapshot_of(root, files))
    row = next(index for index, line in enumerate(files[JUDGED_TEST].splitlines(), start=1) if line.startswith("def test_"))
    return outcome(root, files, hits), row


@pytest.mark.parametrize("waived", [True, False], ids=["refused", "waiver removed"])
@pytest.mark.parametrize("rule_id", sorted(JUDGED))
def test_a_def_line_nocheck_of_a_judged_rule_is_refused_and_leaves_the_finding(tmp_path, rule_id, waived):
    waiver = JUDGED_WAIVER.format(name=rule_id) if waived else ""
    found, row = judged_outcome(tmp_path, rule_id, {JUDGED_TEST: JUDGED_HEAD + waiver + JUDGED[rule_id][1]})
    assert found == sorted([(rule_id, JUDGED_TEST, row), *([(REFUSED, JUDGED_TEST, row - 1)] if waived else [])])


@pytest.mark.parametrize("waived", [True, False], ids=["refused", "entry removed"])
@pytest.mark.parametrize("rule_id", sorted(JUDGED))
def test_an_ignore_entry_of_a_judged_rule_is_refused_and_leaves_the_finding(tmp_path, rule_id, waived):
    files = {JUDGED_TEST: JUDGED_HEAD + JUDGED[rule_id][1]}
    if waived:
        files[".qualityignore.yml"] = IGNORE.format(waivable=WAIVABLE, name=rule_id)
    found, row = judged_outcome(tmp_path, rule_id, files)
    assert found == sorted([(rule_id, JUDGED_TEST, row), *([(REFUSED, ".qualityignore.yml", 3)] if waived else [])])


def test_only_catalogue_entries_setting_waivable_false_refuse_waivers():
    marked = {entry["id"] for entry in catalogue() if entry.get("waivable") is False}
    assert DATA.unwaivable_ids() == marked


DECLARATION = ".quality/comments.yml"
SLUG_SPELLING = "directives:\n  - tool: core waivers\n    spellings: ['nocheck:\\s*[a-z0-9-]+(?:,\\s*[a-z0-9-]+)*']\n"
SLUG_FILE = "a.py"


def slug_outcome(root: Path, name: str, declaration: str | None) -> list:
    """
    Args:
        root: Folder the snapshot is written to.
        name: What the nocheck of SLUG_FILE names.
        declaration: Content of the repository's .quality/comments.yml, or
            None for a repository without one.

    Returns:
        (rule id, path, line) of each generated finding on SLUG_FILE.
    """
    files = {SLUG_FILE: f"x = 1  # nocheck: {name} -- reason\n"}
    if declaration is not None:
        files[DECLARATION] = declaration
    return [item for item in outcome(root, files, []) if item[1] == SLUG_FILE]


FLAGGED_SPELLING = "directives:\n  - tool: core waivers\n    spellings: ['(?i)nocheck:\\s*[a-z0-9-]+']\n"
POSITIONAL = "directives:\n  - tool: core waivers\n    spellings: ['nocheck:\\s*[a-z0-9-]+']\n    position: {first: 1, last: 0}\n"
PADDED = "x = 1\n" * 3


def file_outcome(root: Path, source: str, declaration: str) -> list:
    """
    Args:
        root: Folder the snapshot is written to.
        source: Content of SLUG_FILE.
        declaration: Content of the repository's .quality/comments.yml.

    Returns:
        (rule id, path, line) of each generated finding on SLUG_FILE.
    """
    return [item for item in outcome(root, {SLUG_FILE: source, DECLARATION: declaration}, []) if item[1] == SLUG_FILE]


def test_a_declared_spelling_with_a_global_flag_composes_and_exempts_case_insensitively(tmp_path):
    source = "x = 1  # nocheck: SKIP-GROUP -- reason\n"
    assert file_outcome(tmp_path / "flagged", source, FLAGGED_SPELLING) == []
    assert file_outcome(tmp_path / "plain", source, SLUG_SPELLING) == [(UNUSED, SLUG_FILE, 1)]


def test_a_positional_directive_inside_its_window_is_no_unused_nocheck(tmp_path):
    assert file_outcome(tmp_path, f"# nocheck: skip-group -- reason\n{PADDED}", POSITIONAL) == []


def test_a_positional_directive_outside_its_window_is_an_unused_nocheck(tmp_path):
    assert file_outcome(tmp_path, f"{PADDED}# nocheck: skip-group -- reason\n", POSITIONAL) == [(UNUSED, SLUG_FILE, 4)]


def test_a_group_limited_to_another_language_does_not_exempt_the_file(tmp_path):
    source = "x = 1  # nocheck: skip-group -- reason\n"
    assert file_outcome(tmp_path / "rust", source, SLUG_SPELLING + "    languages: [rust]\n") == [(UNUSED, SLUG_FILE, 1)]
    assert file_outcome(tmp_path / "python", source, SLUG_SPELLING + "    languages: [python]\n") == []


def test_an_unknown_language_in_a_declaration_is_refused_without_the_ast_grep_rules_running(tmp_path):
    with pytest.raises(QualityError, match="directives\\[0\\] languages"):
        file_outcome(tmp_path, "x = 1\n", SLUG_SPELLING + "    languages: [cobol]\n")


def test_a_backtracking_spelling_is_matched_in_linear_time(tmp_path):
    spelling = "directives:\n  - tool: core waivers\n    spellings: ['(a+)+b']\n"
    source = f"x = 1  # {'a' * 60}c\ny = 2  # nocheck: skip-group -- reason\n"
    started = time.monotonic()
    found = file_outcome(tmp_path, source, spelling)
    assert time.monotonic() - started < 10
    assert found == [(UNUSED, SLUG_FILE, 2)]


def test_a_spelling_without_a_linear_match_is_refused(tmp_path):
    with pytest.raises(QualityError, match="without a linear-time match"):
        file_outcome(tmp_path, "x = 1\n", "directives:\n  - tool: core waivers\n    spellings: ['(a)\\1']\n")


def test_a_declared_slug_is_no_unused_nocheck_and_no_refused_waiver(tmp_path):
    assert slug_outcome(tmp_path, "skip-group", SLUG_SPELLING) == []


def test_a_declared_spelling_that_matches_a_refused_rule_id_stays_a_refused_waiver(tmp_path):
    broad = SLUG_SPELLING.replace("a-z0-9-", "a-z.-")
    assert slug_outcome(tmp_path, UNWAIVABLE, broad) == [(REFUSED, SLUG_FILE, 1)]


def test_the_same_slug_without_the_declaration_is_an_unused_nocheck(tmp_path):
    assert slug_outcome(tmp_path, "skip-group", None) == [(UNUSED, SLUG_FILE, 1)]


def test_an_undeclared_misspelled_rule_name_is_still_unused_beside_a_declaration(tmp_path):
    assert slug_outcome(tmp_path, "clean.comentt", SLUG_SPELLING) == [(UNUSED, SLUG_FILE, 1)]


def test_a_declared_spelling_never_exempts_a_refused_rule_it_cannot_match(tmp_path):
    assert slug_outcome(tmp_path, UNWAIVABLE, SLUG_SPELLING) == [(REFUSED, SLUG_FILE, 1)]
