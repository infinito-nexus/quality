import json
import shlex
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

import pytest

from quality.agent import ledger as shared
from tests.skills.audit.support import (
    HIGH,
    SEEDED,
    SHA1,
    SKILL,
    archived,
    audited,
    ledger,
    needs_node,
    prepare_with_report,
    prepared,
    record,
    rejected_high,
    rejected_seed_audit,
    seed_print,
)


def test_the_vendored_upstream_matches_its_lock_file_byte_for_byte(target, tmp_path):
    lock = json.loads((SKILL / "lock.json").read_text(encoding="utf-8"))
    assert sorted(path.name for path in (SKILL / "upstream").iterdir()) == sorted(item["name"] for item in lock["files"])
    copy = tmp_path / "skills" / "kvb-quality-audit"
    shutil.copytree(SKILL, copy, ignore=shutil.ignore_patterns("__pycache__"))
    (copy / "upstream" / "HUNTING.md").write_bytes((copy / "upstream" / "HUNTING.md").read_bytes() + b" ")
    result = subprocess.run([sys.executable, str(copy / "scripts" / "audit.py"), "prepare", "--repo", str(target.repo), "--out", str(target.out), "--budget", "1", "--medusa", str(target.medusa([]))], env=target.env, capture_output=True, text=True, check=False)
    assert result.returncode == 2
    assert "HUNTING.md differs from lock.json" in result.stderr


def test_the_range_starts_at_the_newest_release_tag(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    plan = json.loads(target.prepare().stdout)
    assert plan["range"] == f"{target.git('rev-parse', 'refs/tags/v1.0.0^{commit}').strip()}..HEAD"
    assert plan["files"] == ["app.py"]
    assert plan["profile"] == "quick"


def test_a_shadow_ref_never_replaces_the_verified_tag_as_the_range_start(target):
    verified = target.git("rev-parse", "refs/tags/v1.0.0^{commit}").strip()
    target.commit({"app.py": "print(2)\n"})
    target.git("update-ref", "refs/v1.0.0", "HEAD")
    target.commit({"lib.py": f"x = 1\n{SEEDED}\n"})
    plan = json.loads(target.prepare().stdout)
    assert plan["range"] == f"{verified}..HEAD"
    assert plan["files"] == ["app.py", "lib.py"]


def test_a_signed_prerelease_tag_object_renamed_to_a_release_never_starts_the_range(target):
    verified = target.git("rev-parse", "refs/tags/v1.0.0^{commit}").strip()
    target.commit({"app.py": "print(2)\n"})
    target.release("v1.0.1-rc1")
    target.git("update-ref", "refs/tags/v1.0.1", target.git("rev-parse", "refs/tags/v1.0.1-rc1").strip())
    target.commit({"lib.py": "x = 1\n"})
    plan = json.loads(target.prepare().stdout)
    assert plan["range"] == f"{verified}..HEAD"
    assert plan["files"] == ["app.py", "lib.py"]


def test_without_a_release_tag_the_range_must_be_named(target):
    target.git("tag", "-d", "v1.0.0")
    result = target.prepare()
    assert result.returncode == 2
    assert "--range" in result.stderr


def test_a_docs_only_range_is_skipped_without_a_plan(target):
    target.commit({"README.md": "# app\n\nMore.\n"})
    result = target.prepare()
    assert result.returncode == 0
    document = json.loads(result.stdout)
    assert document["verdict"] == "skipped: docs-only"
    assert [path.name for path in target.out.iterdir()] == [f"attestation-{document['tree']}.json"]


@pytest.mark.parametrize("inside", ["tracked", "missing"])
def test_out_must_lie_outside_the_tracked_tree(target, inside):
    if inside == "missing":
        result = target.run("prepare", "--repo", str(target.repo), "--budget", "1", "--medusa", str(target.medusa([])))
    else:
        result = target.run("prepare", "--repo", str(target.repo), "--out", str(target.repo / "audit"), "--budget", "1", "--medusa", str(target.medusa([])))
    assert result.returncode == 2
    assert not (target.repo / "audit").exists()


def test_seeds_are_the_medusa_findings_of_changed_files(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    other = {"rule": "FAKE-LOW", "path": "README.md", "line": 1, "sha1": "b" * 40, "severity": "low"}
    plan = json.loads(target.prepare(findings=[other, HIGH]).stdout)
    assert [seed["fingerprint"] for seed in plan["seeds"]] == [seed_print(HIGH)]


def test_identical_lines_in_two_files_are_two_seeds(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n", "lib.py": f"print(2)\n{SEEDED}\n"})
    twin = HIGH | {"path": "lib.py"}
    plan = json.loads(target.prepare(findings=[HIGH, twin]).stdout)
    assert sorted(seed["fingerprint"] for seed in plan["seeds"]) == sorted([seed_print(HIGH), seed_print(twin)])


def test_a_crlf_file_seeds_with_the_digest_of_its_raw_text(target):
    text = "FROM debian\r\nRUN true\r\n"
    target.commit({"Dockerfile": text})
    finding = {"rule": "FAKE-HIGH", "path": "Dockerfile", "line": None, "sha1": shared.digest(text), "severity": "high"}
    result = target.prepare(findings=[finding])
    assert result.returncode == 0, result.stderr
    assert [seed["fingerprint"] for seed in json.loads(result.stdout)["seeds"]] == [seed_print(finding)]


@needs_node
def test_a_rejected_seed_is_left_to_the_operator_and_a_low_finding_passes(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    result = audited(target, [rejected_high(), record("confirmed", "audit:echo", "low")], ledger(["app.py"]), findings=[HIGH])
    assert result.returncode == 0, result.stderr
    document = json.loads(result.stdout)
    assert (document["verdict"], document["verdicts"], document["severities"]["low"]) == ("pass", {"confirmed": 1, "needs_validation": 0, "rejected": 1}, 1)
    assert document["accepted"] == [{"rule": "FAKE-HIGH", "path": "app.py", "line": 2, "sha1": SHA1}]
    council = Path(target.env["AGENTS_COUNCIL_ROOT"])
    assert not (council / "security-accepted.jsonl").exists()
    printed = [line for line in result.stderr.splitlines() if " accept " in line]
    assert (target.out / f"accept-{document['tree']}.txt").read_text(encoding="utf-8").splitlines() == printed
    [command] = [shlex.split(line) for line in printed]
    assert command[:2] == ["env", f"AGENTS_COUNCIL_ROOT={council}"]
    elsewhere = {key: value for key, value in target.env.items() if key != "AGENTS_COUNCIL_ROOT"}
    proposed = subprocess.run(["env", command[1], sys.executable, *command[2:]], env=elsewhere, capture_output=True, text=True, check=False)
    assert proposed.returncode == 0, proposed.stderr
    rows = (council / "security-accepted.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(row)["reason"] for row in rows] == ["audit: Only a test constant reaches it."]
    again = target.prepare(findings=[HIGH])
    assert (again.returncode, json.loads(again.stdout)) == (0, document)


@needs_node
def test_reuse_refuses_a_planted_accepted_row_and_rewrites_the_accept_commands(target):
    document, commands = rejected_seed_audit(target)
    issued = commands.read_text(encoding="utf-8")
    commands.write_text(f"{issued}touch planted\n", encoding="utf-8")
    again = target.prepare(findings=[HIGH])
    assert (again.returncode, json.loads(again.stdout)) == (0, document)
    assert commands.read_text(encoding="utf-8") == issued
    planted = {"rule": "FAKE-HIGH", "path": "lib.py", "line": 1, "sha1": "d" * 40}
    stored = target.out / f"attestation-{document['tree']}.json"
    stored.write_text(json.dumps(document | {"accepted": [*document["accepted"], planted]}), encoding="utf-8")
    refused = target.prepare(findings=[HIGH])
    assert refused.returncode == 2
    assert "disagrees with what its run supports" in refused.stderr


def test_a_docs_only_reuse_refuses_a_planted_accepted_row_and_empties_the_accept_commands(target):
    target.commit({"README.md": "# app\n\nMore.\n"})
    document = json.loads(target.prepare().stdout)
    commands = target.out / f"accept-{document['tree']}.txt"
    commands.write_text("touch planted\n", encoding="utf-8")
    again = target.prepare()
    assert (again.returncode, json.loads(again.stdout)) == (0, document)
    assert commands.read_text(encoding="utf-8") == ""
    stored = target.out / f"attestation-{document['tree']}.json"
    planted = {key: HIGH[key] for key in ("rule", "path", "line", "sha1")}
    stored.write_text(json.dumps(document | {"accepted": [planted]}), encoding="utf-8")
    refused = target.prepare()
    assert refused.returncode == 2
    assert "disagrees with what its run supports" in refused.stderr


@needs_node
@pytest.mark.parametrize(
    ("reason", "shown"),
    [
        ("Only a \x1b[2Jtest\x07 constant\N{RIGHT-TO-LEFT OVERRIDE} reaches\N{ZERO WIDTH SPACE} it.", "audit: Only a [2Jtest constant reaches it."),
        ("Only a \ue000test\u0378 constant reaches it.", "audit: Only a \\ue000test\\u0378 constant reaches it."),
    ],
    ids=["control-and-format", "unassigned-and-private-use"],
)
def test_unprintable_characters_of_a_reason_never_reach_the_accept_command(target, reason, shown):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    result = audited(target, [rejected_high() | {"reason": reason}], ledger(["app.py"]), findings=[HIGH])
    assert result.returncode == 0, result.stderr
    [line] = (target.out / f"accept-{json.loads(result.stdout)['tree']}.txt").read_text(encoding="utf-8").splitlines()
    assert line.isprintable()
    command = shlex.split(line)
    assert command[command.index("--reason") + 1] == shown


@needs_node
def test_a_rejected_seed_the_work_tree_no_longer_holds_refuses_the_attestation(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    prepared(target, [rejected_high()], ledger(["app.py"]), findings=[HIGH])
    (target.repo / "app.py").write_text("print(1)\ntoken = 'changed'\n", encoding="utf-8")
    result = target.attest("3", findings=[HIGH])
    assert result.returncode == 2
    assert "security.py accept would refuse" in result.stderr
    assert not list(target.out.glob("attestation-*.json"))
    assert all(not path.read_text(encoding="utf-8") for path in target.out.glob("accept-*.txt"))


@needs_node
@pytest.mark.parametrize(("verdict", "severity"), [("confirmed", "high"), ("confirmed", "critical"), ("needs_validation", None)])
def test_a_grave_or_unvalidated_finding_blocks(target, verdict, severity):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    result = audited(target, [record(verdict, "audit:token", severity)], ledger(["app.py"]))
    assert result.returncode == 1, result.stderr
    assert json.loads(result.stdout)["verdict"] == "blocked"


@needs_node
def test_a_ledger_that_skips_a_changed_file_is_refused(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n", "lib.py": "x = 1\n"})
    result = audited(target, [record("confirmed", "audit:echo", "low")], ledger(["app.py"]))
    assert result.returncode == 2
    assert "lib.py" in result.stderr


@needs_node
def test_a_hostile_changed_file_name_reaches_the_terminal_escaped(target):
    hostile = "x\x1b]52;c;ZWNobw==\x07\N{RIGHT-TO-LEFT OVERRIDE}y\x9b2K.py"
    target.commit({"app.py": f"print(1)\n{SEEDED}\n", hostile: "x = 1\n"})
    result = audited(target, [record("confirmed", "audit:echo", "low")], ledger(["app.py"]))
    assert result.returncode == 2
    assert all(char.isprintable() for char in result.stderr.rstrip("\n"))
    assert "x\\x1b]52;c;ZWNobw==\\x07\\u202ey\\x9b2K.py" in result.stderr


@needs_node
def test_more_invocations_than_the_budget_are_refused(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    prepared(target, [record("confirmed", "audit:echo", "low")], ledger(["app.py"]))
    result = target.attest("5")
    assert result.returncode == 2
    assert "exceed the budget of 4" in result.stderr


@needs_node
def test_findings_the_upstream_validator_refuses_stop_the_attestation(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    broken = record("confirmed", "audit:echo", "low")
    del broken["remediation"]
    result = audited(target, [broken], ledger(["app.py"]))
    assert result.returncode == 2
    assert "validate-findings.cjs refused" in result.stderr


@needs_node
def test_attest_derives_the_plan_and_never_trusts_the_plan_file(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n", "lib.py": "x = 1\n"})
    plan = json.loads(target.prepare().stdout)
    forged = target.out / f"plan-{plan['tree']}.json"
    forged.write_text(json.dumps(plan | {"files": ["app.py"]}), encoding="utf-8")
    run = target.out / f"run-{plan['tree']}"
    run.mkdir(exist_ok=True)
    (run / "findings.json").write_text("[]", encoding="utf-8")
    (run / "coverage-ledger.json").write_text(json.dumps(ledger(["app.py"])), encoding="utf-8")
    result = target.attest("3")
    assert result.returncode == 2
    assert "lib.py" in result.stderr


@needs_node
def test_a_seed_without_a_record_leaves_the_audit_unfinished(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    result = audited(target, [record("confirmed", "audit:echo", "low")], ledger(["app.py"]), findings=[HIGH])
    assert result.returncode == 2
    assert seed_print(HIGH) in result.stderr


@needs_node
def test_a_ledger_candidate_without_a_record_leaves_the_audit_unfinished(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    result = audited(target, [record("confirmed", "audit:echo", "low")], ledger(["app.py"], ["audit:open"]))
    assert result.returncode == 2
    assert "audit:open" in result.stderr


@needs_node
def test_a_rejection_that_never_names_the_seed_is_refused(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    elsewhere = rejected_high()
    elsewhere["trace"] = [{"kind": "entrypoint", "scope": "main", "file": "lib.py", "line": 2, "description": "Read in the audit."}]
    elsewhere["evidence"] = [{"file": "lib.py", "line": 2, "description": "Read in the audit."}]
    result = audited(target, [elsewhere], ledger(["app.py"]), findings=[HIGH])
    assert result.returncode == 2
    assert "never names app.py:2" in result.stderr
    assert not (Path(target.env["AGENTS_COUNCIL_ROOT"]) / "security-accepted.jsonl").exists()


def test_a_stored_attestation_answers_only_the_same_request(target):
    target.commit({"README.md": "# app\n\nMore.\n"})
    assert json.loads(target.prepare().stdout)["profile"] == "quick"
    again = target.prepare("--profile", "standard")
    assert again.returncode == 0
    assert json.loads(again.stdout)["profile"] == "standard"


def test_a_range_without_changes_is_refused(target):
    result = target.prepare("--range", "HEAD..HEAD")
    assert result.returncode == 2
    assert "changes no file" in result.stderr


def test_an_out_dir_others_can_write_is_refused(target):
    target.out.mkdir()
    target.out.chmod(0o777)
    result = target.prepare()
    assert result.returncode == 2
    assert "writable by no one else" in result.stderr


def test_a_medusa_report_the_agents_can_write_is_refused(target):
    target.out.mkdir(mode=0o700)
    result = prepare_with_report(target, target.out / "medusa.json")
    assert result.returncode == 2
    assert "lies in --out" in result.stderr


def test_an_out_dir_under_a_directory_others_can_change_is_refused(target):
    shared = target.repo.parent / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    target.out = shared / "out"
    result = target.prepare()
    assert result.returncode == 2
    assert f"lies under {shared}, which another user can change" in result.stderr


def test_a_prerelease_tag_never_starts_the_range(target):
    target.commit({"app.py": "print(2)\n"})
    target.release("v1.0.1-rc1")
    target.commit({"lib.py": "x = 1\n"})
    for name in ("v1.0.2-nightly", "v1.0.3.1"):
        target.release(name)
    plan = json.loads(target.prepare().stdout)
    assert plan["range"] == f"{target.git('rev-parse', 'refs/tags/v1.0.0^{commit}').strip()}..HEAD"
    assert plan["files"] == ["app.py", "lib.py"]


def unit(paths: list, wave: int, surface: str) -> dict:
    base = ledger(paths)[0]
    refs = base["canonical_refs"] | {"surface": f"{surface}#main"}
    agent = f"hunter-{surface}"
    return base | {
        "coverage_id": "::".join(urllib.parse.quote(refs[key], safe="-._~") for key in ("surface", "boundary", "subsystem", "attack_class")),
        "canonical_refs": refs,
        "surface": surface,
        "wave": wave,
        "agent_id": agent,
        "local_checks": [check | {"agent_id": agent} for check in base["local_checks"]],
    }


@needs_node
def test_the_quick_coverage_wave_may_read_the_files_nobody_owned(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n", "lib.py": "x = 1\n"})
    result = audited(target, [record("confirmed", "audit:echo", "low")], [unit(["app.py"], 1, "app"), unit(["lib.py"], 2, "lib")])
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["verdict"] == "pass"


@needs_node
@pytest.mark.parametrize(
    ("second", "message"),
    [
        ((["app.py", "lib.py"], 2), "reads only files no hunt-wave unit reviewed"),
        ((["lib.py"], 3), "one coverage wave at most"),
    ],
)
def test_the_quick_profile_refuses_a_second_hunt(target, second, message):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n", "lib.py": "x = 1\n"})
    paths, wave = second
    result = audited(target, [record("confirmed", "audit:echo", "low")], [unit(["app.py"], 1, "app"), unit(paths, wave, "lib")])
    assert result.returncode == 2
    assert message in result.stderr


def test_a_tag_on_a_merged_side_commit_never_moves_the_start(target):
    target.commit({"app.py": "print(2)\n"})
    target.git("checkout", "-q", "-b", "side", "v1.0.0")
    target.commit({"lib.py": "x = 1\n"})
    target.release("v99.0.0")
    target.git("checkout", "-q", "main")
    target.git("merge", "-q", "--no-ff", "-m", "merge", "side")
    plan = json.loads(target.prepare().stdout)
    assert plan["range"] == f"{target.git('rev-parse', 'refs/tags/v1.0.0^{commit}').strip()}..HEAD"
    assert plan["files"] == ["app.py", "lib.py"]


@pytest.mark.parametrize(
    "name",
    [
        "requirements.txt",
        "skills/x/SKILL.md",
        "AGENTS.md",
        "docs/CMakeLists.txt",
        "requirements/base.txt",
        "constraints/prod.txt",
        ".github/copilot-instructions.md",
        ".cursor/rules/a.md",
        "docs/agents/a.md",
        "AGENT.md",
        "CLAUDE.local.md",
    ],
)
def test_build_inputs_and_agent_instructions_are_never_docs(target, name):
    target.commit({name: "pinned==1\n"})
    result = target.prepare()
    assert result.returncode == 0
    assert "verdict" not in json.loads(result.stdout)


def test_a_deleted_file_is_never_docs(target):
    target.git("rm", "-q", "app.py")
    target.commit({"README.md": "# app\n\nMore.\n"})
    assert "verdict" not in json.loads(target.prepare().stdout)


@needs_node
def test_an_archived_blocked_attempt_blocks(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    result = audited(target, [record("confirmed", "audit:echo", "low")], [*ledger(["app.py"]), archived("blocked")])
    assert result.returncode == 1, result.stderr
    document = json.loads(result.stdout)
    assert (document["verdict"], document["coverage"]) == ("blocked", {"covered": 1, "deferred": 1})


@needs_node
def test_an_archived_candidate_without_a_record_leaves_the_audit_unfinished(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    result = audited(target, [record("confirmed", "audit:echo", "low")], [*ledger(["app.py"]), archived("candidate", ["audit:archived"])])
    assert result.returncode == 2
    assert "audit:archived" in result.stderr


@needs_node
def test_a_blocked_audit_records_no_acceptance(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    result = audited(target, [rejected_high(), record("needs_validation", "audit:token")], ledger(["app.py"]), findings=[HIGH])
    assert result.returncode == 1, result.stderr
    assert json.loads(result.stdout)["accepted"] == []
    assert not (Path(target.env["AGENTS_COUNCIL_ROOT"]) / "security-accepted.jsonl").exists()


@needs_node
def test_a_blocked_re_attest_empties_the_earlier_accept_commands(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    run = prepared(target, [rejected_high()], ledger(["app.py"]), findings=[HIGH])
    first = target.attest("3", findings=[HIGH])
    assert first.returncode == 0, first.stderr
    commands = target.out / f"accept-{json.loads(first.stdout)['tree']}.txt"
    assert commands.read_text(encoding="utf-8")
    records = [rejected_high(), record("needs_validation", "audit:token")]
    (run / "findings.json").write_text(json.dumps(sorted(records, key=lambda item: item["fingerprint"])), encoding="utf-8")
    again = target.attest("3", findings=[HIGH])
    assert again.returncode == 1, again.stderr
    assert commands.read_text(encoding="utf-8") == ""


@needs_node
def test_a_planted_pass_attestation_is_refused_on_reuse(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    result = audited(target, [record("needs_validation", "audit:token")], ledger(["app.py"]))
    assert result.returncode == 1, result.stderr
    stored = target.out / f"attestation-{json.loads(result.stdout)['tree']}.json"
    stored.write_text(json.dumps(json.loads(stored.read_text(encoding="utf-8")) | {"verdict": "pass"}), encoding="utf-8")
    again = target.prepare()
    assert again.returncode == 2
    assert "disagrees with what its run supports" in again.stderr


def test_a_skip_the_range_no_longer_earns_is_refused_and_a_new_prepare_plans_the_full_audit(target):
    target.commit({"README.md": "# app\n\nMore.\n"})
    skip = json.loads(target.prepare().stdout)
    target.commit({"app.py": "print(2)\n"})
    plan = json.loads(target.prepare().stdout)
    stored = target.out / f"attestation-{plan['tree']}.json"
    stored.write_text(json.dumps(skip | {key: plan[key] for key in ("tree", "range", "upstream", "profile", "budget")}), encoding="utf-8")
    again = target.prepare()
    assert again.returncode == 2
    assert "remove it and prepare again to plan the full audit" in again.stderr
    stored.unlink()
    recovered = target.prepare()
    assert recovered.returncode == 0, recovered.stderr
    assert json.loads(recovered.stdout) == plan
