from rundir import VERDICTS, states
from scope import UNSCANNED, Usage

RECON = 4
HUNTERS = 1
CRITICS = {"quick": 1, "standard": 2, "deep": 2}
VERIFIERS = {"quick": 1, "standard": 2, "deep": 2}
SINGLE_PASS = 1


def funded(plan: dict) -> None:
    """
    Args:
        plan: The derived plan.

    Raises:
        Usage when the budget is below the calls upstream reserves and
        HUNTERS beside them: the RECON calls, the profile's CRITICS and its
        VERIFIERS for every MEDUSA finding, at least one. A smaller budget
        forces one verifier to judge several candidates or reads nothing. A
        file MEDUSA never reads claims no hole and takes no verifier.
    """
    claims = sum(seed["rule"] != UNSCANNED for seed in plan["seeds"])
    each = VERIFIERS[plan["profile"]]
    needed = RECON + HUNTERS + CRITICS[plan["profile"]] + max(SINGLE_PASS, each * claims)
    if plan["budget"] < needed:
        raise Usage(
            f"--budget {plan['budget']} is below the {needed} agent invocations a {plan['profile']} audit of {claims} MEDUSA findings reserves:"
            f" {RECON} reconnaissance, {HUNTERS} hunter, {CRITICS[plan['profile']]} critic, {each} verifier per finding"
        )


def agents(ledger: list) -> set[str]:
    """
    Returns:
        Every agent id a unit, an archived attempt or a check of the ledger
        names.
    """
    owners = [owner for state in states(ledger) for owner in (state, *state["local_checks"])]
    return {owner["agent_id"] for owner in owners if owner["agent_id"] is not None}


def staffed(plan: dict, invocations: int, findings: list, ledger: list, rooted: set[str]) -> None:
    """
    Args:
        plan: The derived plan.
        invocations: The agent invocations the run claims.
        findings: The validated findings.
        ledger: The validated coverage ledger.
        rooted: The agents that own a directory of the run.

    Raises:
        Usage when the run claims more agent invocations than the budget,
        fewer than the agents its ledger and its directories name, or fewer
        than its records take: the RECON calls, the owners of its units and
        archived attempts as hunters, the profile's CRITICS and a
        fresh verifier per record, a second one for a confirmed record of
        every profile but quick. Only the record of a file MEDUSA never
        reads needs none, unless it confirms a hole.
    """
    if invocations > plan["budget"]:
        raise Usage(f"{invocations} agent invocations exceed the budget of {plan['budget']}")
    named = rooted | agents(ledger)
    if invocations < len(named):
        raise Usage(f"{invocations} agent invocations are fewer than the {len(named)} agents the run names")
    unread = {seed["fingerprint"] for seed in plan["seeds"] if seed["rule"] == UNSCANNED}
    passes = dict.fromkeys(VERDICTS, SINGLE_PASS) | {"confirmed": VERIFIERS[plan["profile"]]}
    verifiers = sum(passes[item["verdict"]] for item in findings if item["verdict"] == "confirmed" or item["fingerprint"] not in unread)
    hunters = len({state["agent_id"] for state in states(ledger)} - {None})
    needed = RECON + hunters + CRITICS[plan["profile"]] + verifiers
    if invocations < needed:
        raise Usage(f"{invocations} agent invocations are fewer than the {needed} its records take at profile {plan['profile']}: {RECON} reconnaissance, {hunters} hunter, {CRITICS[plan['profile']]} critic, {verifiers} verifier")
