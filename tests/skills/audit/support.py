import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path
from unittest import mock

import pytest

from quality.agent import ledger as shared
from tests.skills.gitcase import GitCase
from tests.unit.needs import demand

REPO_ROOT = Path(__file__).resolve().parents[3]
SKILLS = REPO_ROOT / "skills"
SKILL = SKILLS / "kvb-quality-audit"
SCRIPTS = SKILL / "scripts"
SCANNER = SKILLS / "kvb-quality-security"
FAKE_SCANNER = Path(__file__).resolve().parent / "fixtures" / "security.py"
INSTALL = Path(".agents") / "skills"
CACHES = shutil.ignore_patterns("__pycache__")
BUDGET = "12"
SPENT = "8"
SEEDED = "token = request.args['t']  # MARK-HIGH"
SHA1 = shared.digest(SEEDED)
HIGH = {"rule": "FAKE-HIGH", "path": "app.py", "line": 2, "sha1": SHA1, "severity": "high"}


def linters() -> tuple:
    """
    Returns:
        The linters MEDUSA may start, as the scripts of SCANNER name them.
    """
    with mock.patch.dict(sys.modules), mock.patch.object(sys, "path", [str(SCANNER / "scripts"), *sys.path]):
        return importlib.import_module("confine").LINTERS


LINTERS = linters()


def seed_print(item: dict) -> str:
    place = hashlib.sha256(f"{item['path']}\0{item['line']}\0{item['sha1']}".encode()).hexdigest()
    return f"medusa:{item['rule']}:{place}"


needs_node = pytest.mark.needs("node")


class Target(GitCase):
    def __init__(self, base: Path):
        """
        Args:
            base: Directory for the fixture repository, the council, the
                output and, as HOME, the installed skills; the installed
                security.py is the fixture that prints the findings a test
                names, the files in missed as not covered and the linters in
                linters as found or not, and points
                HEAD of each repository in moves at the commit beside it.
        """
        self.home = base
        self.skills = base / INSTALL
        shutil.copytree(SKILL, self.skills / SKILL.name, ignore=CACHES)
        self.scripts = self.skills / SCANNER.name / "scripts"
        self.scripts.mkdir(parents=True)
        shutil.copyfile(FAKE_SCANNER, self.scripts / "security.py")
        self.missed: list[str] = []
        self.linters = dict.fromkeys(LINTERS, True)
        self.moves: list[list[str]] = []
        self.budget = BUDGET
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
        demand("ssh-keygen")
        folder.mkdir()
        key = folder / "key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", str(key)], env=self.env, capture_output=True, check=True)
        signers = folder / "allowed_signers"
        signers.write_text(f"test@example.org {key.with_suffix('.pub').read_text(encoding='utf-8')}", encoding="utf-8")
        for name, value in (("gpg.format", "ssh"), ("user.signingkey", str(key)), ("gpg.ssh.allowedSignersFile", str(signers))):
            self.git("config", "--global", name, value)

    def release(self, name: str) -> None:
        self.git("tag", "-s", "-m", name, name)

    def report(self, findings: list) -> None:
        document = {"security": 100, "findings": findings, "accepted": [], "not_covered": self.missed, "linters": self.linters, "moves": self.moves, "exit": 0}
        (self.scripts / "report.json").write_text(json.dumps(document), encoding="utf-8")

    def run_from(self, skills: Path, *args: str) -> subprocess.CompletedProcess:
        script = skills / SKILL.name / "scripts" / "audit.py"
        return subprocess.run([sys.executable, str(script), *args], env=self.env, capture_output=True, text=True, check=False)

    def run(self, *args: str) -> subprocess.CompletedProcess:
        return self.run_from(self.skills, *args)

    def shared(self, command: str, findings: list | None) -> list:
        self.report([] if findings is None else findings)
        return [command, "--repo", str(self.repo), "--out", str(self.out), "--budget", self.budget]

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


def recorded(run: Path, profile: str, records: list, units: list) -> None:
    """
    Args:
        run: The run directory prepare created.
        profile: The profile the coordinator records as run to completion.
        records: The findings records.
        units: The coverage ledger's units.
    """
    documents = {
        "findings.json": sorted(records, key=lambda item: item["fingerprint"]),
        "coverage-ledger.json": sorted(units, key=lambda unit: unit["coverage_id"]),
        "run-metadata.json": {"source_ref": run.name.removeprefix("run-"), "run_status": "complete", "profile": profile},
    }
    for name, document in documents.items():
        (run / name).write_text(json.dumps(document), encoding="utf-8")


def prepared(target: Target, records: list, units: list, findings: list | None = None) -> Path:
    plan = json.loads(target.prepare(findings=findings).stdout)
    run = target.out / f"run-{plan['tree']}"
    recorded(run, plan["profile"], records, units)
    return run


def audited(target: Target, records: list, units: list, findings: list | None = None) -> subprocess.CompletedProcess:
    prepared(target, records, units, findings)
    return target.attest(SPENT, findings=findings)


def rejected_high() -> dict:
    return record("rejected", seed_print(HIGH))


def rejected_seed_audit(target: Target) -> tuple[dict, Path]:
    """
    Returns:
        The attestation of an audit whose one high seed was rejected, partial
        until the operator accepts it, and the file holding its accept
        commands.
    """
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    result = audited(target, [rejected_high()], ledger(["app.py"]), findings=[HIGH])
    assert result.returncode == 1, result.stderr
    document = json.loads(result.stdout)
    return document, target.out / f"accept-{document['tree']}.txt"


def loaded(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
