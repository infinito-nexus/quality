import hashlib
import json
import shutil
from pathlib import Path

import pytest

from tests.skills.audit.support import (
    HIGH,
    SEEDED,
    SPENT,
    archived,
    audited,
    ledger,
    needs_node,
    prepared,
    record,
    rejected_high,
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
