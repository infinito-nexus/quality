import json

import pytest

from tests.skills.audit.support import (
    HIGH,
    SEEDED,
    archived,
    audited,
    ledger,
    needs_node,
    prepared,
    record,
    recorded,
    seed_print,
)

LOW = record("confirmed", "audit:echo", "low")
TWIN = HIGH | {"path": "lib.py"}


def hole(target) -> None:
    target.commit({"app.py": f"print(1)\n{SEEDED}\n", "lib.py": f"print(2)\n{SEEDED}\n"})


@pytest.mark.parametrize(
    ("profile", "findings", "enough"),
    [("quick", [], 7), ("quick", [HIGH, TWIN], 8), ("standard", [HIGH, TWIN], 11), ("deep", [HIGH, TWIN], 11)],
    ids=["quick-no-seed", "quick", "standard", "deep"],
)
def test_a_budget_below_a_verifier_per_seed_starts_no_audit(target, profile, findings, enough):
    hole(target)
    target.budget = str(enough - 1)
    small = target.prepare("--profile", profile, findings=findings)
    assert small.returncode == 2
    assert f"--budget {enough - 1} is below the {enough} agent invocations" in small.stderr
    assert not list(target.out.glob("run-*"))
    target.budget = str(enough)
    plan = target.prepare("--profile", profile, findings=findings)
    assert plan.returncode == 0, plan.stderr
    assert len(json.loads(plan.stdout)["seeds"]) == len(findings)


def test_a_file_medusa_never_reads_raises_no_budget(target):
    target.commit({"app.py": "print(2)\n", "site.conf.j2": "token {{ token }}\n", "mail.conf.j2": "to {{ to }}\n"})
    target.missed = ["site.conf.j2", "mail.conf.j2"]
    target.budget = "7"
    plan = target.prepare()
    assert plan.returncode == 0, plan.stderr
    assert len(json.loads(plan.stdout)["seeds"]) == 2


def attested(target, invocations: int) -> tuple[int, str]:
    result = target.attest(str(invocations))
    return result.returncode, result.stderr


@needs_node
def test_invocations_stay_between_what_the_records_take_and_the_budget(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    prepared(target, [LOW, record("confirmed", "audit:other", "low")], ledger(["app.py"]))
    few, many = attested(target, 7), attested(target, 13)
    assert (few[0], many[0]) == (2, 2)
    assert "7 agent invocations are fewer than the 8 its records take" in few[1]
    assert "13 agent invocations exceed the budget of 12" in many[1]
    assert [attested(target, count)[0] for count in (8, 12)] == [0, 0]


@needs_node
def test_a_confirmed_record_takes_a_second_verifier_past_quick(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    options = ("--profile", "standard")
    plan = json.loads(target.prepare(*options).stdout)
    run = target.out / f"run-{plan['tree']}"
    recorded(run, plan["profile"], [LOW], ledger(["app.py"]))
    counters = ("--tokens", "1", "--minutes", "1", *options)
    results = {count: target.run(*target.shared("attest", []), "--invocations", count, *counters) for count in ("8", "9")}
    assert "fewer than the 9 its records take at profile standard" in results["8"].stderr
    assert (results["8"].returncode, results["9"].returncode) == (2, 0)


@needs_node
def test_invocations_below_the_agents_the_run_names_are_refused(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    [unit] = ledger(["app.py"])
    unit["local_checks"].append(unit["local_checks"][0] | {"agent_id": "checker-1"})
    run = prepared(target, [LOW], [unit, archived("covered")])
    for number in range(7):
        (run / "agents" / f"verifier-{number}").mkdir(parents=True)
    (run / "agents" / "hunter-1").mkdir()
    (run / "agents" / "notes.md").write_text("no agent\n", encoding="utf-8")
    few = attested(target, 9)
    assert few[0] == 2
    assert "9 agent invocations are fewer than the 10 agents the run names" in few[1]
    assert attested(target, 10)[0] == 1


@needs_node
@pytest.mark.parametrize(("budget", "code"), [(8, 2), (9, 1)], ids=["below", "enough"])
def test_a_run_whose_budget_never_funded_its_seeds_does_not_attest(target, budget, code):
    hole(target)
    options, target.budget = ("--profile", "standard"), "9"
    plan = json.loads(target.prepare(*options, findings=[HIGH]).stdout)
    run = target.out / f"run-{plan['tree']}"
    recorded(run, plan["profile"], [record("rejected", seed_print(HIGH))], ledger(["app.py", "lib.py"]))
    marker = run / "audit-binding.json"
    marker.write_text(json.dumps(json.loads(marker.read_text(encoding="utf-8")) | {"budget": budget}), encoding="utf-8")
    target.budget = str(budget)
    result = target.run(*target.shared("attest", [HIGH]), "--invocations", "8", "--tokens", "1", "--minutes", "1", *options)
    assert result.returncode == code, result.stderr


@needs_node
def test_an_agents_folder_that_is_a_link_is_refused(target, tmp_path):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    run = prepared(target, [LOW], ledger(["app.py"]))
    (run / "agents").symlink_to(tmp_path)
    refused = attested(target, 8)
    assert refused[0] == 2
    assert "agents is no directory of its own" in refused[1]


@needs_node
def test_a_stored_attestation_below_the_floor_is_refused_on_reuse(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    seed = HIGH | {"severity": "low"}
    result = audited(target, [record("confirmed", seed_print(seed), "low")], ledger(["app.py"]), findings=[seed])
    document = json.loads(result.stdout)
    (target.out / f"attestation-{document['tree']}.json").write_text(json.dumps(document | {"invocations": 1}), encoding="utf-8")
    again = target.prepare(findings=[seed])
    assert again.returncode == 2
    assert "1 agent invocations are fewer than the 7" in again.stderr
