from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from quality import QualityError
from quality.gate import (
    Hit,
    baseline_of,
    fingerprint,
    merge_baselines,
    metric_hit,
    new_hits,
    normalise_message,
)
from quality.modes import added_lines
from quality.patch import parse_added_lines
from quality.ruledata import Rule
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns


def make_rule(rule_id: str, metric: dict | None) -> Rule:
    return Rule(rule_id, "low", "summary", {}, False, metric, False, False, False, None, None, False, None, None, None, False, False, None)


PLAIN = make_rule("coding.fixture", None)
METRIC = make_rule("clean.fixture", {"limit": 10})


def plain_hit(path: str, source: str, message: str) -> Hit:
    return Hit(PLAIN, path, 1, message, source, None, "", None, False, frozenset(), ())


@dataclass(frozen=True)
class Case:
    head: list
    base: list
    renames: dict


def judge(case: Case) -> list:
    return new_hits(case.head, merge_baselines([baseline_of(case.base, case.renames)]), {})


def test_fingerprint_is_rule_and_source_without_path():
    first = plain_hit("a.py", "foo(a,b)", "m")
    second = plain_hit("b/c.py", "foo(a,b)", "other")
    assert fingerprint(first) == fingerprint(second)


def test_normalise_message_replaces_digits_and_paths():
    assert normalise_message("File `pkg/sub/mod.py` line 12") == "File `<path>` line 0"
    assert normalise_message("/srv/x/head/a.py:3") == "<path>"
    assert normalise_message("Undefined name `foo`") == "Undefined name `foo`"
    assert normalise_message("a 'b/c'd \"/\" e/f`g") == "a '<path>'d \"<path>\" <path>`g"


def test_normalise_message_reads_a_long_word_in_linear_time():
    found = slowdowns(normalise_message, 4000, lambda size: "a" * size)
    assert found[-1] < SLOWDOWN_LIMIT, found


def test_gate_requires_every_count_to_rise():
    moved = plain_hit("b.py", "foo(1)", "m")
    assert judge(Case([moved], [plain_hit("a.py", "foo(1)", "m")], {})) == []
    reflowed = plain_hit("a.py", "foo(", "m")
    assert judge(Case([reflowed], [plain_hit("a.py", "foo(1)", "m")], {})) == []
    swapped = plain_hit("a.py", "bar(1)", "n")
    assert judge(Case([swapped], [plain_hit("a.py", "foo(1)", "m")], {})) == [swapped]


def test_gate_counts_identical_lines_as_a_multiset():
    copies = [plain_hit("a.py", "foo(1)", "m") for _ in range(3)]
    assert len(judge(Case(copies, [plain_hit("a.py", "foo(1)", "m")], {}))) == 2


def test_gate_maps_renames_for_the_per_file_count():
    reflowed = plain_hit("new.py", "foo(", "m")
    legacy = plain_hit("old.py", "foo(1)", "m")
    assert judge(Case([reflowed], [legacy], {"old.py": "new.py"})) == []
    assert judge(Case([reflowed], [legacy], {})) == [reflowed]


def test_merge_takes_the_maximum_of_both_parents():
    one = baseline_of([plain_hit("a.py", "x", "m")], {})
    two = baseline_of([plain_hit("b.py", "y", "n")], {})
    head = [plain_hit("a.py", "x", "m"), plain_hit("b.py", "y", "n")]
    assert new_hits(head, merge_baselines([one, two]), {}) == []
    assert new_hits(head, merge_baselines([one]), {}) == [head[1]]


def line_hit(path: str, line: int, source: str) -> Hit:
    return Hit(PLAIN, path, line, "m", source, None, "", None, False, frozenset(), ())


def gate_of(base: list, head: list, added: dict) -> list:
    return new_hits(head, merge_baselines([baseline_of(base, {})]), added)


def test_gate_reports_as_many_findings_as_the_rises_allow():
    legacy = line_hit("a.py", 9, "# shared")
    fresh = line_hit("a.py", 1, "# fresh")
    copy = line_hit("0.py", 1, "# shared")
    for added in ({}, {"a.py": {1}, "0.py": {1}}):
        assert gate_of([line_hit("a.py", 8, "# shared")], [legacy, fresh, copy], added) == [fresh, copy]
    moved, other, elsewhere = line_hit("x.py", 10, "s1"), line_hit("x.py", 5, "s2"), line_hit("y.py", 1, "s1")
    for added in ({}, {"x.py": {5, 10}}):
        assert gate_of([line_hit("x.py", 20, "s1")], [moved, other, elsewhere], added) == [elsewhere, other]


def test_gate_hands_a_rise_to_the_added_line_first():
    legacy = line_hit("a.py", 10, "# shared")
    fresh = line_hit("a.py", 1, "# shared")
    base = [line_hit("a.py", 9, "# shared")]
    assert gate_of(base, [legacy, fresh], {"a.py": {1}}) == [fresh]
    assert gate_of(base, [legacy, fresh], {}) == [legacy]


def test_gate_prefers_the_added_line_across_classes():
    base = [line_hit("z.py", 5, "# old"), line_hit("a.py", 9, "# shared")]
    edited, legacy, fresh = line_hit("z.py", 5, "# shared"), line_hit("a.py", 9, "# shared"), line_hit("a.py", 1, "# fresh")
    assert gate_of(base, [edited, legacy, fresh], {"z.py": {5}, "a.py": {1}}) == [fresh]
    assert gate_of(base, [edited, legacy, fresh], {}) == [fresh]
    first, second = line_hit("b.py", 1, "# one"), line_hit("b.py", 9, "# two")
    assert gate_of([line_hit("b.py", 3, "# old")], [first, second], {"b.py": {1}}) == [first]
    assert gate_of([line_hit("b.py", 3, "# old")], [first, second], {"b.py": {9}}) == [second]


def test_gate_never_reports_a_line_its_file_holds_as_often_as_the_base():
    base = [line_hit("f.py", 5, "# foo"), line_hit("g.py", 1, "# bar"), line_hit("g.py", 2, "# gone")]
    legacy, moved = line_hit("f.py", 6, "# foo"), line_hit("f.py", 1, "# bar")
    head = [legacy, moved, line_hit("g.py", 1, "# foo"), line_hit("g.py", 2, "# gone")]
    for added in ({}, {"f.py": {1}, "g.py": {1}}):
        assert gate_of(base, head, added) == []


def test_gate_reports_a_new_message_on_an_unchanged_line():
    swapped = plain_hit("f.py", "foo(a,b)", "Undefined name b")
    base = [plain_hit("f.py", "foo(a,b)", "Undefined name a"), plain_hit("g.py", "bar(a)", "Undefined name a")]
    head = [swapped, plain_hit("g.py", "foo(a,b)", "Undefined name a")]
    assert judge(Case(head, base, {})) == [swapped]


def test_gate_fills_added_lines_before_the_rest_of_a_class():
    base = [Hit(PLAIN, "c.py", 3, "n", "s1", None, "", None, False, frozenset(), ())]
    copy, legacy, other = line_hit("c.py", 2, "s1"), line_hit("c.py", 5, "s1"), line_hit("a.py", 5, "s1")
    assert gate_of(base, [copy, legacy, other], {"c.py": {2}, "a.py": {5}}) == [copy, other]


def test_gate_drops_a_changed_lines_finding_on_a_line_the_change_leaves():
    rule = Rule("ux.fixture", "low", "summary", {}, False, None, False, False, False, None, None, True, None, None, None, False, True, None)
    untouched = Hit(rule, "a.css", 2, "m", "color: #fff;", None, "", None, False, frozenset(), ())
    edited = Hit(rule, "a.css", 7, "m", "color: #000;", None, "", None, False, frozenset(), ())
    assert new_hits([untouched, edited], merge_baselines([baseline_of([], {})]), {"a.css": {7}}) == [edited]
    assert new_hits([untouched, edited], merge_baselines([baseline_of([], {})]), {}) == []


def test_gate_keeps_a_changed_lines_finding_whose_range_the_change_enters():
    rule = Rule("ux.fixture", "low", "summary", {}, False, None, False, False, False, None, None, True, None, None, None, False, True, None)
    ranged = Hit(rule, "a.py", 2, "m", "with a:", None, "", None, False, frozenset(), (), side=("a.py", 2, 4))
    for line, kept in ((1, []), (2, [ranged]), (4, [ranged]), (5, [])):
        assert gate_of([], [ranged], {"a.py": {line}}) == kept


def test_gate_keeps_a_changed_only_finding_on_a_line_the_change_leaves():
    rule = Rule("coding.fixture-gap", "high", "summary", {}, False, None, False, False, False, None, None, True, None, None, None, False, False, None)
    gap = Hit(rule, "a.css", 1, "m", "svg .a { fill: url(#hatch); }", None, "", None, False, frozenset(), ())
    assert new_hits([gap], merge_baselines([baseline_of([], {})]), {"a.css": {3}}) == [gap]


CLONES = make_rule("clean.clones", None)


def pair_hits(first: tuple, second: tuple) -> list:
    group = (first, second)
    return [Hit(CLONES, path, start, "python", f"{path}:{start}", None, "", None, False, frozenset(), group) for path, start, _end in group]


def test_gate_reports_a_pair_only_when_the_range_adds_a_line_of_either_half():
    old = pair_hits(("a.py", 10, 20), ("b.py", 30, 40))
    assert gate_of([], old, {}) == []
    assert gate_of([], old, {"a.py": {5, 21}, "c.py": {10}}) == []
    assert gate_of([], old, {"b.py": {40}}) == old[::-1]


def test_gate_gives_a_rise_to_the_new_pair_of_a_reused_half():
    legacy = pair_hits(("a.py", 10, 20), ("b.py", 30, 40))
    fresh = pair_hits(("c.py", 1, 11), ("a.py", 10, 20))
    found = gate_of(legacy, [*legacy, *fresh], {"c.py": set(range(1, 12))})
    assert found == [fresh[0], fresh[1]]
    assert all(hit.group == fresh[0].group for hit in found)


def test_metric_compare_growth_new_and_legacy():
    legacy = metric_hit(METRIC, "a.py", 1, 31, "f")
    grown = metric_hit(METRIC, "a.py", 1, 201, "f")
    assert judge(Case([grown], [legacy], {})) == [grown]
    assert judge(Case([legacy], [grown], {})) == []
    same = metric_hit(METRIC, "a.py", 9, 31, "f")
    assert judge(Case([same], [legacy], {})) == []
    fresh = metric_hit(METRIC, "a.py", 1, 11, "g")
    assert judge(Case([fresh], [legacy], {})) == [fresh]


def test_metric_compare_follows_renames_and_repeated_names():
    legacy = metric_hit(METRIC, "old.py", 1, 31, "f")
    moved = metric_hit(METRIC, "new.py", 1, 31, "f")
    assert judge(Case([moved], [legacy], {"old.py": "new.py"})) == []
    twice = [metric_hit(METRIC, "a.py", 1, 31, "f"), metric_hit(METRIC, "a.py", 9, 20, "f")]
    known = [metric_hit(METRIC, "a.py", 1, 31, "f")]
    assert judge(Case(twice, known, {})) == [twice[1]]


PATCH = b"\n".join(
    [
        b"diff --git a/a.py b/a.py",
        b"--- a/a.py",
        b"+++ b/a.py",
        b"@@ -3 +3,2 @@",
        b"--- a/lost.py",
        b"+++ b/lost.py",
        b"+kept",
        b"@@ -9,0 +11 @@",
        b"+tail",
        b"\\ No newline at end of file",
        b"diff --git a/my file.py b/my file.py",
        b"new file mode 100644",
        b"--- /dev/null",
        b"+++ b/my file.py\t",
        b"@@ -0,0 +1,2 @@",
        b"+one",
        b"+two",
        b'diff --git "a/t\\303\\244.py" "b/t\\303\\244.py"',
        b'--- "a/t\\303\\244.py"',
        b'+++ "b/t\\303\\244.py"',
        b"@@ -1 +1 @@",
        b"-x",
        b"+y",
        b"diff --git a/gone.py b/gone.py",
        b"deleted file mode 100644",
        b"--- a/gone.py",
        b"+++ /dev/null",
        b"@@ -1,2 +0,0 @@",
        b"-a",
        b"-b",
        b"",
    ]
)


def test_added_lines_read_hunk_content_as_content():
    assert parse_added_lines(PATCH) == {"a.py": {3, 4, 11}, "my file.py": {1, 2}, "tä.py": {1}}


QUOTED_PATCH = b"\n".join(
    [
        b'diff --git "a/q\\"x\\\\y.py" "b/q\\"x\\\\y.py"',
        b"new file mode 100644",
        b"--- /dev/null",
        b'+++ "b/q\\"x\\\\y.py"',
        b"@@ -0,0 +1 @@",
        b"+z",
        b"",
    ]
)


def test_added_lines_unquote_every_escape_git_writes():
    assert parse_added_lines(QUOTED_PATCH) == {'q"x\\y.py': {1}}


@pytest.mark.parametrize("header", [b'+++ "b/open', b'+++ "b/\\q"', b'+++ "b/\\777"'], ids=["unterminated", "unknown escape", "octal past a byte"])
def test_added_lines_refuse_a_quoted_name_git_does_not_write(header):
    with pytest.raises(QualityError):
        parse_added_lines(b"--- /dev/null\n" + header + b"\n")


def omitting_plan(changes: list):
    return SimpleNamespace(changes=changes, added=lambda _paths: {})


def change(status: str, path: str, old_path: str, old_oid: str):
    return SimpleNamespace(status=status, path=path, old_path=old_path, oid="1" * 40, old_oid=old_oid)


SESSION = SimpleNamespace(data=SimpleNamespace(limit=lambda _name: 1000000))


def test_gate_keeps_a_new_pair_whose_new_half_the_patch_omits():
    fresh = pair_hits(("köpie.py", 1, 11), ("a.py", 10, 20))
    plan = omitting_plan([change("added", "köpie.py", "", "0" * 40)])
    assert gate_of([], fresh, added_lines(SESSION, plan, fresh)) == fresh


def test_gate_still_drops_an_old_pair_of_an_unaltered_rename():
    old = pair_hits(("moved.py", 1, 11), ("a.py", 10, 20))
    plan = omitting_plan([change("renamed", "moved.py", "was.py", "1" * 40)])
    assert gate_of([], old, added_lines(SESSION, plan, old)) == []
