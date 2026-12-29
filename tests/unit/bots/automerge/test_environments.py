import pytest

from quality.bots.automerge.offline import Workflows, workflows_of
from quality.bots.environments import (
    BRANCH_ONLY,
    NO_POLICY,
    OPEN_POLICY,
    PROTECTED_ONLY,
    Use,
)
from tests.unit.bots.automerge.support import OWNERS, POLICY, WORKFLOW, Side, workflow
from tests.unit.bots.automerge.test_online import FORBIDDEN, answer, checked
from tests.unit.bots.support import REPO, catalogue

ENVIRONMENTS = f"GET {REPO}/environments?per_page=100&page=1"
POLICIES = f"GET {REPO}/environments/release/deployment-branch-policies?per_page=100&page=1"
SECRETS = f"GET {REPO}/environments/release/secrets?per_page=1"
BRANCH = f"GET {REPO}/branches/main"
BRANCH_RULES = f"GET {REPO}/rules/branches/main?per_page=100"
PROTECTED = {"protected_branches": True, "custom_branch_policies": False}
CUSTOM = {"protected_branches": False, "custom_branch_policies": True}
TAG_PUSH = {"push": {"tags": ["v*.*.*"]}}
BRANCH_PUSH = {"push": {"branches": ["main"]}}
OIDC = {"id-token": "write"}
WHERE = "settings/environments/release"


def release(events, **job) -> Workflows:
    """
    Args:
        events: The value of `on:`.
        job: What the only job sets besides its environment.

    Returns:
        What a workflow with that job does.
    """
    text = workflow(events, {"environment": "release", "steps": [{"run": "true"}], **job})
    return workflows_of(catalogue().auto_merge, Side({"CODEOWNERS": OWNERS, WORKFLOW: text}), False)


def environment(policy) -> dict:
    return {ENVIRONMENTS: answer({"total_count": 1, "environments": [{"name": "release", "deployment_branch_policy": policy}]})}


def policies(*pairs: tuple) -> dict:
    return {POLICIES: answer({"total_count": len(pairs), "branch_policies": [{"name": name, "type": kind} for name, kind in pairs]})}


def secrets(count: int) -> dict:
    return {SECRETS: answer({"total_count": count, "secrets": []})}


def test_recorded_quality_repository_has_an_effective_policy():
    assert checked({}, release(TAG_PUSH, environment={"name": "pypi"}, permissions=OIDC), POLICY) == ([], [])


@pytest.mark.parametrize(
    ("workflows", "count", "problems"),
    [
        (release(BRANCH_PUSH), 0, []),
        (release(BRANCH_PUSH), 2, [(WHERE, NO_POLICY)]),
        (release(BRANCH_PUSH, permissions=OIDC), 0, [(WHERE, NO_POLICY)]),
        (release(TAG_PUSH, permissions="write-all"), 0, [(WHERE, NO_POLICY)]),
        (release(BRANCH_PUSH, permissions={"contents": "read"}), 0, []),
        (release(BRANCH_PUSH, environment={"name": "Release"}, permissions=OIDC), 0, [(WHERE, NO_POLICY)]),
        (release(BRANCH_PUSH, environment="${{ inputs.target }}", permissions=OIDC), 0, [(WHERE, NO_POLICY)]),
        (release(BRANCH_PUSH, environment="other", permissions=OIDC), 0, []),
    ],
)
def test_environment_without_policy_is_reported_when_it_guards_something(workflows: Workflows, count: int, problems: list):
    assert checked({**environment(None), **secrets(count)}, workflows, POLICY) == (problems, [])


def test_workflow_permissions_count_for_a_job_without_its_own():
    jobs = workflow(BRANCH_PUSH, {"environment": "release"}, {"environment": "other", "permissions": {}})
    text = f"permissions:\n  id-token: write\n{jobs}"
    found = workflows_of(catalogue().auto_merge, Side({"CODEOWNERS": OWNERS, WORKFLOW: text}), False)
    assert found.uses == {"release": Use(True, False), "other": Use(False, False)}


@pytest.mark.parametrize(
    ("events", "jobs", "use"),
    [
        (BRANCH_PUSH, [{"permissions": OIDC}], Use(True, False)),
        (BRANCH_PUSH, [{"permissions": OIDC}, {}, {}], Use(True, False)),
        (BRANCH_PUSH, [{}, {}], Use(False, False)),
        (BRANCH_PUSH, [{"permissions": OIDC}, {"permissions": {"contents": "read"}}, {}], Use(False, False)),
        (TAG_PUSH, [{}, {}], Use(False, True)),
        (TAG_PUSH, [{"permissions": OIDC}, {}], Use(True, True)),
        (TAG_PUSH, [{}, {"if": "github.ref_type == 'branch'"}, {}], Use(False, False)),
    ],
)
def test_called_workflow_has_what_its_caller_has_over_any_number_of_calls(events: dict, jobs: list, use: Use):
    names = [WORKFLOW, *(f".github/workflows/called{place}.yml" for place in range(len(jobs)))]
    calls = [{"uses": f"./{name}", **job} for name, job in zip(names[1:], jobs, strict=True)]
    starts = [events, *[{"workflow_call": None}] * len(jobs)]
    texts = [workflow(start, job) for start, job in zip(starts, [*calls, {"environment": "release"}], strict=True)]
    files = dict(zip(names, texts, strict=True))
    assert workflows_of(catalogue().auto_merge, Side({"CODEOWNERS": OWNERS, **files}), False).uses == {"release": use}


@pytest.mark.parametrize(("condition", "tags"), [("${{ github.ref_type == 'branch' }}", False), (" github.ref_type == 'branch' ", False), ("${{ github.ref_type == 'branch' }}\n", True)])
def test_condition_with_a_blank_around_its_braces_is_always_true(condition: str, tags: bool):
    text = workflow(TAG_PUSH, {"if": condition, "environment": "release"})
    assert workflows_of(catalogue().auto_merge, Side({"CODEOWNERS": OWNERS, WORKFLOW: text}), False).uses == {"release": Use(False, tags)}


def test_workflows_that_call_each_other_end():
    text = workflow({"workflow_call": None}, {"uses": f"./{WORKFLOW}"}, {"environment": "release"})
    assert workflows_of(catalogue().auto_merge, Side({"CODEOWNERS": OWNERS, WORKFLOW: text}), False).uses == {"release": Use(False, False)}


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {BRANCH: answer({"name": "main", "protected": True})},
        {BRANCH_RULES: answer([{"type": "deletion", "ruleset_id": 1}])},
        {BRANCH: FORBIDDEN, BRANCH_RULES: FORBIDDEN},
    ],
)
def test_protected_branches_policy_never_guards_whatever_the_branches_have(changes: dict):
    assert checked({**environment(PROTECTED), **changes}, release(BRANCH_PUSH, permissions=OIDC), POLICY) == ([(WHERE, PROTECTED_ONLY)], [])
    assert checked({**environment(PROTECTED), **secrets(1), **changes}, release(BRANCH_PUSH), POLICY) == ([(WHERE, PROTECTED_ONLY)], [])


def test_protected_branches_policy_matters_only_for_a_guarded_environment():
    assert checked({**environment(PROTECTED), **secrets(0)}, release(BRANCH_PUSH), POLICY) == ([], [])


@pytest.mark.parametrize(
    ("policy", "listed", "tagged", "branched"),
    [
        (PROTECTED, (), [(WHERE, BRANCH_ONLY)], [(WHERE, PROTECTED_ONLY)]),
        (CUSTOM, (("main", "branch"),), [(WHERE, BRANCH_ONLY)], []),
        (CUSTOM, (("main", "branch"), ("v*.*.*", "tag")), [], []),
        (CUSTOM, (("v*.*.*", "tag"),), [], []),
    ],
)
def test_tag_push_release_needs_a_tag_policy(policy: dict, listed: tuple, tagged: list, branched: list):
    changes = {**environment(policy), **policies(*listed)}
    assert checked(changes, release(TAG_PUSH, permissions=OIDC), POLICY) == (tagged, [])
    assert checked(changes, release(BRANCH_PUSH, permissions=OIDC), POLICY) == (branched, [])


def test_job_that_no_tag_starts_needs_no_tag_policy():
    changes = {**environment(CUSTOM), **policies(("main", "branch"))}
    workflows = release({"push": {"tags": ["v*"], "branches": ["main"]}}, **{"if": "github.ref_type == 'branch'"})
    assert checked(changes, workflows, POLICY) == ([], [])


@pytest.mark.parametrize("pattern", ["*", "**", "**/*"])
def test_pattern_that_matches_every_ref_restricts_nothing(pattern: str):
    changes = {**environment(CUSTOM), **policies(("main", "branch"), (pattern, "branch"))}
    assert checked(changes, release(BRANCH_PUSH, permissions=OIDC), POLICY) == ([(WHERE, OPEN_POLICY)], [])
    assert checked({**changes, **secrets(0)}, release(BRANCH_PUSH), POLICY) == ([], [])


def test_unreadable_environment_data_is_not_covered_and_never_a_pass():
    guarded = release(BRANCH_PUSH, permissions=OIDC)
    refused = f"GitHub answered 403 for GET {REPO}"
    assert checked({ENVIRONMENTS: FORBIDDEN}, guarded, POLICY) == ([], [f"environments: {refused}/environments"])
    assert checked({**environment(None), SECRETS: FORBIDDEN}, release(BRANCH_PUSH), POLICY) == (
        [],
        [f"release: {refused}/environments/release/secrets"],
    )
    assert checked({**environment(CUSTOM), POLICIES: FORBIDDEN}, guarded, POLICY) == (
        [],
        [f"release: {refused}/environments/release/deployment-branch-policies"],
    )
    assert checked({**environment(PROTECTED), SECRETS: FORBIDDEN}, release(BRANCH_PUSH), POLICY) == (
        [],
        [f"release: {refused}/environments/release/secrets"],
    )
