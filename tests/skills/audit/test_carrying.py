import hashlib
import json
import urllib.parse

import pytest

from tests.skills.audit.support import (
    HIGH,
    SEEDED,
    archived,
    ledger,
    needs_node,
    place,
    record,
    recorded,
    seed_print,
)

LOW = "audit:echo"


def unit(path: str, fingerprints: list | None = None) -> dict:
    [made] = ledger([path], fingerprints)
    refs = made["canonical_refs"] | {"surface": f"{path}#main", "boundary": f"{path}#main"}
    names = (refs[key] for key in ("surface", "boundary", "subsystem", "attack_class"))
    identity = "::".join(urllib.parse.quote(name, safe="-._~") for name in names)
    return made | {"coverage_id": identity, "canonical_refs": refs, "surface": path}


def second() -> dict:
    """
    Returns:
        What turns unit("app.py") into a second check of the same file.
    """
    refs = unit("app.py")["canonical_refs"] | {"surface": "app.py#other"}
    names = (refs[key] for key in ("surface", "boundary", "subsystem", "attack_class"))
    return {"canonical_refs": refs, "coverage_id": "::".join(urllib.parse.quote(name, safe="-._~") for name in names), "surface": "Other entry"}


def carrying(tree: str | None) -> tuple:
    return () if tree is None else ("--carry", tree)


def planned(target, tree: str | None, findings: list, *extra: str) -> dict:
    result = target.prepare(*carrying(tree), *extra, findings=findings)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def attested(target, tree: str | None, findings: list, spent: str = "12"):  # nocheck: clean.default-value -- a test helper; 12 is the budget of the fixture
    counters = ("--invocations", spent, "--tokens", "1", "--minutes", "1")
    return target.run(*target.shared("attest", findings), *counters, *carrying(tree))


def audit(target, tree: str | None, records: list, units: list, findings: list) -> dict:
    """
    Returns:
        The attestation of an audit of the newest commit.
    """
    plan = planned(target, tree, findings)
    recorded(target.out / f"run-{plan['tree']}", plan["profile"], records, units)
    result = attested(target, tree, findings)
    assert result.returncode in (0, 1), result.stderr
    return json.loads(result.stdout)


def first(target, records: list, units: list, findings: list) -> str:
    files = {"app.py": f"print(1)\n{SEEDED}\n", "lib.py": "print(2)\n", "far.py": "print(3)\n"}
    target.commit(files)
    return audit(target, None, records, units, findings)["tree"]


def first_two(target) -> tuple[str, str]:
    """
    Returns:
        The trees of a full audit and of one of `lib.py` that carried the rest.
    """
    oldest = first(target, [], [unit("app.py"), unit("lib.py"), unit("far.py")], [])
    target.commit({"lib.py": "print(4)\n"})
    return oldest, audit(target, oldest, [], [unit("lib.py")], [])["tree"]


@needs_node
def test_a_judgement_of_unchanged_files_holds_and_names_its_tree(target):
    seed = seed_print(HIGH)
    old = first(target, [record("rejected", seed)], [unit("app.py", [seed]), unit("lib.py"), unit("far.py")], [HIGH])
    target.commit({"lib.py": "print(4)\n"})
    plan = planned(target, old, [HIGH])
    due = {"units": [unit("lib.py")["coverage_id"]], "records": []}
    assert plan["carried"] == [{"tree": old, "units": [unit("app.py")["coverage_id"], unit("far.py")["coverage_id"]], "records": [seed], "due": due}]
    assert plan["sources"] == {old: json.loads((target.out / f"attestation-{old}.json").read_text(encoding="utf-8"))["sha256"]}
    recorded(target.out / f"run-{plan['tree']}", plan["profile"], [], [unit("lib.py")])
    assert "5 agent invocations are fewer than the 6 its records take" in attested(target, old, [HIGH], "5").stderr
    document = json.loads(attested(target, old, [HIGH], "6").stdout)
    assert (document["carry"], document["carried"]) == (old, {old: {"units": 2, "records": [seed]}})
    assert (document["verdicts"]["rejected"], document["coverage"]) == (1, {"candidate": 1, "covered": 2})
    assert document["verdict"] == "partial"
    assert [row["path"] for row in document["accepted"]] == ["app.py"]


def refusal(target, old: str, read: dict) -> str:
    """
    Args:
        target: The repository, audited once.
        old: Tree of that audit.
        read: The one unit an audit of a change to lib.py records.

    Returns:
        Why its attestation is refused.
    """
    target.commit({"lib.py": "print(4)\n"})
    plan = planned(target, old, [])
    recorded(target.out / f"run-{plan['tree']}", plan["profile"], [], [read])
    refused = attested(target, old, [])
    assert refused.returncode == 2
    return refused.stderr


@needs_node
def test_a_changed_file_nobody_read_again_is_refused(target):
    old = first(target, [], [unit("app.py"), unit("lib.py"), unit("far.py")], [])
    assert "reviewed none of lib.py" in refusal(target, old, unit("app.py"))


def started_there(made: dict) -> dict:
    return made | {"starting_paths": ["app.py", "lib.py"]}


def read_there(made: dict) -> dict:
    check = made["local_checks"][0] | {"reviewed_paths": ["app.py", "lib.py"]}
    return made | {"reviewed_paths": ["app.py", "lib.py"], "local_checks": [check]}


def bounded_there(made: dict) -> dict:
    changed = unit("app.py")["canonical_refs"] | {"boundary": "lib.py#guard"}
    names = (changed[key] for key in ("surface", "boundary", "subsystem", "attack_class"))
    return made | {"canonical_refs": changed, "coverage_id": "::".join(urllib.parse.quote(name, safe="-._~") for name in names)}


@needs_node
@pytest.mark.parametrize("leaning", [started_there, read_there, bounded_there])
def test_a_check_that_rests_on_a_changed_file_is_done_again(target, leaning):
    old = first(target, [], [leaning(unit("app.py")), unit("lib.py"), unit("far.py")], [])
    target.commit({"lib.py": "print(4)\n"})
    [source] = planned(target, old, [])["carried"]
    assert source["units"] == [unit("far.py")["coverage_id"]]
    assert set(source["due"]["units"]) == {leaning(unit("app.py"))["coverage_id"], unit("lib.py")["coverage_id"]}


@needs_node
@pytest.mark.parametrize("behind", ["conf", "vendor/lib/main.c"])
def test_a_check_that_read_through_a_link_or_a_submodule_is_done_again(target, behind):
    (target.repo / "conf").symlink_to("lib.py")
    (target.repo / "vendor/lib").mkdir(parents=True)
    target.git("add", "conf")
    target.git("update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},vendor/lib")
    target.git("commit", "-q", "-m", "pointers")
    target.release("v1.0.1")
    through = unit("app.py") | {"starting_paths": ["app.py", behind]}
    old = first(target, [], [through, unit("lib.py"), unit("far.py")], [])
    target.commit({"far.py": "print(4)\n"})
    [source] = planned(target, old, [])["carried"]
    assert source["units"] == [unit("lib.py")["coverage_id"]]


def undone() -> tuple[dict, dict]:
    hole = record("confirmed", LOW, "high")
    hole["evidence"].append(place("", 1) | {"file": "lib.py"})
    return hole, unit("app.py", [LOW])


def mended() -> tuple[dict, dict]:
    hole = record("confirmed", LOW, "high")
    hole["remediation"] |= {"code_changes": [{"file_name": "lib.py", "fixed_code": "print(5)"}]}
    return hole, unit("app.py", [LOW])


def unvalidated() -> tuple[dict, dict]:
    return record("needs_validation", LOW), unit("app.py", [LOW])


@needs_node
@pytest.mark.parametrize("left", [undone, mended, unvalidated])
def test_a_finding_that_is_not_carried_needs_a_new_record_and_a_new_check(target, left):
    item, check = left()
    old = first(target, [item], [check, unit("app.py") | second(), unit("lib.py"), unit("far.py")], [])
    target.commit({"lib.py": "print(4)\n"})
    plan = planned(target, old, [])
    [source] = plan["carried"]
    assert (source["records"], source["due"]["records"]) == ([], [LOW])
    assert second()["coverage_id"] in source["units"]
    run = target.out / f"run-{plan['tree']}"
    recorded(run, plan["profile"], [], [unit("lib.py")])
    refused = attested(target, old, [])
    assert (refused.returncode, LOW in refused.stderr, check["coverage_id"] in refused.stderr) == (2, True, True), refused.stderr
    recorded(run, plan["profile"], [record("rejected", LOW)], [unit("lib.py")])
    assert check["coverage_id"] in attested(target, old, []).stderr
    recorded(run, plan["profile"], [record("rejected", LOW)], [unit("app.py", [LOW]), unit("lib.py")])
    judged = attested(target, old, [])
    assert (judged.returncode, json.loads(judged.stdout)["verdict"]) == (0, "pass"), judged.stderr


@needs_node
@pytest.mark.parametrize("status", ["deferred", "blocked"])
def test_a_check_an_audit_left_open_is_due_in_the_next(target, status):
    left = archived("covered" if status == "deferred" else "blocked")
    old = first(target, [], [unit("app.py"), left, unit("lib.py"), unit("far.py")], [])
    assert left["coverage_id"] in refusal(target, old, unit("lib.py"))


@needs_node
@pytest.mark.parametrize("status", ["not_applicable", "out_of_scope"])
def test_a_check_that_is_due_is_never_waved_through_unread(target, status):
    old = first(target, [], [unit("app.py"), archived("blocked"), unit("lib.py"), unit("far.py")], [])
    target.commit({"lib.py": "print(4)\n"})
    plan = planned(target, old, [])
    run, again = target.out / f"run-{plan['tree']}", unit("app.py") | second()
    unread = {"status": status, "agent_id": None, "reviewed_paths": [], "local_checks": [], "unresolved": ["Not ours."]}
    recorded(run, plan["profile"], [], [again | unread, unit("lib.py")])
    refused = attested(target, old, [])
    assert (refused.returncode, f"left open or a change undid: {again['coverage_id']}" in refused.stderr) == (2, True), refused.stderr
    recorded(run, plan["profile"], [], [again, unit("lib.py")])
    assert json.loads(attested(target, old, []).stdout)["verdict"] == "pass"


@needs_node
@pytest.mark.parametrize(
    ("item", "skipped"),
    [
        (record("needs_validation", LOW), False),
        (record("confirmed", LOW, "high"), False),
        (record("confirmed", LOW, "low"), True),
        (record("rejected", LOW), True),
    ],
    ids=["open", "blocking", "low", "rejected"],
)
def test_a_range_of_documents_is_skipped_only_when_nothing_carried_is_open(target, item, skipped):
    old = first(target, [item], [unit("app.py", [LOW]), unit("lib.py"), unit("far.py")], [])
    target.release("v1.1.0")
    target.commit({"README.md": "# new\n"})
    for _again in range(2):
        assert (planned(target, old, []).get("verdict") == "skipped: docs-only") is skipped


@needs_node
def test_a_candidate_found_again_needs_a_record_of_this_audit(target):
    old = first(target, [record("rejected", LOW)], [unit("app.py", [LOW]), unit("lib.py"), unit("far.py")], [])
    target.commit({"lib.py": "print(4)\n"})
    plan = planned(target, old, [])
    assert plan["carried"][0]["records"] == [LOW]
    recorded(target.out / f"run-{plan['tree']}", plan["profile"], [], [unit("lib.py", [LOW])])
    refused = attested(target, old, [])
    assert refused.returncode == 2
    assert f"no findings record for {LOW}" in refused.stderr


@needs_node
def test_a_record_that_is_due_takes_a_verifier_in_the_budget(target):
    hole, check = undone()
    old = first(target, [hole, record("needs_validation", "audit:open")], [check, unit("lib.py"), unit("far.py")], [])
    target.commit({"lib.py": "print(4)\n"})
    target.budget = "7"
    assert "is below the 8 agent invocations" in target.prepare("--carry", old).stderr


@needs_node
def test_a_deleted_file_ends_every_check_that_names_it(target):
    old = first(target, [], [unit("app.py"), unit("lib.py"), unit("README.md"), unit("far.py")], [])
    target.git("rm", "-q", "README.md")
    target.commit({"far.py": "print(4)\n"})
    [source] = planned(target, old, [])["carried"]
    assert source["units"] == [unit("app.py")["coverage_id"], unit("lib.py")["coverage_id"]]


@needs_node
def test_what_an_audit_left_open_is_never_carried(target):
    open_record = record("needs_validation", LOW)
    units = [unit("app.py", [LOW]), unit("lib.py"), unit("far.py"), archived("covered")]
    old = first(target, [open_record], units, [])
    target.commit({"lib.py": "print(4)\n"})
    [source] = planned(target, old, [])["carried"]
    assert (source["units"], source["records"]) == ([unit("far.py")["coverage_id"]], [])


@needs_node
def test_a_confirmed_hole_that_is_carried_still_blocks(target):
    old = first(target, [record("confirmed", LOW, "high")], [unit("app.py", [LOW]), unit("lib.py"), unit("far.py")], [])
    target.commit({"lib.py": "print(4)\n"})
    document = audit(target, old, [], [unit("lib.py")], [])
    assert (document["verdict"], document["severities"]["high"]) == ("blocked", 1)


@needs_node
def test_a_chain_of_audits_names_each_tree_and_the_newest_judgement_wins(target):
    oldest, middle = first_two(target)
    target.commit({"far.py": "print(5)\n"})
    document = audit(target, middle, [], [unit("far.py")], [])
    assert document["carried"] == {middle: {"units": 1, "records": []}, oldest: {"units": 1, "records": []}}
    target.commit({"lib.py": "print(2)\n"})
    sources = planned(target, document["tree"], [])["carried"]
    assert [source["units"] for source in sources] == [[unit("far.py")["coverage_id"]], [], [unit("app.py")["coverage_id"]]]
    target.commit({"app.py": "print(6)\n"})
    sources = planned(target, document["tree"], [])["carried"]
    assert [source["due"]["units"] for source in sources] == [[], [unit("lib.py")["coverage_id"]], [unit("app.py")["coverage_id"]]]


@needs_node
def test_an_audit_never_rests_on_carried_checks_alone(target):
    old = first(target, [], [unit("app.py"), unit("lib.py"), unit("far.py")], [])
    target.git("rm", "-q", "far.py")
    target.commit({"README.md": "# app\n"})
    plan = planned(target, old, [])
    recorded(target.out / f"run-{plan['tree']}", plan["profile"], [], [])
    refused = attested(target, old, [])
    assert refused.returncode == 2
    assert "never rests on carried ones alone" in refused.stderr


@needs_node
def test_a_carried_finding_needs_no_verifier_in_the_budget(target):
    seeds = [HIGH, HIGH | {"path": "far.py"}]
    names = [seed_print(seed) for seed in seeds]
    records = [record("rejected", name) for name in names]
    for item in (*records[1]["trace"], *records[1]["evidence"]):
        item["file"] = "far.py"
    files = {name: f"print(1)\n{SEEDED}\n" for name in ("app.py", "far.py")}
    target.commit(files)
    old = audit(target, None, records, [unit("app.py", names[:1]), unit("far.py", names[1:])], seeds)["tree"]
    target.commit({"lib.py": "print(4)\n"})
    target.budget = "7"
    assert "is below the 8 agent invocations" in target.prepare(findings=seeds).stderr
    assert sorted(planned(target, old, seeds)["carried"][0]["records"]) == sorted(names)


@needs_node
@pytest.mark.parametrize("part", ["findings.json", "coverage-ledger.json", "run-metadata.json"])
def test_a_run_changed_after_its_attestation_carries_nothing(target, part):
    old = first(target, [], [unit("app.py"), unit("lib.py"), unit("far.py")], [])
    path = target.out / f"run-{old}" / part
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    target.commit({"lib.py": "print(4)\n"})
    refused = target.prepare("--carry", old)
    assert refused.returncode == 2
    assert f"{part} of {old} is no longer the one" in refused.stderr


def replaced(target, tree: str) -> None:
    """
    Args:
        target: The repository.
        tree: Tree of an audit whose run and attestation another pair takes
            the place of, each still matching the other.
    """
    stored, ledger_file = target.out / f"attestation-{tree}.json", target.out / f"run-{tree}" / "coverage-ledger.json"
    document = json.loads(stored.read_text(encoding="utf-8"))
    ledger_file.write_text(ledger_file.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    digests = document["sha256"] | {"coverage-ledger.json": hashlib.sha256(ledger_file.read_bytes()).hexdigest()}
    stored.write_text(json.dumps(document | {"sha256": digests}), encoding="utf-8")


@needs_node
def test_an_audit_replaced_after_the_plan_is_never_attested_from(target):
    old = first(target, [], [unit("app.py"), unit("lib.py"), unit("far.py")], [])
    target.commit({"lib.py": "print(4)\n"})
    plan = planned(target, old, [])
    recorded(target.out / f"run-{plan['tree']}", plan["profile"], [], [unit("lib.py")])
    replaced(target, old)
    refused = attested(target, old, [])
    assert (refused.returncode, "holds no binding" in refused.stderr) == (2, True), refused.stderr


@needs_node
def test_an_audit_replaced_after_a_newer_one_rested_on_it_carries_nothing(target):
    oldest, newer = first_two(target)
    target.commit({"far.py": "print(5)\n"})
    planned(target, newer, [])
    replaced(target, oldest)
    refused = target.prepare("--carry", newer)
    assert (refused.returncode, f"the audit of {oldest} was replaced" in refused.stderr) == (2, True), refused.stderr


@needs_node
def test_an_audit_a_newer_one_rested_on_never_drops_out_of_the_chain(target):
    oldest, middle = first_two(target)
    target.commit({"lib.py": "print(6)\n"})
    newest = audit(target, middle, [], [unit("lib.py")], [])["tree"]
    target.commit({"far.py": "print(5)\n"})
    for path in (target.out / f"attestation-{middle}.json", target.out / f"run-{middle}" / "audit-binding.json"):
        document = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({key: document[key] for key in document if key not in {"carry", "sources"}}), encoding="utf-8")
    refused = target.prepare("--carry", newest)
    assert (refused.returncode, f"the audit of {oldest} was replaced or left out" in refused.stderr) == (2, True), refused.stderr


@needs_node
def test_only_a_full_audit_of_another_tree_with_the_same_profile_is_carried(target):
    old = first(target, [], [unit("app.py"), unit("lib.py"), unit("far.py")], [])
    assert "never carries from its own tree" in target.prepare("--carry", old).stderr
    target.commit({"lib.py": "print(4)\n"})
    assert "attests no full audit" in target.prepare("--carry", old, "--profile", "deep").stderr
    assert "wants the full id" in target.prepare("--carry", "../out").stderr
    assert "wants the full id" in target.prepare("--carry", old[:12]).stderr
    unknown = target.git("rev-parse", "HEAD~2^{tree}").strip()
    assert target.prepare("--carry", unknown).returncode == 2
    (target.out / f"attestation-{old}.json").write_text("[]", encoding="utf-8")
    assert "is no attestation to carry from" in target.prepare("--carry", old).stderr


def ungraded() -> str:
    return json.dumps([{key: value for key, value in record("confirmed", "e" * 64, "low").items() if key != "severity"}])


@needs_node
@pytest.mark.parametrize(
    ("part", "text"),
    [*(("coverage-ledger.json", text) for text in ("[{}]", "3", "null", "[" * 100_000)), ("findings.json", ungraded())],
    ids=["empty-entry", "number", "null", "too-deep", "no-severity"],
)
def test_a_damaged_file_an_attestation_names_is_a_usage_error(target, part, text):
    old = first(target, [], [unit("app.py"), unit("lib.py"), unit("far.py")], [])
    target.commit({"lib.py": "print(4)\n"})
    stored = target.out / f"attestation-{old}.json"
    document = json.loads(stored.read_text(encoding="utf-8"))
    (target.out / f"run-{old}" / part).write_text(text, encoding="utf-8")
    digests = document["sha256"] | {part: hashlib.sha256(text.encode()).hexdigest()}
    stored.write_text(json.dumps(document | {"sha256": digests}), encoding="utf-8")
    refused = target.prepare("--carry", old)
    assert refused.returncode == 2
    assert f"the audit of {old} is no attestation to carry from" in refused.stderr


@needs_node
def test_an_attestation_that_carried_from_no_tree_id_is_a_usage_error(target):
    old = first(target, [], [unit("app.py"), unit("lib.py"), unit("far.py")], [])
    target.commit({"lib.py": "print(4)\n"})
    stored = target.out / f"attestation-{old}.json"
    stored.write_text(json.dumps(json.loads(stored.read_text(encoding="utf-8")) | {"carry": 5}), encoding="utf-8")
    refused = target.prepare("--carry", old)
    assert refused.returncode == 2
    assert "is no attestation to carry from" in refused.stderr


@needs_node
def test_an_attestation_that_hides_where_it_carried_from_carries_nothing(target):
    old = first(target, [], [unit("app.py"), unit("lib.py"), unit("far.py")], [])
    target.commit({"lib.py": "print(4)\n"})
    newer = audit(target, old, [], [unit("lib.py")], [])
    target.commit({"far.py": "print(5)\n"})
    planned(target, newer["tree"], [])
    hidden = {key: value for key, value in newer.items() if key != "carry"}
    (target.out / f"attestation-{newer['tree']}.json").write_text(json.dumps(hidden), encoding="utf-8")
    refused = target.prepare("--carry", newer["tree"])
    assert refused.returncode == 2
    assert "is no attestation to carry from" in refused.stderr


@needs_node
def test_an_attestation_that_carried_answers_no_request_that_does_not(target):
    old = first(target, [], [unit("app.py"), unit("lib.py"), unit("far.py")], [])
    target.commit({"lib.py": "print(4)\n"})
    document = audit(target, old, [], [unit("lib.py")], [])
    assert json.loads(target.prepare("--carry", old).stdout) == document
    plain = target.prepare()
    assert plain.returncode == 2
    assert "holds no binding" in plain.stderr
