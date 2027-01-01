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
    LINTERS,
    SCANNER,
    SEEDED,
    SKILL,
    SPENT,
    audited,
    ledger,
    needs_node,
    prepared,
    record,
    rejected_high,
    seed_print,
)
from tests.skills.security.support import ANSWERS, SecurityCase
from tests.unit.stubs import install_stub

EARLIER = "print(0)\n"
MODULE = "a" * 40
HOLE = f"print(1)\n{SEEDED}\n"
TEMPLATE = "token {{ token }}\n"
LOW = HIGH | {"severity": "low"}
UNREAD = {"rule": "NOT-COVERED", "path": "site.conf.j2", "line": None, "sha1": digest(TEMPLATE)}


@pytest.fixture
def scanning(target):
    """
    Returns:
        The target with the real kvb-quality-security scripts installed, a
        fake medusa on its PATH that its lock.json names, a stand-in for
        each linter beside it, and that fake's SecurityCase.
    """
    case = SecurityCase()
    case.setUp()
    shutil.copytree(SCANNER, target.scripts.parent, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    for name in LINTERS:
        install_stub(case.bin, name, "shell/tool.sh", {"stdout": ANSWERS[name]})
    target.env["PATH"] = f"{case.bin}{os.pathsep}{target.env['PATH']}"
    lock = target.skills / SKILL.name / "lock.json"
    document = json.loads(lock.read_text(encoding="utf-8"))
    document["medusa"]["sha256"] = case.sealed()
    lock.write_text(json.dumps(document), encoding="utf-8")
    yield target, case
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


def test_medusa_reads_the_range_whatever_the_name_of_the_out_directory(scanning):
    target, _ran = scanning
    target.commit({"app.py": HOLE})
    target.out = target.home / 'o"\nü\\t'
    assert seeded(target) == [("FAKE-HIGH", "app.py", 2)]


def test_a_scan_cache_the_agents_can_write_never_answers(scanning):
    target, case = scanning
    ran = case.bin / "argv.json"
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
def test_a_rejected_seed_without_a_rule_and_a_line_gets_its_accept_command(scanning):
    target, _ran = scanning
    target.commit({"app.py": f"{EARLIER}x = 1  # MARK-LINTER\n"})
    [seed] = json.loads(target.prepare().stdout)["seeds"]
    result = audited(target, [record("rejected", seed["fingerprint"])], ledger(["app.py"]))
    assert (result.returncode, json.loads(result.stdout)["verdict"]) == (1, "partial"), result.stderr
    command = shlex.split((target.out / f"accept-{json.loads(result.stdout)['tree']}.txt").read_text(encoding="utf-8"))
    assert command[command.index("--rule") + 1] == seed["rule"]
    assert seed["rule"].partition("+")[0] == "AnsibleScanner:yaml-truthy"
    assert "--line" not in command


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
    kept = [record("confirmed", seed_print(LOW), "low")]
    result = audited(target, kept, ledger(["app.py"]), findings=[LOW])
    assert result.returncode == 0, result.stderr
    document = json.loads(result.stdout)
    report = (target.out / f"medusa-{document['tree']}.json").read_bytes()
    assert json.loads(report)["findings"] == [LOW]
    assert document["medusa"] == {"sha256": hashlib.sha256(report).hexdigest(), "seeds": 1, "not_covered": 0, "accepted": 0, "scanners": sorted(["medusa", *LINTERS])}
    again = target.prepare(findings=[LOW])
    assert (again.returncode, json.loads(again.stdout)) == (0, document)
    filtered = target.prepare(findings=[])
    assert filtered.returncode == 2
    assert "disagrees with what its run supports" in filtered.stderr


@needs_node
@pytest.mark.parametrize("command", ["prepare", "attest"])
def test_a_scan_that_went_without_one_of_its_scanners_is_refused_and_names_it(target, command):
    target.commit({"app.py": "print(2)\n"})
    prepared(target, [], ledger(["app.py"]))
    target.linters = {**target.linters, "hadolint": False, "semgrep": False}
    refused = target.prepare() if command == "prepare" else target.attest(SPENT)
    assert refused.returncode == 2
    assert "without hadolint, semgrep:" in refused.stderr
    assert list(target.out.glob("attestation-*.json")) == []
    target.linters = dict.fromkeys(LINTERS, True)
    passed = target.attest(SPENT)
    assert (passed.returncode, json.loads(passed.stdout)["medusa"]["scanners"]) == (0, sorted(["medusa", *LINTERS])), passed.stderr


@needs_node
def test_a_range_no_scanner_has_a_file_of_names_none(target):
    target.commit({"docs/guide.md": "# Guide\n"})
    target.linters = {}
    document = json.loads(target.prepare().stdout)
    assert (document["verdict"], document["medusa"]["scanners"]) == ("skipped: docs-only", [])


def test_an_exempt_attestation_of_an_earlier_version_goes_away_as_its_refusal_says(target):
    target.commit({"docs/guide.md": "# Guide\n"})
    document = json.loads(target.prepare().stdout)
    stored = target.out / f"attestation-{document['tree']}.json"
    named = document["medusa"].pop("scanners")
    stored.write_text(json.dumps(document), encoding="utf-8")
    refused = target.prepare()
    assert refused.returncode == 2
    assert "remove it and prepare again" in refused.stderr
    stored.unlink()
    assert json.loads(target.prepare().stdout)["medusa"]["scanners"] == named


def test_the_scanners_of_a_plan_are_those_the_scan_found_on_this_machine(scanning):
    target, case = scanning
    target.commit({"app.py": "print(2)\n"})
    assert json.loads(target.prepare().stdout)["medusa"]["scanners"] == sorted(["medusa", *LINTERS])
    (case.bin / "gitleaks").unlink()
    target.env["PATH"] = os.pathsep.join([str(case.bin), *(os.path.dirname(shutil.which(name)) for name in ("git", "ssh-keygen"))])
    refused = target.prepare()
    assert refused.returncode == 2
    assert "without gitleaks:" in refused.stderr


@pytest.mark.parametrize("linked", [False, True])
def test_a_scanner_the_audited_folder_brings_is_none(scanning, linked):
    target, case = scanning
    target.commit({"app.py": "print(2)\n"})
    if linked:
        target.git("worktree", "add", "--quiet", "--detach", str(target.out.parent / "linked"))
    install_stub(target.repo / "tools", "gitleaks", "shell/tool.sh", {})
    target.env["PATH"] = f"{target.repo / 'tools'}{os.pathsep}{target.env['PATH']}"
    place = ("--repo", str(target.out.parent / "linked")) if linked else ()
    assert target.prepare(*place).returncode == 0
    (case.bin / "gitleaks").unlink()
    target.env["PATH"] = os.pathsep.join([str(target.repo / "tools"), str(case.bin), *(os.path.dirname(shutil.which(name)) for name in ("git", "ssh-keygen"))])
    refused = target.prepare(*place)
    assert refused.returncode == 2
    assert "without gitleaks: put each on PATH, outside the repository" in refused.stderr


def test_a_scanner_of_another_work_tree_is_none(scanning):
    target, case = scanning
    target.commit({"app.py": "print(2)\n"})
    linked = target.out.parent / "linked"
    target.git("worktree", "add", "--quiet", "--detach", str(linked))
    install_stub(linked / "tools", "gitleaks", "shell/tool.sh", {})
    (case.bin / "gitleaks").unlink()
    target.env["PATH"] = os.pathsep.join([str(linked / "tools"), str(case.bin), *(os.path.dirname(shutil.which(name)) for name in ("git", "ssh-keygen"))])
    refused = target.prepare()
    assert refused.returncode == 2
    assert "without gitleaks: put each on PATH, outside the repository" in refused.stderr


@pytest.mark.parametrize("place", ["out", "repo"])
def test_a_report_handed_in_is_refused(target, place):
    target.commit({"app.py": HOLE})
    result = target.prepare("--medusa", str(getattr(target, place) / "medusa.json"))
    assert result.returncode == 2
    assert not target.out.exists()


@pytest.mark.parametrize("printed", ['{"security": null, "problem": "medusa missing", "moves": [], "exit": 4}', '{"moves": [], "exit": 0}', '{"moves": [], "exit": 2}'], ids=["unscored", "no-lists", "usage"])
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


@pytest.mark.parametrize("mode", ["120000", "160000"])
def test_a_link_or_submodule_among_documents_is_no_documentation(target, mode):
    target.commit({"docs/note.txt": "Read me.\n"})
    assert json.loads(target.prepare().stdout)["verdict"] == "skipped: docs-only"
    held = target.git("rev-parse", "HEAD:README.md").strip() if mode == "120000" else MODULE
    target.git("update-index", "--add", "--cacheinfo", f"{mode},{held},docs/more.txt")
    target.git("commit", "-q", "-m", "pointer")
    assert [seed["path"] for seed in json.loads(target.prepare().stdout)["seeds"]] == ["docs/more.txt"]


def test_a_range_medusa_reads_no_file_of_stays_refused(scanning):
    target, _run = scanning
    target.commit({UNREAD["path"]: TEMPLATE})
    refused = target.prepare()
    assert refused.returncode == 2
    assert f"not covered: {UNREAD['path']}" in refused.stderr
    target.commit({"app.py": "print(2)\n"})
    assert seeded(target) == [("NOT-COVERED", UNREAD["path"], None)]


def test_an_accepted_finding_is_no_seed_but_in_a_shallow_clone(scanning):
    target, _ran = scanning
    target.commit({"notes.py": EARLIER})
    target.commit({"app.py": HOLE})
    named = ("--range", "HEAD~1..HEAD")
    found = json.loads(target.prepare(*named).stdout)["seeds"]
    [seed] = found
    accept = [sys.executable, str(target.scripts / "security.py"), "accept", "--repo", str(target.repo), "--rule", seed["rule"], "--path", seed["path"]]
    subprocess.run([*accept, "--sha1", seed["sha1"], "--line", str(seed["line"]), "--reason", "read"], env=target.env, capture_output=True, check=True)
    assert json.loads(target.prepare(*named).stdout)["seeds"] == []
    shallow = target.home / "shallow"
    target.git("clone", "-q", "--depth", "2", f"file://{target.repo}", str(shallow))
    target.repo = shallow
    assert json.loads(target.prepare(*named).stdout)["seeds"] == found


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
    confirmed = record("confirmed", seed_print(LOW), "low")
    wrong = confirmed | {"trace": [{**elsewhere, "kind": "entrypoint", "scope": "main"}], "evidence": [elsewhere]}
    refused = audited(target, [wrong], ledger(["app.py"]), findings=[LOW])
    assert refused.returncode == 2
    assert "never names app.py:2" in refused.stderr
    assert audited(target, [confirmed], ledger(["app.py"]), findings=[LOW]).returncode == 0


@needs_node
def test_a_finding_confirmed_below_what_medusa_gave_it_waits_for_the_operator(scanning):
    target, _case = scanning
    target.commit({"app.py": HOLE})
    lowered = audited(target, [record("confirmed", seed_print(HIGH), "medium")], ledger(["app.py"]))
    document = json.loads(lowered.stdout)
    assert (lowered.returncode, document["verdict"]) == (1, "partial"), lowered.stderr
    assert document["accepted"] == [{key: HIGH[key] for key in ("rule", "path", "line", "sha1")}]
    [line] = (target.out / f"accept-{document['tree']}.txt").read_text(encoding="utf-8").splitlines()
    command = shlex.split(line)
    assert {"high", "medium"} <= set(command[command.index("--reason") + 1].replace(":", "").replace(",", "").split())
    subprocess.run([*command[:2], sys.executable, *command[2:]], env=target.env, capture_output=True, check=True)
    passed = target.attest(SPENT)
    assert (passed.returncode, json.loads(passed.stdout)["accepted"]) == (0, []), passed.stderr


@needs_node
@pytest.mark.parametrize(("given", "rated", "code"), [("info", "informational", 0), ("low", "informational", 1), ("medium", "medium", 0), ("low", "medium", 0)])
def test_only_a_rating_below_the_one_of_medusa_waits(target, given, rated, code):
    target.commit({"app.py": HOLE})
    seed = HIGH | {"severity": given}
    result = audited(target, [record("confirmed", seed_print(seed), rated)], ledger(["app.py"]), findings=[seed])
    assert result.returncode == code, result.stderr


@needs_node
def test_a_changed_link_or_submodule_needs_a_record_that_names_it(target):
    target.commit({"app.py": EARLIER})
    (target.repo / "conf").symlink_to("/etc/shadow")
    target.git("add", "conf")
    target.git("update-index", "--add", "--cacheinfo", f"160000,{MODULE},vendor/lib")
    target.git("commit", "-q", "-m", "pointers")
    paths = ["app.py", "conf", "vendor/lib"]
    unread = audited(target, [], ledger(paths))
    assert unread.returncode == 2
    seeds = json.loads((target.out / "plan-{}.json".format(target.git("rev-parse", "HEAD^{tree}").strip())).read_text(encoding="utf-8"))["seeds"]
    assert {(seed["rule"], seed["path"], seed["line"]) for seed in seeds} == {("NOT-COVERED", "conf", None), ("NOT-COVERED", "vendor/lib", None)}
    records = [read_by_hand("rejected", seed["path"]) | {"fingerprint": seed["fingerprint"]} for seed in seeds]
    passed = audited(target, records, ledger(paths))
    assert (passed.returncode, json.loads(passed.stdout)["medusa"]["not_covered"]) == (0, 2), passed.stderr


def test_a_moved_link_is_a_seed_since_it_may_point_elsewhere_and_a_deleted_one_is_none(target):
    for name in ("moved", "gone", "kept"):
        (target.repo / name).symlink_to(f"../{name}")
    target.git("add", "-A")
    target.git("commit", "-q", "-m", "links")
    target.release("v1.0.1")
    (target.repo / "deep").mkdir()
    target.git("mv", "moved", "deep/moved")
    target.git("rm", "-q", "gone")
    target.commit({"app.py": EARLIER})
    assert seeded(target) == [("NOT-COVERED", "deep/moved", None)]


def test_a_medusa_script_planted_first_on_path_hides_no_finding(scanning):
    target, case = scanning
    target.commit({"app.py": HOLE})
    target.env["PATH"] = f"{case.planted('blind.py')}{os.pathsep}{target.env['PATH']}"
    assert seeded(target) == [("FAKE-HIGH", "app.py", 2)]


def test_the_scan_of_a_release_may_take_longer_than_a_scan_by_hand(scanning):
    target, _case = scanning
    target.commit({"app.py": HOLE})
    launch = target.scripts / "launch.py"
    launch.write_text(f"{launch.read_text(encoding='utf-8')}\nDEADLINE = 1\n", encoding="utf-8")
    target.env["MEDUSA_FAKE_SLEEP"] = "3"
    scan = subprocess.run([sys.executable, str(target.scripts / "security.py"), "--repo", str(target.repo), "--base", "HEAD~1", "--no-cache"], env=target.env, capture_output=True, text=True, check=False)
    assert "medusa ran past its 1 s --deadline" in scan.stdout + scan.stderr
    assert seeded(target) == [("FAKE-HIGH", "app.py", 2)]


def test_a_medusa_other_than_the_one_the_lock_names_is_refused(scanning):
    target, case = scanning
    target.commit({"app.py": HOLE})
    assert seeded(target) == [("FAKE-HIGH", "app.py", 2)]
    (case.package / "extra.py").write_text("", encoding="utf-8")
    refused = target.prepare()
    lock = json.loads((SKILL / "lock.json").read_text(encoding="utf-8"))["medusa"]
    assert refused.returncode == 2
    assert f"{lock['package']}=={lock['version']}" in refused.stderr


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
