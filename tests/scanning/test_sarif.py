import gzip
import hashlib
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from quality import QualityError
from quality.adapters import Collector
from quality.cli import main
from quality.gate import Hit
from quality.ignorefile import parse
from quality.report import Outcome
from quality.ruledata import BUILTIN, UNUSED_NOCHECK, load, locate
from quality.sarif import (
    AUDIT_TOOL,
    SOURCE_ROOT,
    WORK_TREE_RUN,
    audit_run,
    category,
    document_of,
    encoded_document,
    level_of,
    save,
    tool_runs,
    upload,
)
from quality.snapshot import Snapshot
from quality.waivers import suppressed
from tests.scanning.support import assert_valid

RULES = Path(__file__).resolve().parents[2] / "rules"
DATA = load(locate(str(RULES)))
LIMITS = DATA.limits
SOFT = "coding.unused-import"
TREE = "3f412e19"


def rule_named(rule_id: str):
    return next(rule for rule in DATA.rules if rule.id == rule_id)


def hit(rule_id: str, path: str, line: int | None, tool: str) -> Hit:
    return Hit(rule_named(rule_id), path, line, "", "", None, "", None, False, frozenset(), (), tool)


def outcome(findings: list, ran: tuple) -> Outcome:
    return Outcome(findings, [], [], [], [], [], [], None, None, None, None, ran)


def snapshot_of(root: Path, files: dict) -> Snapshot:
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8")
    return Snapshot(root, dict.fromkeys(files), [], set(), DATA.kinds, set(), {}, None, {})


def driver_names(runs: list) -> list:
    return [run["tool"]["driver"]["name"] for run in runs]


def test_every_tool_that_ran_gets_its_own_run_named_by_its_tools_yml_key():
    findings = [hit(SOFT, "a.py", 3, "ruff"), hit(SOFT, "b.py", 1, "ruff"), hit("clean.folder-items", "pkg", None, "")]
    runs = tool_runs(outcome(findings, ("gitleaks", "ruff")))
    assert driver_names(runs) == [BUILTIN, "gitleaks", "ruff"]
    assert [run["automationDetails"]["id"] for run in runs] == [category(BUILTIN), "quality/gitleaks/", "quality/ruff/"]
    assert [len(run["results"]) for run in runs] == [1, 0, 2]
    assert {name for name in driver_names(runs) if name != BUILTIN} <= DATA.tools.keys()
    assert_valid(document_of(runs))


def test_a_result_carries_rule_id_level_and_a_repository_relative_line():
    runs = tool_runs(outcome([hit(SOFT, "src/my file.py", 7, "ruff")], ("ruff",)))
    result = runs[-1]["results"][0]
    assert result["ruleId"] == SOFT
    assert result["level"] == level_of(rule_named(SOFT).severity)
    location = result["locations"][0]["physicalLocation"]
    assert location["artifactLocation"]["uri"] == "src/my%20file.py"
    assert location["region"] == {"startLine": 7}
    assert [rule["id"] for rule in runs[-1]["tool"]["driver"]["rules"]] == [SOFT]


def test_a_clone_result_carries_its_other_side_as_a_related_location():
    clone = replace(hit("clean.clones", "a.py", 3, "jscpd"), group=(("a.py", 3, 7), ("src/b c.py", 10, 14)), side=("a.py", 3, 7))
    runs = tool_runs(outcome([clone, hit(SOFT, "a.py", 1, "ruff")], ("jscpd", "ruff")))
    by_rule = {result["ruleId"]: result for run in runs for result in run["results"]}
    region = {"startLine": 10, "endLine": 14}
    artifact = {"uri": "src/b%20c.py", "uriBaseId": SOURCE_ROOT}
    assert by_rule["clean.clones"]["relatedLocations"] == [{"id": 0, "physicalLocation": {"artifactLocation": artifact, "region": region}}]
    assert "relatedLocations" not in by_rule[SOFT]
    assert_valid(document_of(runs))


def test_a_file_level_finding_points_at_its_first_line():
    runs = tool_runs(outcome([hit("clean.folder-items", "pkg", None, "")], ()))
    assert runs[0]["results"][0]["locations"][0]["physicalLocation"]["region"] == {"startLine": 1}


@pytest.mark.parametrize(
    ("severity", "level"),
    [("critical", "error"), ("high", "error"), ("medium", "warning"), ("low", "note")],
)
def test_severity_maps_to_a_sarif_level(severity: str, level: str):
    assert level_of(severity) == level


def test_an_unknown_severity_is_refused():
    with pytest.raises(QualityError, match="no SARIF level"):
        level_of("warning")


def test_an_unused_nocheck_an_ignore_entry_waives_is_not_reported_and_counts_the_entry_as_applied(tmp_path):
    snapshot = snapshot_of(tmp_path, {"a.py": f"x = 1  # nocheck: {SOFT} -- kept for the fixture\n"})
    snapshot.ran["a.py"] = {SOFT}
    unused = DATA.runner_rule(UNUSED_NOCHECK).id
    entries = parse(f"- rule: {unused}\n  paths: [a.py]\n  reason: generated file\n".encode(), DATA)
    _kept, reported, applied, _nocheck = suppressed(DATA, snapshot, ["a.py"], [], (entries, entries, None))
    assert reported == []
    assert [(entry.rule, entry.reason) for entry in applied] == [(unused, "generated file")]


def everything(_rule) -> bool:
    return True


def test_only_the_tools_that_ran_on_a_file_without_failing_count_as_ran(tmp_path):
    snapshot = snapshot_of(tmp_path, {"a.py": "x = 1\n"})
    collector = Collector(DATA, SimpleNamespace(resources={"threads": 1, "memory_share": 0.5}))
    bound = {tool for tool, _bound in collector.bound_tools(snapshot, ["a.py"], everything)}
    failing = min(bound - {BUILTIN})

    def run_tool(tool: str, _bound: list, _snapshot) -> list:
        if tool == failing:
            raise QualityError(f"{tool} failed")
        return []

    collector.run_tool = run_tool
    collector.collect(snapshot, ["a.py"], everything, True)
    assert snapshot.tools == bound - {failing}
    assert DATA.bindings().keys() - bound
    assert driver_names(tool_runs(outcome([], tuple(sorted(snapshot.tools))))) == sorted(snapshot.tools | {BUILTIN})


def test_more_runs_than_github_accepts_name_the_limit():
    runs = tool_runs(outcome([], tuple(f"tool-{index}" for index in range(LIMITS["sarif_max_runs"]))))
    with pytest.raises(QualityError, match="sarif_max_runs"):
        encoded_document(runs, LIMITS)


def test_more_results_in_one_run_than_github_accepts_name_the_limit():
    findings = [hit(SOFT, "a.py", line, "ruff") for line in range(1, 4)]
    with pytest.raises(QualityError, match="sarif_max_results"):
        encoded_document(tool_runs(outcome(findings, ("ruff",))), {**LIMITS, "sarif_max_results": 2})


def test_a_file_over_the_gzip_limit_names_the_limit():
    runs = tool_runs(outcome([hit(SOFT, "a.py", 1, "ruff")], ("ruff",)))
    with pytest.raises(QualityError, match="sarif_max_gzip_bytes"):
        encoded_document(runs, {**LIMITS, "sarif_max_gzip_bytes": 64})


def test_two_runs_of_one_tool_and_category_are_refused():
    runs = tool_runs(outcome([], ("ruff",)))
    with pytest.raises(QualityError, match="share tool ruff"):
        encoded_document([*runs, runs[-1]], LIMITS)


def test_a_document_within_the_limits_is_gzip_sized_and_valid():
    encoded = encoded_document(tool_runs(outcome([hit(SOFT, "a.py", 1, "ruff")], ("ruff",))), LIMITS)
    assert len(gzip.compress(encoded)) <= LIMITS["sarif_max_gzip_bytes"]
    assert_valid(json.loads(encoded))


@pytest.mark.parametrize("mode", [["--staged"], ["--base", "main"]])
def test_sarif_refuses_the_differential_modes(mode: list, tmp_path, capsys):
    assert main(["check", *mode, "--sarif", str(tmp_path / "out.sarif")]) == 2
    assert "--sarif needs --all" in capsys.readouterr().err
    assert not (tmp_path / "out.sarif").exists()


def test_sarif_refuses_a_rule_filter(tmp_path, capsys):
    assert main(["check", "--all", "--rule", SOFT, "--sarif", str(tmp_path / "out.sarif")]) == 2
    assert "--sarif refuses --rule" in capsys.readouterr().err
    assert not (tmp_path / "out.sarif").exists()


def test_an_unwritable_sarif_destination_is_a_quality_error(tmp_path):
    target = tmp_path / "missing" / "out.sarif"
    with pytest.raises(QualityError, match=r"out\.sarif could not be written \(.+\)"):
        save(upload(outcome([], ("ruff",)), None, str(RULES)), str(target))
    assert not target.exists()


def test_audit_needs_sarif(tmp_path, capsys):
    assert main(["check", "--all", "--audit", str(tmp_path)]) == 2
    assert "--audit needs --sarif" in capsys.readouterr().err


def place(path: str, line: int) -> dict:
    return {"file": path, "line": line, "description": "here"}


def audit_finding(verdict: str, severity: str, fingerprint: str) -> dict:
    sink = {**place("src/app.py", 9), "kind": "sink", "scope": "handler"}
    entry = {**place("src/app.py", 4), "kind": "entrypoint", "scope": "handler"}
    return {
        "verdict": verdict,
        "fingerprint": fingerprint,
        "title": f"{verdict} finding",
        "trace": [entry, sink],
        "evidence": [place("src/app.py", 9)],
        "severity": {"overall_severity": severity},
    }


def digests(folder: Path) -> dict[str, str]:
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in folder.iterdir()}


def audit_folder(tmp_path: Path, findings: list | dict) -> Path:
    folder = tmp_path / f"run-{TREE}"
    folder.mkdir()
    (folder / "findings.json").write_text(json.dumps(findings), encoding="utf-8")
    (folder / "audit-binding.json").write_text(json.dumps({"range": "v1.2.0..HEAD"}), encoding="utf-8")
    attestation = {"tree": TREE, "range": "v1.2.0..HEAD", "verdict": "blocked", "profile": "quick", "sha256": digests(folder)}
    (tmp_path / f"attestation-{TREE}.json").write_text(json.dumps(attestation), encoding="utf-8")
    return folder


def test_a_run_left_by_another_range_never_lends_its_findings_to_a_newer_attestation(tmp_path):
    folder = audit_folder(tmp_path, [audit_finding("confirmed", "high", "a:1")])
    skipped = {"tree": TREE, "range": "a1b2c3..HEAD", "verdict": "skipped: docs-only", "profile": "quick"}
    (tmp_path / f"attestation-{TREE}.json").write_text(json.dumps(skipped), encoding="utf-8")
    with pytest.raises(QualityError, match="another request than its attestation"):
        audit_run(folder)


def test_a_run_without_its_binding_is_refused(tmp_path):
    folder = audit_folder(tmp_path, [])
    (folder / "audit-binding.json").unlink()
    with pytest.raises(QualityError, match="no attested audit run"):
        audit_run(folder)


def test_an_audit_run_converts_to_its_own_run_with_the_attestation_in_properties(tmp_path):
    findings = [
        audit_finding("confirmed", "high", "a:1"),
        audit_finding("needs_validation", "low", "a:2"),
        audit_finding("rejected", "critical", "a:3"),
    ]
    run = audit_run(audit_folder(tmp_path, findings))
    assert run["tool"]["driver"]["name"] == AUDIT_TOOL
    assert run["automationDetails"]["id"] == category(AUDIT_TOOL)
    assert run["properties"] == {"verdict": "blocked", "range": "v1.2.0..HEAD", "tree": TREE}
    assert [(item["ruleId"], item["level"]) for item in run["results"]] == [("audit.confirmed", "error"), ("audit.needs_validation", "warning")]
    assert run["results"][0]["locations"][0]["physicalLocation"]["region"] == {"startLine": 9}
    assert_valid(document_of([run]))


def carrying_folder(tmp_path: Path) -> tuple[Path, Path]:
    """
    Returns:
        An audit folder that took a finding over from an earlier run, and the
        findings file of that run.
    """
    folder = audit_folder(tmp_path, [audit_finding("confirmed", "low", "a:1")])
    earlier = tmp_path / "run-0a1b" / "findings.json"
    earlier.parent.mkdir()
    earlier.write_text(json.dumps([audit_finding("confirmed", "high", "a:2"), audit_finding("confirmed", "high", "a:1")]), encoding="utf-8")
    stored = tmp_path / f"attestation-{TREE}.json"
    earlier.with_name("coverage-ledger.json").write_text("[]", encoding="utf-8")
    sources = {"0a1b": digests(earlier.parent)}
    taken = {"carried": {"0a1b": {"units": 1, "records": ["a:2"]}}, "sources": sources}
    stored.write_text(json.dumps(json.loads(stored.read_text(encoding="utf-8")) | taken), encoding="utf-8")
    return folder, earlier


def test_a_finding_taken_over_from_an_earlier_run_is_exported_too(tmp_path):
    folder, _earlier = carrying_folder(tmp_path)
    results = audit_run(folder)["results"]
    assert [(item["partialFingerprints"]["auditFingerprint"], item["level"]) for item in results] == [("a:1", "note"), ("a:2", "error")]


@pytest.mark.parametrize("part", ["findings.json", "coverage-ledger.json"])
def test_an_earlier_run_that_changed_or_is_gone_stops_the_export(tmp_path, part):
    folder, earlier = carrying_folder(tmp_path)
    changed = earlier.with_name(part)
    changed.write_text("[ ]", encoding="utf-8")
    with pytest.raises(QualityError, match="run-0a1b changed since"):
        audit_run(folder)
    changed.unlink()
    with pytest.raises(QualityError, match="no attested audit run"):
        audit_run(folder)


def test_findings_replaced_after_the_attestation_stop_the_export(tmp_path):
    folder = audit_folder(tmp_path, [audit_finding("confirmed", "high", "a:1")])
    (folder / "findings.json").write_text(json.dumps([audit_finding("rejected", "high", "a:1")]), encoding="utf-8")
    with pytest.raises(QualityError, match="changed since it was attested"):
        audit_run(folder)


def test_an_audit_folder_without_an_attestation_is_refused(tmp_path):
    folder = audit_folder(tmp_path, [])
    (tmp_path / f"attestation-{TREE}.json").unlink()
    with pytest.raises(QualityError, match="no attested audit run"):
        audit_run(folder)


@pytest.mark.parametrize("document", [{}, {"findings": []}])
def test_findings_that_are_no_json_array_are_refused(tmp_path, document):
    folder = audit_folder(tmp_path, document)
    with pytest.raises(QualityError, match="no attested audit run"):
        audit_run(folder)


def test_an_empty_findings_array_is_an_audit_run_without_results(tmp_path):
    assert audit_run(audit_folder(tmp_path, []))["results"] == []


@pytest.mark.parametrize("tree", [None, f"0{TREE}"])
def test_an_audit_of_another_tree_than_the_scan_is_refused_and_nothing_written(tmp_path, tree):
    target = tmp_path / "out.sarif"
    with pytest.raises(QualityError, match="attests another tree"):
        save(upload(replace(outcome([], ("ruff",)), tree=tree), str(audit_folder(tmp_path, [])), str(RULES)), str(target))
    assert not target.exists()


def test_an_audit_attesting_no_tree_is_refused_when_the_scanned_tree_is_unknown(tmp_path):
    target = tmp_path / "out.sarif"
    folder = audit_folder(tmp_path, [])
    attestation = {"tree": None, "range": "v1.2.0..HEAD", "verdict": "blocked", "profile": "quick", "sha256": digests(folder)}
    (tmp_path / f"attestation-{TREE}.json").write_text(json.dumps(attestation), encoding="utf-8")
    with pytest.raises(QualityError, match="attests another tree"):
        save(upload(replace(outcome([], ("ruff",)), tree=None), str(folder), str(RULES)), str(target))
    assert not target.exists()


def test_an_audit_of_the_scanned_tree_is_written_as_its_own_run(tmp_path):
    target = tmp_path / "out.sarif"
    save(upload(replace(outcome([], ("ruff",)), tree=TREE), str(audit_folder(tmp_path, [])), str(RULES)), str(target))
    assert driver_names(json.loads(target.read_text(encoding="utf-8"))["runs"])[-1] == AUDIT_TOOL


def test_beside_an_audit_only_the_run_of_a_work_tree_tool_is_marked_as_a_work_tree_run(tmp_path):
    target = tmp_path / "out.sarif"
    save(upload(replace(outcome([], ("passledger", "ruff")), tree=TREE), str(audit_folder(tmp_path, [])), str(RULES)), str(target))
    document = json.loads(target.read_text(encoding="utf-8"))
    properties = {run["tool"]["driver"]["name"]: run.get("properties") for run in document["runs"]}
    assert properties["passledger"] == WORK_TREE_RUN
    assert properties["ruff"] is None
    assert properties[BUILTIN] is None
    assert properties[AUDIT_TOOL]["tree"] == TREE
    assert_valid(document)


def test_a_folder_not_named_after_a_run_is_refused(tmp_path):
    with pytest.raises(QualityError, match="names no run-<tree> directory"):
        audit_run(tmp_path)


def test_a_finding_tagged_with_a_tool_lands_in_that_tools_run():
    tagged = replace(hit(SOFT, "a.py", 1, ""), tool="ruff")
    assert driver_names(tool_runs(outcome([tagged], ()))) == [BUILTIN, "ruff"]
