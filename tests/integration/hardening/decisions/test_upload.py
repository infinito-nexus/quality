import gzip
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import quote

import pytest

from quality import __version__
from quality.sarif import AUDIT_TOOL, INFORMATION_URI, SCHEMA
from tests.integration.support import Target, edit_yaml, path_with, report, rules_copy
from tests.unit.stubs import install_stub

WIDE = "def wide(a, b, c, d, e, f):\n    return a\n"
RANGE = "v1..HEAD"


def uploaded(target: Target, sarif: Path, *args: str, path_value: str | None = None) -> tuple:
    """
    Args:
        target: Committed repository.
        sarif: File --sarif writes.
        args: Further arguments of the full scan.
        path_value: PATH, or None for the caller's.

    Returns:
        The JSON report, the SARIF document and its runs by tool name.
    """
    result = target.check("--all", "--json", "--sarif", str(sarif), *args, path_value=path_value)
    assert result.returncode in (0, 1), result.stderr
    document = json.loads(sarif.read_text(encoding="utf-8"))
    return report(result), document, {run["tool"]["driver"]["name"]: run for run in document["runs"]}


def place_of(result: dict) -> tuple:
    found = result["locations"][0]["physicalLocation"]
    return found["artifactLocation"]["uri"], found["region"]["startLine"]


def message_of(item: dict) -> str:
    return item["summary"] if item["value"] is None else f"{item['summary']} (value {item['value']})"


@pytest.fixture
def scanned(target, tmp_path) -> tuple:
    target.write("a.py", "eval('1')\nimport os\n\n\n" + WIDE)
    target.commit()
    return uploaded(target, tmp_path / "out.sarif")


def test_the_upload_tells_every_finding_as_the_report_does(scanned):
    document, _sarif, runs = scanned
    found = {(item["rule"], item["path"], item["line"]): message_of(item) for item in document["findings"]}
    assert [item["value"] for item in document["findings"] if item["value"] is not None] == [6]
    assert {(result["ruleId"], *place_of(result)): result["message"]["text"] for run in runs.values() for result in run["results"]} == found


def test_every_run_names_quality_its_version_and_the_rules_found_in_order(scanned):
    document, sarif, runs = scanned
    drivers = [run["tool"]["driver"] for run in runs.values()]
    assert {driver["version"] for driver in drivers} == {__version__}
    assert (sarif["$schema"], {driver["informationUri"] for driver in drivers}) == (SCHEMA, {INFORMATION_URI})
    summaries = {item["rule"]: item["summary"] for item in document["findings"]}
    assert {rule["id"]: rule["shortDescription"]["text"] for driver in drivers for rule in driver["rules"]} == summaries
    assert [rule["id"] for rule in runs["ruff"]["tool"]["driver"]["rules"]] == ["coding.unused-import", "security.eval-exec"]


def test_an_upload_that_reaches_githubs_limits_exactly_is_written(target, tmp_path):
    target.write("a.py", "import os\nimport sys\n")
    target.commit()
    first = tmp_path / "first.sarif"
    _document, _sarif, runs = uploaded(target, first)
    limits = {
        "sarif_max_runs": len(runs),
        "sarif_max_results": max(len(run["results"]) for run in runs.values()),
        "sarif_max_gzip_bytes": len(gzip.compress(first.read_bytes())),
    }
    rules = rules_copy(tmp_path / "rules")
    edit_yaml(rules / "limits.yml", lambda document: document.update(limits))
    second = tmp_path / "second.sarif"
    uploaded(target, second, "--rules", str(rules))
    assert second.read_bytes() == first.read_bytes()


def test_the_run_of_a_tool_that_reads_the_work_tree_says_so(target, tmp_path):
    install_stub(tmp_path / "shims", "passledger", "shell/tool.sh", {})
    target.write("pyproject.toml", "[tool.passledger]\n")
    target.write("tests/test_a.py", "x = 1\n")
    target.commit()
    _document, _sarif, runs = uploaded(target, tmp_path / "out.sarif", path_value=path_with(tmp_path / "shims"))
    assert [name for name, run in runs.items() if run.get("properties")] == ["passledger"]


def place(path: str, line: int, **kind: str) -> dict:
    return {"file": path, "line": line, "description": "here", **kind}


def suspicion(fingerprint: str, verdict: str, severity: str, trace: list) -> dict:
    return {
        "verdict": verdict,
        "fingerprint": fingerprint,
        "title": f"finding {fingerprint}",
        "trace": trace,
        "evidence": [place("first.py", 1), place("last.py", 9)],
        "severity": {"overall_severity": severity},
    }


def audit_folder(target: Target, folder: Path, findings: str) -> Path:
    """
    Args:
        target: Committed repository.
        folder: New folder for the audit.
        findings: Content of the run's findings.json.

    Returns:
        The run directory of an audit of the repository's HEAD.
    """
    tree = target.git("rev-parse", "HEAD^{tree}").stdout.strip()
    run = folder / f"run-{tree}"
    run.mkdir(parents=True)
    (run / "findings.json").write_text(findings, encoding="utf-8")
    (run / "audit-binding.json").write_text(json.dumps({"range": RANGE}), encoding="utf-8")
    digests = {"findings.json": hashlib.sha256(findings.encode()).hexdigest()}
    attestation = {"tree": tree, "range": RANGE, "verdict": "blocked", "sha256": digests}
    (folder / f"attestation-{tree}.json").write_text(json.dumps(attestation), encoding="utf-8")
    return run


def test_an_audit_finding_points_at_its_first_sink_or_else_its_first_evidence(target, tmp_path):
    target.write("a.py", "x = 1\n")
    target.commit()
    entry = place("entry.py", 2, kind="entrypoint")
    sinks = [place("near.py", 3, kind="sink"), place("far.py", 4, kind="sink")]
    findings = [
        suspicion("one", "confirmed", "critical", [entry, *sinks]),
        suspicion("two", "confirmed", "informational", [entry]),
        suspicion("three", "rejected", "critical", sinks),
    ]
    folder = audit_folder(target, tmp_path / "audit", json.dumps(findings))
    _document, _sarif, runs = uploaded(target, tmp_path / "out.sarif", "--audit", str(folder))
    results = {result["partialFingerprints"]["auditFingerprint"]: result for result in runs[AUDIT_TOOL]["results"]}
    assert {name: (*place_of(result), result["level"]) for name, result in results.items()} == {
        "one": ("near.py", 3, "error"),
        "two": ("first.py", 1, "note"),
    }


@pytest.mark.parametrize("findings", ["[", '[{"title": "no verdict"}]'], ids=["no JSON", "a missing key"])
def test_an_audit_quality_cannot_read_stops_the_upload(target, tmp_path, findings):
    target.write("a.py", "x = 1\n")
    target.commit()
    folder = audit_folder(target, tmp_path / "audit", findings)
    sarif = tmp_path / "out.sarif"
    result = target.check("--all", "--sarif", str(sarif), "--audit", str(folder))
    assert (result.returncode, result.stdout) == (2, "")
    assert "holds no attested audit run" in result.stderr
    assert not sarif.exists()


def test_an_audit_folder_without_a_tree_in_its_name_is_refused_by_that_name(target, tmp_path):
    target.write("a.py", "x = 1\n")
    target.commit()
    sarif = tmp_path / "out.sarif"
    result = target.check("--all", "--sarif", str(sarif), "--audit", str(tmp_path / "run-"))
    assert result.returncode == 2
    assert "names no run-<tree> directory" in result.stderr
    assert not sarif.exists()


def test_a_finding_in_a_file_whose_name_is_no_utf8_is_uploaded(target, tmp_path):
    name = b"caf\xe9.py"
    (target.path / os.fsdecode(name)).write_text("import os\n", encoding="utf-8")
    target.commit()
    _document, _sarif, runs = uploaded(target, tmp_path / "out.sarif")
    assert [place_of(result) for run in runs.values() for result in run["results"]] == [(quote(name), 1)]
