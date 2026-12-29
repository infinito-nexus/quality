from dataclasses import replace

import pytest

from quality.bots.automerge.offline import Workflows, workflows_of
from quality.bots.automerge.online import policy_hits
from quality.bots.online import Connection, online_outcome, remote_of
from quality.bots.protection import ACTOR_BYPASS, ADMIN_BYPASS, NO_CHECKS
from quality.ruledata import load
from tests.unit.bots.automerge.support import (
    APPROVED,
    GATE,
    LABELED,
    OWNERS,
    PIN,
    PINNED,
    WORKFLOW,
    Side,
    job_of,
    workflow,
)
from tests.unit.bots.support import (
    NOT_FOUND,
    REPO,
    RULES,
    SLUG,
    catalogue,
    fake_github,
    variant,
)
from tests.unit.bots.test_online import empty_outcome

FORBIDDEN = {"status": 403, "body": {"message": "Resource not accessible by integration"}}
OPEN_PULLS = f"GET {REPO}/pulls?per_page=100&page=1"
EVENTS = f"GET {REPO}/issues/32/events?per_page=100&page=1"
LATER_EVENTS = f"GET {REPO}/issues/32/events?per_page=100&page=2"
CHECK_RUNS = f"GET {REPO}/commits/93157e479d74f76dea57c714b34c02afe57de8ca/check-runs?per_page=100"
BRANCH = f"GET {REPO}/branches/main"
BRANCH_RULES = f"GET {REPO}/rules/branches/main?per_page=100"
RULESET = f"GET {REPO}/rulesets/14599459"
OPERATOR = "kevinveenbirkenbach"
LABEL = "operator-approved"
CHECK_APP = 15368
APP_ACTOR = {"actor_id": 5, "actor_type": "Integration", "bypass_mode": "always"}
UNCHECKED = {"enabled": False, "required_status_checks": {"checks": [], "contexts": [], "enforcement_level": "off"}}
CHECKED_RULE = {
    "type": "required_status_checks",
    "ruleset_source_type": "Repository",
    "ruleset_id": 14599459,
    "parameters": {"required_status_checks": [{"context": "test", "integration_id": CHECK_APP}]},
}
DELETION_RULE = {"type": "deletion", "ruleset_source_type": "Repository", "ruleset_id": 14599459}
APP_STEP = {"env": {"GH_TOKEN": "${{ steps.app-token.outputs.token }}"}, "run": PINNED}
USER_STEP = {"env": {"GH_TOKEN": "${{ secrets.OPERATOR_TOKEN }}"}, "run": PINNED}
TOKEN = "${{ secrets.PAT }}"
NO_WORKFLOWS = Workflows({}, {}, None)


def answer(body) -> dict:
    return {"status": 200, "body": body}


def protection(level: str) -> dict:
    checks = {"checks": [{"app_id": CHECK_APP, "context": "test"}], "contexts": ["test"], "enforcement_level": level}
    return {"name": "main", "protected": True, "protection": {"enabled": True, "required_status_checks": checks}}


def merging(*steps: dict) -> Workflows:
    return workflows_of(catalogue().auto_merge, Side({"CODEOWNERS": OWNERS, WORKFLOW: workflow(LABELED, job_of(APPROVED, *steps))}), False)


def checked(changes: dict, workflows: Workflows, rule: str) -> tuple:
    """
    Args:
        changes: Request key to the response that replaces the recorded one.
        workflows: What the workflows of the checked side do.
        rule: Id of the only rule that runs.

    Returns:
        ((path, reason) per finding, the notes without their prefix).
    """
    github, _transport = fake_github(variant(changes))
    hits, notes = policy_hits(load(RULES).select([rule]), github, remote_of(github, SLUG), catalogue().auto_merge, workflows)
    found = [(hit.path.removeprefix(f"github.com/{SLUG}/"), hit.value) for hit in hits]
    return found, [note.removeprefix(f"not_covered: {rule}: ") for note in notes]


def labeled(login: str, label: str) -> dict:
    return {"event": "labeled", "label": {"name": label}, "actor": {"login": login}, "created_at": "2026-12-22T16:17:10Z"}


def pull_with(label: str) -> dict:
    return answer([{"number": 32, "labels": [{"name": label}]}])


def test_online_outcome_judges_the_workflows_of_the_checked_side():
    unprotected = {BRANCH: answer({"protected": False, "protection": UNCHECKED}), BRANCH_RULES: answer([])}
    github, _transport = fake_github(variant(unprotected))
    connection = Connection(github, remote_of(github, SLUG), catalogue())
    outcomes = [
        online_outcome(replace(empty_outcome(), workflows=side), connection, str(RULES), [PIN], True)
        for side in ((), (NO_WORKFLOWS,), (merging(APP_STEP),))
    ]
    assert [[hit.rule.id for hit in outcome.findings] for outcome in outcomes] == [[], [], [PIN]]


def test_label_set_by_another_than_the_operator_is_reported():
    changes = {OPEN_PULLS: pull_with(LABEL), EVENTS: answer([labeled(OPERATOR, LABEL)])}
    assert checked(changes, NO_WORKFLOWS, GATE) == ([], [])
    changes[EVENTS] = answer([labeled(OPERATOR, LABEL), {"event": "closed"}, labeled("dependabot[bot]", LABEL), labeled(OPERATOR, "bug")])
    assert checked(changes, NO_WORKFLOWS, GATE) == ([("pull/32", "label set by dependabot[bot]")], [])


def test_label_event_on_a_later_page_decides():
    pages = {EVENTS: answer([labeled(OPERATOR, LABEL)] * 100), LATER_EVENTS: answer([labeled("other", LABEL)])}
    assert checked({OPEN_PULLS: pull_with(LABEL), **pages}, NO_WORKFLOWS, GATE) == ([("pull/32", "label set by other")], [])


def test_pull_request_without_the_label_is_not_asked_about():
    assert checked({OPEN_PULLS: pull_with("bug")}, NO_WORKFLOWS, GATE) == ([], [])


def test_label_that_cannot_be_traced_is_not_covered():
    changes = {OPEN_PULLS: pull_with(LABEL), EVENTS: answer([labeled("someone", "bug")])}
    assert checked(changes, NO_WORKFLOWS, GATE) == ([], ["pull request 32: no labeled event of the label on the pull request"])
    changes[EVENTS] = FORBIDDEN
    assert checked(changes, NO_WORKFLOWS, GATE) == ([], [f"pull request 32: GitHub answered 403 for GET {REPO}/issues/32/events"])
    assert checked({OPEN_PULLS: FORBIDDEN}, NO_WORKFLOWS, GATE) == ([], [f"pull requests: GitHub answered 403 for GET {REPO}/pulls"])


def test_merge_before_the_checks_ran_is_held_back_only_by_required_checks():
    unchecked = answer({"total_count": 0, "check_runs": []})
    approved = {OPEN_PULLS: pull_with(LABEL), EVENTS: answer([labeled(OPERATOR, LABEL)]), CHECK_RUNS: unchecked}
    unprotected = {BRANCH: answer({"name": "main", "protected": False, "protection": UNCHECKED}), BRANCH_RULES: answer([])}
    assert checked({**approved, **unprotected}, merging(APP_STEP), PIN) == ([("tree/main", NO_CHECKS)], [])
    assert checked({**approved, **unprotected, BRANCH: answer(protection("everyone"))}, merging(APP_STEP), PIN) == ([], [])


def test_repository_that_merges_nothing_needs_no_required_checks():
    assert checked({}, merging({"run": "true"}), PIN) == ([], [])


@pytest.mark.parametrize("rules", [[], [DELETION_RULE], [{**CHECKED_RULE, "parameters": {"required_status_checks": []}}]])
def test_ruleset_without_a_status_check_holds_back_nothing(rules: list):
    changes = {BRANCH: answer({"protected": True, "protection": UNCHECKED}), BRANCH_RULES: answer(rules)}
    assert checked(changes, merging(APP_STEP), PIN) == ([("tree/main", NO_CHECKS)], [])


@pytest.mark.parametrize(
    ("steps", "level", "problems"),
    [
        ((APP_STEP,), "everyone", []),
        ((USER_STEP,), "everyone", []),
        ((APP_STEP,), "non_admins", []),
        ((USER_STEP,), "non_admins", [("tree/main", ADMIN_BYPASS)]),
        ((APP_STEP, USER_STEP), "non_admins", [("tree/main", ADMIN_BYPASS)]),
    ],
)
def test_administrator_bypasses_protection_that_spares_administrators(steps: tuple, level: str, problems: list):
    changes = {BRANCH: answer(protection(level)), BRANCH_RULES: answer([])}
    assert checked(changes, merging(*steps), PIN) == (problems, [])


@pytest.mark.parametrize(
    ("step", "actors", "bypassed"),
    [
        (APP_STEP, [], False),
        (APP_STEP, ["Integration"], True),
        (APP_STEP, ["RepositoryRole", "DeployKey"], False),
        (USER_STEP, ["RepositoryRole"], True),
        (USER_STEP, ["OrganizationAdmin", "Team"], True),
        (USER_STEP, ["DeployKey"], False),
    ],
)
def test_bypass_actor_of_the_ruleset_with_the_checks_is_reported(step: dict, actors: list, bypassed: bool):
    listed = [{"actor_id": 5, "actor_type": actor, "bypass_mode": "pull_request"} for actor in actors]
    changes = {
        BRANCH: answer({"protected": True, "protection": UNCHECKED}),
        BRANCH_RULES: answer([DELETION_RULE, CHECKED_RULE]),
        RULESET: answer({"id": 14599459, "enforcement": "active", "bypass_actors": listed}),
    }
    assert checked(changes, merging(step), PIN) == ([("tree/main", ACTOR_BYPASS)] if bypassed else [], [])


def ruled(check: dict, *actors: dict) -> dict:
    """
    Args:
        check: The only check a ruleset requires.
        actors: Who may bypass it.

    Returns:
        The responses that tell about the ruleset.
    """
    rule = {**CHECKED_RULE, "parameters": {"required_status_checks": [check]}}
    return {BRANCH_RULES: answer([rule]), RULESET: answer({"id": 14599459, "enforcement": "active", "bypass_actors": list(actors)})}


@pytest.mark.parametrize("app", [CHECK_APP, 77, None, -1])
@pytest.mark.parametrize("name", ["test", "lint"])
def test_check_that_one_place_lets_pass_is_held_by_another_that_requires_it_too(name: str, app: int | None):
    check = {"context": name, "integration_id": app}
    spared = {BRANCH: answer(protection("non_admins")), **ruled(check)}
    problems = [] if check == {"context": "test", "integration_id": CHECK_APP} else [("tree/main", ADMIN_BYPASS)]
    assert checked(spared, merging(USER_STEP), PIN) == (problems, [])
    bypassed = {BRANCH: answer(protection("everyone")), **ruled(check, APP_ACTOR)}
    problems = [] if name == "test" and app != 77 else [("tree/main", ACTOR_BYPASS)]
    assert checked(bypassed, merging(APP_STEP), PIN) == (problems, [])


def test_check_that_branch_protection_only_names_may_come_from_any_app():
    named = protection("everyone")
    del named["protection"]["required_status_checks"]["checks"]
    assert checked({BRANCH: answer(named), BRANCH_RULES: answer([])}, merging(APP_STEP), PIN) == ([], [])
    changes ={BRANCH: answer(named), **ruled({"context": "test", "integration_id": CHECK_APP}, APP_ACTOR)}
    assert checked(changes, merging(APP_STEP), PIN) == ([("tree/main", ACTOR_BYPASS)], [])


def test_unreadable_protection_is_not_covered_and_never_a_pass():
    ruled = {BRANCH: answer({"protected": True, "protection": UNCHECKED}), BRANCH_RULES: answer([CHECKED_RULE])}
    hidden = {**ruled, RULESET: answer({"id": 14599459, "enforcement": "active", "current_user_can_bypass": "never"})}
    note = "main: GitHub shows the bypass actors of ruleset 14599459 only to a token with write access"
    assert checked(hidden, merging(APP_STEP), PIN) == ([], [note])
    refused = [f"main: GitHub answered 403 for GET {REPO}/rulesets/14599459"]
    assert checked({**ruled, RULESET: FORBIDDEN}, merging(APP_STEP), PIN) == ([], refused)
    refused = [f"main: GitHub answered 403 for GET {REPO}/branches/main", f"main: GitHub answered 404 for GET {REPO}/rules/branches/main"]
    assert checked({BRANCH: FORBIDDEN, BRANCH_RULES: NOT_FOUND}, merging(APP_STEP), PIN) == ([], refused)


@pytest.mark.parametrize(
    ("job", "steps", "user"),
    [
        ({"env": {"GH_TOKEN": TOKEN}}, [{"run": PINNED}], True),
        ({}, [{"env": {"GH_TOKEN": TOKEN}, "run": PINNED}], True),
        ({}, [{"run": f"GH_TOKEN={TOKEN} {PINNED}"}], True),
        ({}, [{"uses": "x/pr-merge@v1", "with": {"token": TOKEN}}], True),
        ({}, [{"run": f'echo "GH_TOKEN={TOKEN}" >> "$GITHUB_ENV"'}, {"run": PINNED}], True),
        ({}, [{"env": {"PAT": TOKEN}, "run": 'gh auth login --with-token <<< "$PAT"'}, {"run": PINNED}], True),
        ({}, [{"run": f"docker login -p {TOKEN}"}, {"run": PINNED}], False),
        ({}, [{"run": PINNED}, {"env": {"PAT": TOKEN}, "run": 'gh auth login --with-token <<< "$PAT"'}], False),
        ({}, [{"run": f"echo secrets.PAT\n{PINNED}"}], False),
    ],
)
def test_step_that_can_have_a_secret_of_its_own_counts_as_a_user(job: dict, steps: list, user: bool):
    text = workflow(LABELED, {**job_of(APPROVED, *steps), **job})
    for given, expected in ((text, user), (text.replace("secrets.PAT", "secrets.GITHUB_TOKEN"), False)):
        found = workflows_of(catalogue().auto_merge, Side({"CODEOWNERS": OWNERS, WORKFLOW: given}), False)
        assert [step.user for step in found.merging[WORKFLOW]] == [expected]
