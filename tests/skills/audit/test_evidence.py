import hashlib
import json
import shutil
import sys
from pathlib import Path
from unittest import mock

import pytest

from tests.skills.audit.support import (
    HIGH,
    SEEDED,
    SKILL,
    SPENT,
    archived,
    audited,
    ledger,
    loaded,
    needs_node,
    prepared,
    record,
    rejected_high,
    rejected_seed_audit,
)

NESTED = 200_000
EVIDENCE = ("coverage-ledger.json", "findings.json", "run-metadata.json")


def finished_run(target) -> Path:
    """
    Returns:
        The run directory of an audit attest passes, one low finding in it.
    """
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    return prepared(target, [record("confirmed", "audit:echo", "low")], ledger(["app.py"]))


@needs_node
@pytest.mark.parametrize(
    "metadata",
    [
        {"run_status": "complete", "profile": "quick"},
        {"run_status": "complete", "profile": "quick", "coverage_complete": True, "incomplete_reason": None},
    ],
    ids=["minimal", "full"],
)
def test_a_run_its_metadata_calls_complete_passes(target, metadata):
    run = finished_run(target)
    (run / "run-metadata.json").write_text(json.dumps({"source_ref": run.name.removeprefix("run-"), **metadata}), encoding="utf-8")
    result = target.attest(SPENT)
    assert (result.returncode, json.loads(result.stdout)["verdict"]) == (0, "pass"), result.stderr


@needs_node
@pytest.mark.parametrize(
    ("recorded", "named"),
    [
        ({"source_ref": "HEAD"}, "source_ref"),
        ({"run_status": "partial"}, "run_status"),
        ({"run_status": None}, "run_status"),
        ({"profile": "deep"}, "profile"),
        ({"coverage_complete": False}, "coverage_complete"),
        ({"coverage_complete": 1}, "coverage_complete"),
        ({"incomplete_reason": "The final critic was skipped."}, "incomplete_reason"),
        ({"incomplete_reason": ""}, "incomplete_reason"),
    ],
    ids=["other-tree", "partial", "no-status", "other-profile", "coverage-open", "coverage-number", "reason", "empty-reason"],
)
def test_a_run_its_metadata_calls_incomplete_is_refused(target, recorded, named):
    path = finished_run(target) / "run-metadata.json"
    path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | recorded), encoding="utf-8")
    result = target.attest(SPENT)
    assert result.returncode == 2
    assert f"records {named}" in result.stderr


@needs_node
@pytest.mark.parametrize("text", [None, "[]", "{", "[" * NESTED], ids=["missing", "list", "malformed", "nested"])
def test_a_run_without_metadata_is_refused(target, text):
    path = finished_run(target) / "run-metadata.json"
    path.unlink()
    if text is not None:
        path.write_text(text, encoding="utf-8")
    result = target.attest(SPENT)
    assert result.returncode == 2
    assert str(path.name) in result.stderr


@needs_node
def test_a_deferred_unit_leaves_the_audit_partial(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    units = [*ledger(["app.py"]), archived("covered")]
    result = audited(target, [record("confirmed", "audit:echo", "low")], units)
    document = json.loads(result.stdout)
    assert (result.returncode, document["verdict"], document["coverage"]) == (1, "partial", {"covered": 1, "deferred": 1})
    again = target.prepare()
    assert (again.returncode, json.loads(again.stdout)) == (1, document)


@needs_node
def test_the_attestation_binds_every_file_it_judged(target):
    run = finished_run(target)
    document = json.loads(target.attest(SPENT).stdout)
    assert document["sha256"] == {name: hashlib.sha256((run / name).read_bytes()).hexdigest() for name in EVIDENCE}
    again = target.prepare()
    assert (again.returncode, json.loads(again.stdout)) == (0, document)


@needs_node
@pytest.mark.parametrize("name", EVIDENCE)
def test_a_file_changed_after_the_attestation_refuses_its_reuse(target, name):
    path = finished_run(target) / name
    assert target.attest(SPENT).returncode == 0
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    again = target.prepare()
    assert again.returncode == 2
    assert "disagrees with what its run supports" in again.stderr


@needs_node
def test_every_path_handed_out_outlives_the_private_copy_the_audit_ran_from(target, tmp_path):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    prepared(target, [rejected_high()], ledger(["app.py"]), findings=[HIGH])
    private = tmp_path / "private"
    shutil.copytree(target.skills, private)
    plan = target.run_from(private, *target.shared("prepare", [HIGH]))
    attested = target.run_from(private, *target.shared("attest", [HIGH]), "--invocations", SPENT, "--tokens", "1200", "--minutes", "3")
    shutil.rmtree(private)
    assert (plan.returncode, attested.returncode) == (0, 1), attested.stderr
    assert Path(json.loads(plan.stdout)["skill"]).is_file()
    [command] = [line for line in attested.stderr.splitlines() if " accept " in line]
    assert Path(command.split()[2]).is_file()


@pytest.mark.parametrize("damage", ["changed", "added", "dangling", "gone"])
@pytest.mark.parametrize("part", ["kvb-quality-audit/upstream", "kvb-quality-security/scripts"])
def test_an_install_that_differs_from_the_running_copy_is_refused(target, tmp_path, part, damage):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    options = target.shared("prepare", [])
    private = tmp_path / "private"
    shutil.copytree(target.skills, private)
    assert target.run_from(private, *options).returncode == 0
    folder = target.skills / part
    [first, *_] = sorted(path for path in folder.iterdir() if path.suffix in {".md", ".py"})
    if damage == "changed":
        first.write_bytes(first.read_bytes() + b"\n")
    elif damage == "added":
        first.with_stem("planted").write_bytes(first.read_bytes())
    elif damage == "dangling":
        first.with_stem("planted").symlink_to(tmp_path / "gone")
    else:
        shutil.rmtree(folder)
    result = target.run_from(private, *options)
    assert result.returncode == 2
    assert str(folder) in result.stderr


@pytest.fixture
def installed_script(target, monkeypatch):
    """
    Returns:
        The audit.py the target has installed, in its environment.
    """
    scripts = target.skills / SKILL.name / "scripts"
    monkeypatch.syspath_prepend(str(scripts))
    for name, value in target.env.items():
        monkeypatch.setenv(name, value)
    with mock.patch.dict(sys.modules):
        yield loaded("installed_script", scripts / "audit.py")


@needs_node
def test_two_attests_at_once_leave_the_commands_and_the_attestation_of_one_run(target, installed_script, monkeypatch):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    run = prepared(target, [rejected_high()], ledger(["app.py"]), findings=[HIGH])
    others = []

    def between(folder: Path, document: dict) -> int:
        records = [rejected_high(), record("needs_validation", "audit:token")]
        (run / "findings.json").write_text(json.dumps(sorted(records, key=lambda item: item["fingerprint"])), encoding="utf-8")
        others.append(target.attest(SPENT, findings=[HIGH]))
        return finish(folder, document)

    finish = installed_script.written
    monkeypatch.setattr(installed_script, "written", between)
    counters = ("--invocations", SPENT, "--tokens", "1200", "--minutes", "3")
    assert installed_script.main([*target.shared("attest", [HIGH]), *counters]) == 1
    tree = run.name.removeprefix("run-")
    commands = (target.out / f"accept-{tree}.txt").read_text(encoding="utf-8").splitlines()
    accepted = json.loads((target.out / f"attestation-{tree}.json").read_text(encoding="utf-8"))["accepted"]
    assert (len(commands), len(accepted)) == (1, 1)
    assert [other.returncode for other in others] == [2]
    assert "another audit writes to" in others[0].stderr
    assert target.attest(SPENT, findings=[HIGH]).returncode == 1


@needs_node
@pytest.mark.parametrize(
    ("spoil", "option", "message"),
    [
        (("config", "gpg.program", "tool"), (), "how signatures are checked"),
        (("tag", "-d", "v1.0.0"), (), "no vX.Y.Z tag"),
        ((), ("--range", "missing..HEAD"), "rev-parse"),
    ],
    ids=["own-gpg-program", "no-release", "unknown-start"],
)
@pytest.mark.parametrize("command", ["prepare", "attest"])
def test_a_run_refused_over_its_range_leaves_no_earlier_command_behind(target, command, spoil, option, message):
    document, commands = rejected_seed_audit(target)
    other = commands.with_name(f"accept-{'0' * len(document['tree'])}.txt")
    other.write_text("a command of another tree\n", encoding="utf-8")
    assert commands.read_text(encoding="utf-8")
    if spoil:
        target.git(*spoil)
    counters = ("--invocations", SPENT, "--tokens", "1200", "--minutes", "3") if command == "attest" else ()
    refused = target.run(*target.shared(command, [HIGH]), *counters, *option)
    assert refused.returncode == 2
    assert message in refused.stderr
    assert commands.read_text(encoding="utf-8") == ""
    assert other.read_text(encoding="utf-8") == "a command of another tree\n"


@needs_node
@pytest.mark.parametrize("option", [("--budget", "3"), ("--budget", "13"), ("--profile", "standard")])
def test_a_prepare_refused_over_its_settings_leaves_no_earlier_command_behind(target, option):
    _document, commands = rejected_seed_audit(target)
    assert commands.read_text(encoding="utf-8")
    refused = target.prepare(*option, findings=[HIGH])
    assert refused.returncode == 2
    assert commands.read_text(encoding="utf-8") == ""


@needs_node
@pytest.mark.parametrize("option", ["HEAD", "v1.0.0..", "v1.0.0..--help", "v1.0.0..missing"])
def test_a_range_without_an_end_is_refused_and_names_no_tree(target, option):
    _document, commands = rejected_seed_audit(target)
    kept = commands.read_text(encoding="utf-8")
    refused = target.prepare("--range", option, findings=[HIGH])
    assert refused.returncode == 2
    assert "Traceback" not in refused.stderr
    assert commands.read_text(encoding="utf-8") == kept
