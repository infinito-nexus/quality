import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

import pytest

from quality.agent import ledger as shared
from tests.skills.gitcase import GitCase

REPO_ROOT = Path(__file__).resolve().parents[3]
SKILL = REPO_ROOT / "skills" / "kvb-quality-audit"
AUDIT = SKILL / "scripts" / "audit.py"
SEEDED = "token = request.args['t']  # MARK-HIGH"
SHA1 = shared.digest(SEEDED)
HIGH = {"rule": "FAKE-HIGH", "path": "app.py", "line": 2, "sha1": SHA1, "severity": "high"}


def seed_print(item: dict) -> str:
    place = hashlib.sha256(f"{item['path']}\0{item['line']}\0{item['sha1']}".encode()).hexdigest()
    return f"medusa:{item['rule']}:{place}"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node runs the upstream validators")


class Target(GitCase):
    def __init__(self, base: Path):
        """
        Args:
            base: Directory for the fixture repository, the council and the output.
        """
        self.repo = base / "repo"
        self.repo.mkdir()
        self.out = base / "out"
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(base),
            "PYTHONPATH": str(REPO_ROOT / "src"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "AGENTS_COUNCIL_ROOT": str(base / "council"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.org",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.org",
        }
        self.git("init", "-q", "-b", "main")
        self.signing(base / "signing")
        self.commit({"app.py": "print(1)\n", "README.md": "# app\n"})
        self.release("v1.0.0")

    def signing(self, folder: Path) -> None:
        folder.mkdir()
        key = folder / "key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", str(key)], env=self.env, capture_output=True, check=True)
        signers = folder / "allowed_signers"
        signers.write_text(f"test@example.org {key.with_suffix('.pub').read_text(encoding='utf-8')}", encoding="utf-8")
        for name, value in (("gpg.format", "ssh"), ("user.signingkey", str(key)), ("gpg.ssh.allowedSignersFile", str(signers))):
            self.git("config", name, value)

    def release(self, name: str) -> None:
        self.git("tag", "-s", "-m", name, name)

    def medusa(self, findings: list) -> Path:
        report = self.repo.parent / "medusa.json"
        report.write_text(json.dumps({"security": 100, "findings": findings}), encoding="utf-8")
        return report

    def run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(AUDIT), *args], env=self.env, capture_output=True, text=True, check=False)

    def shared(self, command: str, findings: list | None) -> list:
        report = self.medusa([] if findings is None else findings)
        return [command, "--repo", str(self.repo), "--out", str(self.out), "--budget", "4", "--medusa", str(report)]

    def prepare(self, *extra: str, findings: list | None = None) -> subprocess.CompletedProcess:
        return self.run(*self.shared("prepare", findings), *extra)

    def attest(self, invocations: str, findings: list | None = None) -> subprocess.CompletedProcess:
        counters = ("--invocations", invocations, "--tokens", "1200", "--minutes", "3")
        return self.run(*self.shared("attest", findings), *counters)


def place(kind: str, line: int) -> dict:
    return {"file": "app.py", "line": line, "description": "Read in the audit."} | ({"kind": kind, "scope": "main"} if kind else {})


def record(verdict: str, fingerprint: str, severity: str | None = None) -> dict:
    common = {"verdict": verdict, "fingerprint": fingerprint, "title": "Candidate", "description": "Checked.", "trace": [place("entrypoint", 2)], "evidence": [place("", 2)]}
    if verdict == "rejected":
        return common | {"claimed_root_cause": "Input reaches the token.", "reason": "Only a test constant\nreaches it."}
    if verdict == "needs_validation":
        return common | {"claimed_root_cause": "Input reaches the token.", "blockers": ["No sandbox."], "validation_plan": {"local": "Run it."}}
    score = {"score": severity, "reason": "Fixture."}
    return common | {
        "root_cause": "The token is echoed.",
        "intended_behavior": "A generic message.",
        "conditions": [{"kind": "data_state", "description": "A token."}],
        "execution": {"attacker_perspective": "A client.", "payloads": ["t"], "instructions": ["Send it."], "observed_result": "Echoed."},
        "remediation": {"strategy": "Drop the echo."},
        "severity": {"likelihood": score, "impact": score, "overall_severity": severity},
        "confidence": {"score": "high", "reason": "Reproduced."},
    }


def ledger(paths: list, fingerprints: list | None = None) -> list:
    refs = {"surface": "app.py#main", "boundary": "app.py#main", "subsystem": "app", "attack_class": "ATTACK-CLASSES.md#Injection"}
    check = {"agent_id": "hunter-1", "reviewed_paths": paths, "invariant": "No input reaches the call.", "method": "source", "result": "Held.", "artifact": None}
    unit = {
        "coverage_id": "::".join(urllib.parse.quote(refs[key], safe="-._~") for key in ("surface", "boundary", "subsystem", "attack_class")),
        "canonical_refs": refs,
        "surface": "Main entry",
        "boundary": "Input handling",
        "subsystem": "App",
        "attack_class": "Injection",
        "starting_paths": paths,
        "ordinary_attack_class_block": "ATTACK-CLASSES.md#Injection",
        "selected_companion_blocks": [],
        "excluded_blocks": [],
        "prior_status": "new",
        "attempts": [],
        "wave": 1,
        "status": "candidate" if fingerprints else "covered",
        "agent_id": "hunter-1",
        "reviewed_paths": paths,
        "local_checks": [check],
        "result_fingerprints": fingerprints or [],
        "unresolved": [],
    }
    return [unit]


def archived(status: str, fingerprints: list | None = None) -> dict:
    unit = ledger(["app.py"])[0]
    refs = unit["canonical_refs"] | {"surface": "app.py#other"}
    check = unit["local_checks"][0] | {"agent_id": "hunter-2"}
    attempt = {
        "wave": 1,
        "status": status,
        "agent_id": "hunter-2",
        "reviewed_paths": ["app.py"],
        "local_checks": [check],
        "result_fingerprints": fingerprints or [],
        "unresolved": ["Needs a sandbox."] if status == "blocked" else [],
        "reassignment_reason": "The critic reassigned it.",
    }
    return unit | {
        "coverage_id": "::".join(urllib.parse.quote(refs[key], safe="-._~") for key in ("surface", "boundary", "subsystem", "attack_class")),
        "canonical_refs": refs,
        "surface": "Other entry",
        "attempts": [attempt],
        "wave": 2,
        "status": "deferred",
        "agent_id": None,
        "reviewed_paths": [],
        "local_checks": [],
        "result_fingerprints": [],
        "unresolved": ["quick_profile_final_critic: reassigned."],
    }


def prepared(target: Target, records: list, units: list, findings: list | None = None) -> Path:
    plan = json.loads(target.prepare(findings=findings).stdout)
    run = target.out / f"run-{plan['tree']}"
    run.mkdir(exist_ok=True)
    (run / "findings.json").write_text(json.dumps(sorted(records, key=lambda item: item["fingerprint"])), encoding="utf-8")
    (run / "coverage-ledger.json").write_text(json.dumps(sorted(units, key=lambda unit: unit["coverage_id"])), encoding="utf-8")
    return run


def audited(target: Target, records: list, units: list, findings: list | None = None) -> subprocess.CompletedProcess:
    prepared(target, records, units, findings)
    return target.attest("3", findings=findings)


def rejected_high() -> dict:
    return record("rejected", seed_print(HIGH))


def rejected_seed_audit(target: Target) -> tuple[dict, Path]:
    """
    Returns:
        The attestation of a passing audit whose one high seed was rejected,
        and the file holding its accept commands.
    """
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    result = audited(target, [rejected_high()], ledger(["app.py"]), findings=[HIGH])
    assert result.returncode == 0, result.stderr
    document = json.loads(result.stdout)
    return document, target.out / f"accept-{document['tree']}.txt"


def prepare_with_report(target: Target, report: Path) -> subprocess.CompletedProcess:
    report.write_text(json.dumps({"security": 100, "findings": []}), encoding="utf-8")
    return target.run("prepare", "--repo", str(target.repo), "--out", str(target.out), "--budget", "1", "--medusa", str(report))
