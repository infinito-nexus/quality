import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from quality import QualityError, printable
from quality.adapters.base import capped, chunked, chunked_groups
from quality.cli import main
from quality.report import (
    Legal,
    Outcome,
    architecture_of,
    exit_code,
    legal_of,
    public_finding,
    render_json,
    render_text,
)
from quality.snapshot import safe_path


def outcome(findings: list, incomplete: list) -> Outcome:
    return Outcome(findings, [], [], [], [], incomplete, [], None, None, None, None)


def test_clean_exits_0():
    assert exit_code(outcome([], [])) == 0


def test_findings_exit_1_even_when_incomplete():
    assert exit_code(outcome([object()], [])) == 1
    assert exit_code(outcome([object()], ["security.secret"])) == 1


def test_incomplete_without_findings_exits_2():
    assert exit_code(outcome([], ["security.secret"])) == 2


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["check"],
        ["check", "--staged", "--all"],
        ["check", "--bas", "main"],
        ["unknown"],
    ],
)
def test_usage_errors_exit_2(argv: list):
    with pytest.raises(SystemExit) as caught:
        main(argv)
    assert caught.value.code == 2


def test_internal_error_prints_only_its_type(monkeypatch, capsys):
    def explode(_options):
        raise RuntimeError("QUALITYREDACTCANARY")

    monkeypatch.setattr("quality.modes.check", explode)
    assert main(["check", "--all"]) == 2
    captured = capsys.readouterr()
    assert "QUALITYREDACTCANARY" not in captured.out + captured.err
    assert "RuntimeError" in captured.err


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        ("plain ü.py: text", "plain ü.py: text"),
        ("a\nb", "a\\nb"),
        ("\x1b[31m", "\\x1b[31m"),
        ("\x9b", "\\x9b"),
        (chr(0x2028), "\\u2028"),
        ("\udc80", "\\udc80"),
    ],
)
def test_printable_escapes_only_what_a_terminal_would_act_on(raw: str, shown: str):
    assert printable(raw) == shown


def test_version_exits_0(capsys):
    with pytest.raises(SystemExit) as caught:
        main(["--version"])
    assert caught.value.code == 0
    assert capsys.readouterr().out.startswith("quality ")


@pytest.mark.parametrize(
    "path",
    ["/abs.py", "../up.py", "a/../b.py", ".git/config", "a/.GIT/config", "a//b.py", "./a.py", "-"],
)
def test_safe_path_rejects(path: str):
    with pytest.raises(QualityError):
        safe_path(path)


def test_safe_path_accepts_plain_paths():
    assert safe_path("a/b.py") == "a/b.py"
    assert safe_path(".github/workflows/x.yml") == ".github/workflows/x.yml"
    assert safe_path("ü.py") == "ü.py"


def test_chunked_respects_the_budget_and_keeps_every_file():
    files = ["aa", "bb", "cc", "dd"]
    assert chunked(files, 6) == [["aa", "bb"], ["cc", "dd"]]
    assert chunked(files, 1) == [["aa"], ["bb"], ["cc"], ["dd"]]
    assert chunked([], 6) == []
    assert chunked_groups([["aa"], ["bb", "cc"], ["dd"]], 6) == [["aa"], ["bb", "cc"], ["dd"]]


def test_capped_splits_each_chunk_into_runs_of_the_file_cap():
    assert capped([["a", "b", "c", "d", "e"], ["f"]], 2) == [["a", "b"], ["c", "d"], ["e"], ["f"]]
    assert capped([["a", "b", "c"]], None) == [["a", "b", "c"]]


@pytest.mark.parametrize("size", [0, -1, 2.5, True, "25"])
def test_capped_refuses_a_file_cap_that_is_no_whole_number_above_zero(size):
    with pytest.raises(QualityError, match="files_per_command"):
        capped([["a"]], size)


def test_public_finding_holds_only_the_allowed_fields():
    class FakeRule:
        id = "coding.x"
        severity = "low"
        summary = "summary"
        lens = "SRP"

    class FakeHit:
        rule = FakeRule()
        path = "a.py"
        line = 1
        value = None
        commit = None
        message = "CANARY"
        source = "CANARY"
        entity = "CANARY"
        group = ()

    finding = public_finding(FakeHit())
    assert set(finding) == {"rule", "path", "line", "severity", "summary", "value", "commit", "lens"}
    assert finding["lens"] == "SRP"
    assert "CANARY" not in str(finding)


def clone_side(side: tuple, group: tuple, line: int | None) -> SimpleNamespace:
    rule = SimpleNamespace(id="clean.clones", severity="medium", summary="Duplicated code block", lens="DRY")
    return SimpleNamespace(rule=rule, path=side[0], line=line, value=None, commit=None, message="CANARY", group=group, side=side)


@pytest.mark.parametrize(
    ("side", "line", "related"),
    [
        (("a.py", 3, 7), 3, [{"path": "b.py", "start": 10, "end": 14}]),
        (("b.py", 10, 14), 10, [{"path": "a.py", "start": 3, "end": 7}]),
        (("a.py", 3, 7), None, [{"path": "b.py", "start": 10, "end": 14}]),
    ],
    ids=["first-side", "second-side", "file-level-rule"],
)
def test_a_clone_finding_names_only_the_other_side(side: tuple, line: int | None, related: list):
    finding = public_finding(clone_side(side, (("a.py", 3, 7), ("b.py", 10, 14)), line))
    assert finding["related"] == related
    assert "CANARY" not in str(finding)


def test_a_clone_inside_one_file_names_its_other_range():
    finding = public_finding(clone_side(("a.py", 20, 24), (("a.py", 3, 7), ("a.py", 20, 24)), 20))
    assert finding["related"] == [{"path": "a.py", "start": 3, "end": 7}]


def test_text_and_json_name_the_related_side():
    hit = clone_side(("a.py", 3, 7), (("a.py", 3, 7), ("b.py", 10, 14)), 3)
    text = render_text(outcome([hit], []))
    assert text.splitlines()[0].endswith("(related b.py:10-14)")
    assert json.loads(render_json(outcome([hit], [])))["findings"][0]["related"] == [{"path": "b.py", "start": 10, "end": 14}]


def weighed(architecture: int | None, group: tuple) -> SimpleNamespace:
    return SimpleNamespace(rule=SimpleNamespace(id="clean.clones", architecture=architecture), group=group)


def test_architecture_subtracts_each_weight_and_stops_at_zero():
    assert architecture_of([]) == 100
    assert architecture_of([weighed(None, ())]) == 100
    assert architecture_of([weighed(10, ()), weighed(None, ()), weighed(25, ())]) == 65
    assert architecture_of([weighed(25, ())] * 5) == 0


def test_architecture_weighs_the_fragments_of_one_clone_once():
    pair = (("a.js", 1), ("b.js", 1))
    assert architecture_of([weighed(10, ()), weighed(10, ())]) == 80
    assert architecture_of([weighed(10, pair), weighed(10, pair)]) == 90
    assert architecture_of([weighed(10, pair), weighed(10, pair[::-1])]) == 80


def legal_hit(weight: int | None, severity: str) -> SimpleNamespace:
    return SimpleNamespace(rule=SimpleNamespace(legal=weight, severity=severity))


def test_legal_subtracts_each_weight_counts_blockers_and_stops_at_zero():
    blocker, finding = legal_hit(50, "critical"), legal_hit(25, "medium")
    assert legal_of([], []) == Legal(100, 0, 0)
    assert legal_of([legal_hit(None, "critical")], [object()]) == Legal(100, 0, 1)
    assert legal_of([finding], []) == Legal(75, 0, 0)
    assert legal_of([blocker, finding, legal_hit(None, "high")], []) == Legal(25, 1, 0)
    assert legal_of([blocker] * 3, [object(), object()]) == Legal(0, 3, 2)


def test_report_carries_the_legal_keys_and_null_without_a_score():
    scored = json.loads(render_json(replace(outcome([], []), legal=Legal(75, 0, 1))))
    assert (scored["legal"], scored["legal_blockers"], scored["legal_unchecked"]) == (75, 0, 1)
    whole = json.loads(render_json(outcome([], [])))
    assert (whole["legal"], whole["legal_blockers"], whole["legal_unchecked"]) == (None, None, None)


def text_finding(rule_id: str, lens: str | None, line: int) -> SimpleNamespace:
    rule = SimpleNamespace(id=rule_id, severity="medium", summary="summary", lens=lens)
    return SimpleNamespace(rule=rule, path="a.py", line=line, value=None, commit=None, group=())


def scored(findings: list, architecture: int | None) -> list:
    interface = None if architecture is None else frozenset()
    return render_text(Outcome(findings, [], [], [], [], [], [], architecture, None, None, interface)).splitlines()


def test_text_report_prints_the_architecture_score_and_each_lens_only_in_diff_modes():
    hits = [text_finding("clean.complexity", "SRP", 3), text_finding("coding.unused-import", None, 1)]
    listed = ["a.py:1: coding.unused-import [medium] summary", "a.py:3: clean.complexity [medium] summary (lens SRP)"]
    assert scored(hits, 90) == [*listed, "architecture: 90", "ux: –", "quality: 2 finding(s)"]
    assert scored(hits, None) == [*listed, "quality: 2 finding(s)"]
    assert scored([], 100) == ["architecture: 100", "ux: –", "quality: 0 finding(s)"]
