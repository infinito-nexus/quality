import json
import re

import pytest

from quality.adapters import Collector
from quality.modes import ALL_TIERS, tier_of
from quality.ruledata import BUILTIN, load
from quality.sarif import worded
from quality.snapshot import Snapshot
from tests.integration.repository.test_bots import (
    APPROVED,
    HEAD,
    MERGE,
    SIGNATURE,
    WORKFLOW,
    on_github,
)
from tests.integration.support import (
    path_without,
    report,
    shared_rules,
    tools,
    write_every_kind,
)
from tests.scanning.support import assert_valid

WAIVED = "coding.unused-import"


def tools_bound(target) -> set:
    """
    Args:
        target: The committed fixture repository.

    Returns:
        The tools --all dispatches on its files under the fast rule data,
        plus the runner's own run.
    """
    data = load(shared_rules(()))
    paths = [path for path in target.git("ls-files", "-z").stdout.split("\0") if path]
    snapshot = Snapshot(target.path, dict.fromkeys(paths), [], set(), data.kinds, set(), {}, None, {})
    bound = Collector(data, None).bound_tools(snapshot, paths, lambda rule: tier_of(rule) in ALL_TIERS)
    return {tool for tool, _bound in bound} | {BUILTIN}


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
    assert set(runs) == tools_bound(target)
    assert set(runs) - {BUILTIN} < tools().keys()
    assert all(run["automationDetails"]["id"] == f"quality/{name}/" for name, run in runs.items())
    results = [result for run in document["runs"] for result in run["results"]]
    assert sorted(result["ruleId"] for result in results) == sorted(item["rule"] for item in findings["findings"])
    assert all(result["locations"][0]["physicalLocation"]["region"]["startLine"] >= 1 for result in results)


def test_a_waived_finding_is_left_out_of_the_upload(target, tmp_path):
    target.write("pkg/__init__.py", "")
    target.write("pkg/code.py", "import os\n")
    target.write("pkg/other.py", "import os\n")
    target.write(".qualityignore.yml", f"- rule: {WAIVED}\n  paths: [pkg/code.py]\n  reason: kept for the fixture\n")
    target.commit()
    findings, document = scanned(target, tmp_path)
    results = runs_by_name(document)["ruff"]["results"]
    uploaded = [result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] for result in results if result["ruleId"] == WAIVED]
    assert uploaded == ["pkg/other.py"]
    assert all("suppressions" not in result for result in results)
    assert_valid(document)


def test_a_tool_switched_off_emits_no_run_and_prints_as_not_covered(target, tmp_path):
    target.write("run.sh", "#!/bin/bash\necho $1\n")
    target.write(".quality/scanning.yml", "tools:\n  shellcheck: {enabled: false, reason: scripts are generated}\n")
    target.commit()
    findings, document = scanned(target, tmp_path)
    assert "shellcheck" not in runs_by_name(document)
    assert "not_covered: tool shellcheck: scripts are generated" in findings["notes"]
    assert "coding.shell-lint" not in [item["rule"] for item in findings["findings"]]


def test_a_switch_off_without_a_reason_exits_2(target, tmp_path):
    target.write("run.sh", "#!/bin/bash\necho ok\n")
    target.write(".quality/scanning.yml", "tools:\n  shellcheck: {enabled: false}\n")
    target.commit()
    result = target.check("--all", "--sarif", str(tmp_path / "out.sarif"))
    assert result.returncode == 2
    assert "is missing key 'reason'" in result.stderr
    assert not (tmp_path / "out.sarif").exists()


def test_a_missing_tool_exits_2_and_writes_no_sarif(target, tmp_path):
    target.write("pkg/__init__.py", "")
    target.write("pkg/code.py", "import os\n")
    target.commit()
    result = target.check("--all", "--sarif", str(tmp_path / "out.sarif"), path_value=path_without(tmp_path / "bin", "ruff"))
    assert result.returncode == 2
    assert "missing tool: ruff" in result.stderr
    assert not (tmp_path / "out.sarif").exists()


def test_sarif_with_a_differential_mode_exits_2_before_scanning(target, tmp_path):
    target.write("seed.py", "x = 1\n")
    target.commit()
    for flags in (("--staged",), ("--base", "main")):
        result = target.check(*flags, "--sarif", str(tmp_path / "out.sarif"))
        assert result.returncode == 2
        assert "--sarif needs --all" in result.stderr
    assert not (tmp_path / "out.sarif").exists()


def shown(message: dict) -> str:
    """
    Args:
        message: A message object of SARIF.

    Returns:
        What a viewer shows that keeps to the standard: a number between two
        braces is a placeholder, and any other brace stands there twice.
    """
    assert "arguments" not in message
    assert re.search(r"(?<!\{)(?:\{\{)*\{(?!\{)|(?<!\})(?:\}\})*\}(?!\})", message["text"]) is None
    return message["text"].replace("{{", "{").replace("}}", "}")


@pytest.mark.parametrize(
    ("said", "written"),
    [
        ("see [the page](https://example.org)", "see \\[the page\\](https://example.org)"),
        ("a[0](1) and [b][c](d)", "a\\[0\\](1) and [b]\\[c\\](d)"),
        ("a list [a, b] and (c)", "a list [a, b] and (c)"),
        ("[a [b] c](d)", "[a [b] c\\](d)"),
        ("[a \\[b\\] c](d)", "[a \\[b\\] c\\](d)"),
        ("[a\\](d)", "\\[a\\\\\\](d)"),
    ],
)
def test_a_text_that_would_show_a_link_in_the_upload_keeps_its_brackets(said, written):
    assert worded(said) == {"text": written}


def test_braces_of_a_finding_reach_the_reader_of_the_upload(target, tmp_path):
    on_github(target)
    target.write(".github/CODEOWNERS", "* @kevinveenbirkenbach\n")
    target.write(WORKFLOW, MERGE.format(condition=APPROVED, check="true", pin=HEAD))
    target.commit()
    findings, document = scanned(target, tmp_path)
    (finding,) = [item for item in findings["findings"] if item["rule"] == SIGNATURE]
    (text,) = [shown(item["message"]) for run in document["runs"] for item in run["results"] if item["ruleId"] == SIGNATURE]
    assert "${{ github.event.pull_request.head.sha }}" in finding["value"]
    assert text == f"{finding['summary']} (value {finding['value']})"
