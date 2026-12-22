import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from quality.agent.ledger import digest
from tests.skills.audit.support import (
    HIGH,
    SCANNER,
    SEEDED,
    SPENT,
    audited,
    ledger,
    needs_node,
    prepared,
    record,
    rejected_high,
    seed_print,
)
from tests.skills.security.support import SecurityCase

EARLIER = "print(0)\n"
HOLE = f"print(1)\n{SEEDED}\n"
TEMPLATE = "token {{ token }}\n"
UNREAD = {"rule": "NOT-COVERED", "path": "site.conf.j2", "line": None, "sha1": digest(TEMPLATE)}


@pytest.fixture
def scanning(target):
    """
    Returns:
        The target with the real kvb-quality-security scripts installed, a
        fake medusa on its PATH, and the file that medusa writes per run.
    """
    case = SecurityCase()
    case.setUp()
    shutil.copytree(SCANNER / "scripts", target.scripts, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    target.env["PATH"] = f"{case.bin}{os.pathsep}{target.env['PATH']}"
    yield target, case.bin / "argv.json"
    case.doCleanups()


def seeded(target) -> list:
    result = target.prepare()
    assert result.returncode == 0, result.stderr
    return [(seed["rule"], seed["path"], seed["line"]) for seed in json.loads(result.stdout)["seeds"]]


@pytest.mark.parametrize(
    ("committed", "edited", "expected"),
    [(HOLE, EARLIER, [("FAKE-HIGH", "app.py", 2)]), (EARLIER, HOLE, [])],
    ids=["hole-hidden-by-the-work-tree", "hole-only-in-the-work-tree"],
)
def test_the_report_is_taken_of_the_range_end_and_never_of_the_work_tree(scanning, committed, edited, expected):
    target, _ran = scanning
    target.commit({"app.py": committed})
    target.git("update-index", "--assume-unchanged", "app.py")
    target.write({"app.py": edited})
    assert seeded(target) == expected


def test_an_attribute_of_the_range_never_rewrites_what_medusa_reads(scanning):
    target, _ran = scanning
    target.commit({"app.py": HOLE})
    target.write({".gitattributes": "app.py text working-tree-encoding=UTF-16LE\n"})
    target.git("add", ".gitattributes")
    target.git("commit", "-q", "-m", "attributes")
    assert ("FAKE-HIGH", "app.py", 2) in seeded(target)


def test_a_scan_cache_the_agents_can_write_never_answers(scanning):
    target, ran = scanning
    target.commit({"app.py": HOLE})
    script = [sys.executable, str(target.scripts / "security.py"), "--repo", str(target.repo), "--base", "v1.0.0"]
    subprocess.run(script, env=target.env, capture_output=True, check=False)
    [entry] = (Path(target.env["AGENTS_COUNCIL_ROOT"]) / "security-cache").glob("*.json")
    entry.write_text("[]", encoding="utf-8")
    ran.unlink()
    assert seeded(target) == [("FAKE-HIGH", "app.py", 2)]
    assert ran.exists()
    assert entry.read_text(encoding="utf-8") == "[]"


@needs_node
def test_a_rejected_seed_passes_only_once_its_accept_command_ran(scanning):
    target, _ran = scanning
    target.commit({"app.py": HOLE})
    result = audited(target, [rejected_high()], ledger(["app.py"]))
    assert (result.returncode, json.loads(result.stdout)["verdict"]) == (1, "partial"), result.stderr
    unchanged = target.attest(SPENT)
    assert (unchanged.returncode, unchanged.stdout) == (1, result.stdout)
    [line] = (target.out / f"accept-{json.loads(result.stdout)['tree']}.txt").read_text(encoding="utf-8").splitlines()
    command = shlex.split(line)
    elsewhere = {key: value for key, value in target.env.items() if key != "AGENTS_COUNCIL_ROOT"}
    recorded = subprocess.run([*command[:2], sys.executable, *command[2:]], env=elsewhere, capture_output=True, text=True, check=False)
    assert recorded.returncode == 0, recorded.stderr
    rows = (Path(target.env["AGENTS_COUNCIL_ROOT"]) / "security-accepted.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(row)["reason"] for row in rows] == ["audit: Only a test constant reaches it."]
    stale = target.prepare()
    assert stale.returncode == 2
    assert "disagrees with what its run supports" in stale.stderr
    passed = target.attest(SPENT)
    document = json.loads(passed.stdout)
    assert (passed.returncode, document["verdict"], document["accepted"]) == (0, "pass", []), passed.stderr
    assert (document["medusa"]["seeds"], document["medusa"]["accepted"]) == (0, 1)
    again = target.prepare()
    assert (again.returncode, json.loads(again.stdout)) == (0, document)


@needs_node
def test_the_attestation_binds_the_report_and_holds_only_for_it(target):
    target.commit({"app.py": HOLE})
    kept = [record("confirmed", seed_print(HIGH), "low")]
    result = audited(target, kept, ledger(["app.py"]), findings=[HIGH])
    assert result.returncode == 0, result.stderr
    document = json.loads(result.stdout)
    report = (target.out / f"medusa-{document['tree']}.json").read_bytes()
    assert json.loads(report)["findings"] == [HIGH]
    assert document["medusa"] == {"sha256": hashlib.sha256(report).hexdigest(), "seeds": 1, "not_covered": 0, "accepted": 0}
    again = target.prepare(findings=[HIGH])
    assert (again.returncode, json.loads(again.stdout)) == (0, document)
    filtered = target.prepare(findings=[])
    assert filtered.returncode == 2
    assert "disagrees with what its run supports" in filtered.stderr


@pytest.mark.parametrize("place", ["out", "repo"])
def test_a_report_handed_in_is_refused(target, place):
    target.commit({"app.py": HOLE})
    result = target.prepare("--medusa", str(getattr(target, place) / "medusa.json"))
    assert result.returncode == 2
    assert not target.out.exists()


@pytest.mark.parametrize("printed", ['{"security": null, "problem": "medusa missing", "exit": 4}', '{"exit": 0}', '{"exit": 2}'], ids=["unscored", "no-lists", "usage"])
def test_a_scan_without_a_complete_report_refuses_and_empties_the_accept_commands(target, printed):
    target.commit({"app.py": HOLE})
    commands = target.out / f"accept-{json.loads(target.prepare().stdout)['tree']}.txt"
    commands.write_text("touch planted\n", encoding="utf-8")
    options = target.shared("prepare", [])
    (target.scripts / "report.json").write_text(printed, encoding="utf-8")
    result = target.run(*options)
    assert result.returncode == 2
    assert "report" in result.stderr
    assert commands.read_text(encoding="utf-8") == ""


def test_a_changed_file_medusa_never_reads_is_a_seed_and_an_unchanged_one_is_none(target):
    target.commit({"app.py": EARLIER, UNREAD["path"]: TEMPLATE})
    target.missed = ["other.conf.j2", UNREAD["path"]]
    [seed] = json.loads(target.prepare().stdout)["seeds"]
    assert seed == {**UNREAD, "severity": "info", "fingerprint": seed_print(UNREAD)}


def test_a_file_the_range_only_moved_is_no_seed(target):
    target.commit({f"old/{name}.conf.j2": f"{name} {TEMPLATE}" for name in ("moved", "edited", "opened", "copied")})
    target.release("v1.0.1")
    target.git("mv", "old", "new")
    (target.repo / "new/opened.conf.j2").chmod(0o755)
    target.commit({"new/edited.conf.j2": f"changed {TEMPLATE}", "old/copied.conf.j2": f"copied {TEMPLATE}"})
    target.missed = [f"new/{name}.conf.j2" for name in ("moved", "edited", "opened", "copied")]
    plan = json.loads(target.prepare().stdout)
    assert {seed["path"] for seed in plan["seeds"]} == {f"new/{name}.conf.j2" for name in ("edited", "opened", "copied")}
    assert {"old/moved.conf.j2", "new/moved.conf.j2"} <= set(plan["files"])


def test_a_picture_among_documents_keeps_the_range_documentation(target):
    target.commit({"docs/note.txt": "Read me.\n", "docs/a.png": "picture\n"})
    target.missed = ["docs/a.png"]
    assert json.loads(target.prepare().stdout)["verdict"] == "skipped: docs-only"
    target.commit({UNREAD["path"]: TEMPLATE})
    target.missed = ["docs/a.png", UNREAD["path"]]
    assert "verdict" not in json.loads(target.prepare().stdout)


def test_a_range_medusa_reads_no_file_of_stays_refused(scanning):
    target, _run = scanning
    target.commit({UNREAD["path"]: TEMPLATE})
    refused = target.prepare()
    assert refused.returncode == 2
    assert f"not covered: {UNREAD['path']}" in refused.stderr
    target.commit({"app.py": "print(2)\n"})
    assert seeded(target) == [("NOT-COVERED", UNREAD["path"], None)]


def test_an_accepted_finding_is_no_seed_in_a_shallow_clone(scanning):
    target, _ran = scanning
    target.commit({"notes.py": EARLIER})
    target.commit({"app.py": HOLE})
    shallow = target.home / "shallow"
    target.git("clone", "-q", "--depth", "2", f"file://{target.repo}", str(shallow))
    target.repo = shallow
    named = ("--range", "HEAD~1..HEAD")
    [seed] = json.loads(target.prepare(*named).stdout)["seeds"]
    accept = [sys.executable, str(target.scripts / "security.py"), "accept", "--repo", str(shallow), "--rule", seed["rule"], "--path", seed["path"]]
    subprocess.run([*accept, "--sha1", seed["sha1"], "--line", str(seed["line"]), "--reason", "read"], env=target.env, capture_output=True, check=True)
    assert json.loads(target.prepare(*named).stdout)["seeds"] == []


def test_the_medusa_that_ran_is_named(scanning):
    target, _ran = scanning
    target.commit({"app.py": HOLE})
    assert str(shutil.which("medusa", path=target.env["PATH"])) in target.prepare().stderr


def read_by_hand(verdict: str, place: str) -> dict:
    trace = [{"kind": "entrypoint", "scope": "main", "file": place, "line": 1, "description": "Read in the audit."}]
    severity = "low" if verdict == "confirmed" else None
    return record(verdict, seed_print(UNREAD), severity) | {"trace": trace, "evidence": [{"file": place, "line": 1, "description": "Read in the audit."}]}


@needs_node
def test_a_confirmed_seed_has_to_name_its_place_too(target):
    target.commit({"app.py": HOLE})
    elsewhere = {"file": "app.py", "line": 1, "description": "Read in the audit."}
    confirmed = record("confirmed", seed_print(HIGH), "low")
    wrong = confirmed | {"trace": [{**elsewhere, "kind": "entrypoint", "scope": "main"}], "evidence": [elsewhere]}
    refused = audited(target, [wrong], ledger(["app.py"]), findings=[HIGH])
    assert refused.returncode == 2
    assert "never names app.py:2" in refused.stderr
    assert audited(target, [confirmed], ledger(["app.py"]), findings=[HIGH]).returncode == 0


@needs_node
def test_a_file_medusa_never_reads_needs_a_record_that_names_it_and_no_accept_row(target):
    target.commit({"app.py": "print(2)\n", UNREAD["path"]: TEMPLATE})
    target.missed = [UNREAD["path"]]
    units = ledger(["app.py", UNREAD["path"]])
    unread = audited(target, [], units)
    assert unread.returncode == 2
    assert seed_print(UNREAD) in unread.stderr
    prepared(target, [read_by_hand("rejected", "app.py")], units)
    elsewhere = target.attest(SPENT)
    assert elsewhere.returncode == 2
    assert f"never names {UNREAD['path']}" in elsewhere.stderr
    prepared(target, [read_by_hand("rejected", UNREAD["path"])], units)
    passed = target.attest(SPENT)
    document = json.loads(passed.stdout)
    assert (passed.returncode, document["verdict"], document["accepted"], document["medusa"]["not_covered"]) == (0, "pass", [], 1)
    assert [target.attest(invocations).returncode for invocations in ("5", "6")] == [2, 0]
    prepared(target, [read_by_hand("confirmed", UNREAD["path"])], units)
    assert [target.attest(invocations).returncode for invocations in ("6", "7")] == [2, 0]
