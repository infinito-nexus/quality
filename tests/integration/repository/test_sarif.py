import json

from tests.integration.support import report, tools, write_every_kind
from tests.scanning.support import assert_valid

BUILTIN_RUN = "builtin"
WAIVED = "coding.unused-import"


def scanned(target, tmp_path, *args: str) -> tuple:
    sarif = tmp_path / "out.sarif"
    result = target.check("--all", "--json", "--sarif", str(sarif), *args)
    assert result.returncode in (0, 1), result.stderr
    return report(result), json.loads(sarif.read_text(encoding="utf-8"))


def runs_by_name(document: dict) -> dict:
    return {run["tool"]["driver"]["name"]: run for run in document["runs"]}


def test_a_full_scan_writes_one_valid_run_per_tool(target, tmp_path):
    write_every_kind(target)
    target.commit()
    findings, document = scanned(target, tmp_path)
    assert_valid(document)
    runs = runs_by_name(document)
    assert len(runs) == len(document["runs"])
    assert set(runs) - {BUILTIN_RUN} <= tools().keys()
    assert {"ruff", "gitleaks", "shellcheck"} <= set(runs)
    assert all(run["automationDetails"]["id"] == f"quality/{name}/" for name, run in runs.items())
    results = [result for run in document["runs"] for result in run["results"]]
    assert sorted(result["ruleId"] for result in results) == sorted(item["rule"] for item in findings["findings"])
    assert all(result["locations"][0]["physicalLocation"]["region"]["startLine"] >= 1 for result in results)


def test_a_waived_finding_is_uploaded_as_suppressed(target, tmp_path):
    target.write("pkg/__init__.py", "")
    target.write("pkg/code.py", "import os\n")
    target.write(".qualityignore.yml", f"- rule: {WAIVED}\n  paths: [pkg/code.py]\n  reason: kept for the fixture\n")
    target.commit()
    findings, document = scanned(target, tmp_path)
    assert WAIVED not in [item["rule"] for item in findings["findings"]]
    waived = [result for result in runs_by_name(document)["ruff"]["results"] if result["ruleId"] == WAIVED]
    assert [result["suppressions"] for result in waived] == [[{"kind": "external", "justification": "kept for the fixture"}]]
    assert_valid(document)


def test_a_tool_switched_off_emits_no_run_and_prints_as_not_covered(target, tmp_path):
    target.write("run.sh", "#!/bin/bash\necho $1\n")
    target.write(".quality/scanning.yml", "tools:\n  shellcheck: {enabled: false, reason: scripts are generated}\n")
    target.commit()
    findings, document = scanned(target, tmp_path)
    assert "shellcheck" not in runs_by_name(document)
    assert "not_covered: shellcheck: scripts are generated" in findings["notes"]
    assert "coding.shell-lint" not in [item["rule"] for item in findings["findings"]]


def test_a_switch_off_without_a_reason_exits_2(target, tmp_path):
    target.write("run.sh", "#!/bin/bash\necho ok\n")
    target.write(".quality/scanning.yml", "tools:\n  shellcheck: {enabled: false}\n")
    target.commit()
    result = target.check("--all", "--sarif", str(tmp_path / "out.sarif"))
    assert result.returncode == 2
    assert "is missing key 'reason'" in result.stderr
    assert not (tmp_path / "out.sarif").exists()


def test_sarif_with_a_differential_mode_exits_2_before_scanning(target, tmp_path):
    target.write("seed.py", "x = 1\n")
    target.commit()
    for flags in (("--staged",), ("--base", "main")):
        result = target.check(*flags, "--sarif", str(tmp_path / "out.sarif"))
        assert result.returncode == 2
        assert "--sarif needs --all" in result.stderr
    assert not (tmp_path / "out.sarif").exists()
