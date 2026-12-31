import json
import shutil
import tomllib
from pathlib import Path

import pytest
import yaml

from quality.export.render import drift_settings, limit_of
from quality.ruledata import BOTS_FILE, load
from tests.integration.support import (
    RULES,
    findings_of_rule,
    quality,
    raw_tool,
    report,
)

DRIFT = "repo.tool-config-drift"
COMMON_GUIDE = "repo.agents.guide"
SWITCH = ".quality/agents.yml"
SCANNING = ".quality/scanning.yml"
ARGS_RETURNS = "args-returns"
BRANCHES = Path(__file__).resolve().parents[1] / "hardening" / "own_ruff" / "programs" / "branches.txt"
PKGMGR_STYLE = '''def merge(left: dict, right: dict) -> dict:
    """
    Args:
        left: Base mapping.
        right: Mapping whose keys win.

    Returns:
        The merged mapping.
    """
    return {**left, **right}


class Holder:
    """
    Args:
        value: Held value.
    """

    def __init__(self, value):
        self.value = value
'''
THIS_SUMMARY = 'def run():\n    """This runs it."""\n    return 1\n'
LOWERCASE_SUMMARY = 'def run():\n    """run it."""\n    return 1\n'


def limit(rule_id: str) -> int:
    return limit_of(load(RULES), rule_id)


def export(target, *args: str):
    result = quality(target.path, "export", *args)
    assert result.returncode == 0, result.stderr
    return result


def drift_paths(target) -> list:
    result = target.check("--all", "--json")
    return sorted(item["path"] for item in report(result)["findings"] if item["rule"] == DRIFT)


def guides(target, mode: str) -> list:
    return [path for path, _line in findings_of_rule(target.check(mode, "--json"), COMMON_GUIDE)]


def test_the_common_guide_is_asked_for_where_agents_work_and_the_export_writes_it(target):
    own = "# Rules\n\n- a rule of this repository\n"
    target.write("AGENTS.md", own)
    target.commit()
    assert guides(target, "--all") == []
    target.write(SWITCH, "")
    target.commit()
    assert guides(target, "--all") == ["AGENTS.md"]
    export(target, "agents", "--write")
    written = (target.path / "AGENTS.md").read_text(encoding="utf-8")
    assert written.replace(export(target, "agents").stdout, "") == own.replace("\n\n", "\n\n\n", 1)
    export(target, "agents", "--write")
    assert (target.path / "AGENTS.md").read_text(encoding="utf-8") == written
    target.commit()
    assert guides(target, "--all") == []
    target.write("AGENTS.md", own)
    (target.path / SWITCH).unlink()
    target.stage()
    assert guides(target, "--staged") == ["AGENTS.md"]


def test_the_export_creates_a_missing_guide_and_keeps_every_byte_around_its_marks(target):
    path = target.path / "AGENTS.md"
    part = export(target, "agents").stdout.encode("utf-8").rstrip(b"\n")
    begin, end = part.split(b"\n", 1)[0], part.rsplit(b"\n", 1)[1]
    export(target, "agents", "--write")
    assert path.read_bytes() == b"# Agent Guide\n\n" + part + b"\n"
    before, after = b"\xef\xbb\xbf# Caf\xe9\r\n\r\nown \t\r\n", b"\r\n\r\n\r\n## More\n\x00no end of line"
    path.write_bytes(before + begin + b"\n\nolder\n\n" + end + after)
    export(target, "agents", "--write")
    assert path.read_bytes() == before + part + after


@pytest.mark.parametrize("order", ["b", "eb", "bebe"], ids=["one-mark", "wrong-order", "two-pairs"])
def test_the_export_refuses_marks_that_are_no_pair_and_leaves_the_guide(target, order):
    part = export(target, "agents").stdout.rstrip("\n")
    marks = {"b": part.split("\n", 1)[0], "e": part.rsplit("\n", 1)[1]}
    text = "# Rules\n\n" + "\n\n- a rule\n\n".join(marks[mark] for mark in order) + "\n"
    target.write("AGENTS.md", text)
    result = quality(target.path, "export", "agents", "--write")
    assert (result.returncode, (target.path / "AGENTS.md").read_text(encoding="utf-8")) == (2, text)
    assert "one begin and one end mark" in result.stderr


def test_the_common_guide_is_not_written_through_a_link(target):
    target.write("docs/guide.md", "# Rules\n")
    (target.path / "AGENTS.md").symlink_to("docs/guide.md")
    result = quality(target.path, "export", "agents", "--write")
    assert (result.returncode, (target.path / "docs/guide.md").read_text(encoding="utf-8")) == (2, "# Rules\n")


@pytest.mark.parametrize("name", ["nothing", "Ruff", ""])
def test_an_unknown_name_lists_every_name_that_can_be_exported(target, name: str):
    refused = quality(target.path, "export", name)
    assert (refused.returncode, refused.stdout) == (2, "")
    listed = refused.stderr.partition("quality export knows ")[2].partition(", not ")[0].split(", ")
    bots = yaml.safe_load((RULES / BOTS_FILE).read_text(encoding="utf-8"))["exports"]
    assert listed == sorted(["agents", *drift_settings(load(RULES))["exports"], *bots])
    for known in listed:
        export(target, known)


def test_the_guide_is_exported_without_the_rule_on_tool_configs(target, tmp_path):
    rules = tmp_path / "rules"
    shutil.copytree(RULES, rules)
    (rules / "repo.yml").write_text("[]\n", encoding="utf-8")
    assert export(target, "agents", "--rules", str(rules)).stdout == export(target, "agents").stdout


def test_ruff_loads_the_export(target):
    target.write("sample.py", PKGMGR_STYLE)
    export(target, "ruff", "--write")
    document = tomllib.loads((target.path / "ruff.toml").read_text(encoding="utf-8"))
    assert document["lint"]["mccabe"]["max-complexity"] == limit("clean.complexity")
    result = raw_tool(target.path, "ruff", "check", "--no-cache", "--config", "ruff.toml", "sample.py")
    assert result.returncode == 0, result.stdout + result.stderr


def test_args_returns_ruff_export_passes_pkgmgr_docstrings(target):
    target.write(SCANNING, f"docstring_style: {ARGS_RETURNS}\n")
    export(target, "ruff", "--write")
    target.write("sample.py", PKGMGR_STYLE)
    passed = raw_tool(target.path, "ruff", "check", "--no-cache", "--config", "ruff.toml", "sample.py")
    assert passed.returncode == 0, passed.stdout + passed.stderr
    target.write("this.py", THIS_SUMMARY)
    flagged = raw_tool(target.path, "ruff", "check", "--no-cache", "--isolated", "--select", "D404", "this.py")
    ignored = raw_tool(target.path, "ruff", "check", "--no-cache", "--config", "ruff.toml", "this.py")
    assert (flagged.returncode, ignored.returncode) == (1, 0), flagged.stdout + ignored.stdout
    target.write("other.py", LOWERCASE_SUMMARY)
    failed = raw_tool(target.path, "ruff", "check", "--no-cache", "--config", "ruff.toml", "other.py")
    assert failed.returncode == 1, failed.stderr
    assert "D403" in failed.stdout


def test_lizard_loads_the_exported_arguments(target):
    target.write("sample.py", PKGMGR_STYLE)
    arguments = export(target, "lizard").stdout.splitlines()
    limits = drift_settings(load(RULES))["exports"]["lizard"]["limits"]
    assert sorted(arguments) == sorted(f"{key}={limit(rule_id)}" for key, rule_id in limits.items())
    result = raw_tool(target.path, "lizard", *arguments, "sample.py")
    assert result.returncode == 0, result.stdout + result.stderr


def test_bandit_loads_the_export_and_judges_code_by_it(target):
    export(target, "bandit", "--write")
    target.write("sample.py", PKGMGR_STYLE)
    passed = raw_tool(target.path, "bandit", "-q", "-c", ".bandit.yml", "-r", "sample.py")
    assert passed.returncode == 0, passed.stdout + passed.stderr
    target.write("risky.py", "import subprocess\n\n\ndef run(cmd):\n    subprocess.call(cmd, shell=True)\n")
    failed = raw_tool(target.path, "bandit", "-q", "-c", ".bandit.yml", "-r", "risky.py")
    assert failed.returncode == 1, failed.stdout + failed.stderr
    assert "B602" in failed.stdout


def test_prospector_loads_the_export_and_judges_code_by_it(target):
    export(target, "prospector", "--write")
    target.write("sample.py", PKGMGR_STYLE)
    passed = raw_tool(target.path, "prospector", "--profile", ".prospector.yaml", "sample.py")
    assert passed.returncode == 0, passed.stdout + passed.stderr
    target.write("branches.py", BRANCHES.read_text(encoding="utf-8"))
    failed = raw_tool(target.path, "prospector", "--profile", ".prospector.yaml", "--output-format", "json", "branches.py")
    assert failed.returncode == 1, failed.stdout + failed.stderr
    assert "mccabe" in {message["source"] for message in json.loads(failed.stdout)["messages"]}


def test_codacy_export_prints_the_operator_steps(target):
    result = export(target, "codacy", "--write")
    engines = yaml.safe_load((target.path / ".codacy.yml").read_text(encoding="utf-8"))["engines"]
    assert engines["shellcheck"] == {"enabled": False}
    steps = [line for line in result.stderr.splitlines() if "operator step" in line]
    assert any(line.endswith(f"cyclomatic complexity threshold to {limit('clean.complexity')}") for line in steps)


def test_opted_out_export_writes_nothing(target):
    target.write(SCANNING, "tools:\n  codacy: {enabled: false, reason: this repository has no Codacy}\n")
    result = export(target, "codacy", "--write")
    assert "this repository has no Codacy" in result.stderr
    assert not (target.path / ".codacy.yml").exists()


def test_scanning_entry_without_reason_exits_2(target):
    target.write(SCANNING, "tools:\n  codacy: {enabled: false}\n")
    result = quality(target.path, "export", "codacy")
    assert result.returncode == 2
    assert "reason" in result.stderr


def test_drift_reports_a_stale_config_until_it_is_exported_again(target):
    stale = limit("clean.complexity") + 1
    target.write("ruff.toml", f"[lint.mccabe]\nmax-complexity = {stale}\n")
    target.write(".lizard", f"--CCN={stale}\n")
    target.commit()
    assert drift_paths(target) == [".lizard", "ruff.toml"]
    export(target, "ruff", "--write")
    export(target, "lizard", "--write")
    target.commit()
    assert drift_paths(target) == []
    target.write(".codacy.yml", "engines: {}\n")
    target.write(SCANNING, "tools:\n  codacy: {enabled: false, reason: Codacy is configured in its UI here}\n")
    target.commit()
    assert drift_paths(target) == []


def test_base_check_reports_the_config_the_change_lets_drift_while_it_repairs_another(target):
    export(target, "lizard", "--write")
    target.write("ruff.toml", "line-length = 1\n")
    target.start_feature("base")
    export(target, "ruff", "--write")
    target.write(".lizard", "-L 1\n")
    target.advance("base")
    assert findings_of_rule(target.judge("base", "--json"), DRIFT) == [(".lizard", None)]
