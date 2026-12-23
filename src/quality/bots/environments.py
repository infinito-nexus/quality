import re
from dataclasses import dataclass
from urllib.parse import quote

from quality.bots.automerge.conditions import Facts, may_hold, quoted
from quality.bots.automerge.triggers import EVENT_NAME
from quality.bots.github import read, read_all
from quality.embedded.workflow import mapping_items, mapping_value, scalar
from quality.ruledata import require

LOCAL = "./"
TAG = "tag"
TAG_PUSH = Facts({EVENT_NAME: quoted("push"), "github.ref_type": quoted(TAG)}, frozenset())
ANY_REF = re.compile(r"[*/]+")
NO_POLICY = "it has a secret or an OIDC job but no deployment policy"
UNPROTECTED = "only protected branches may deploy to it, but the default branch is not protected, so every branch may"
OPEN_POLICY = "it has a secret or an OIDC job and its deployment policy allows every branch or tag"
BRANCH_ONLY = "a tag-push workflow uses it, but its deployment policy allows branches only"


@dataclass(frozen=True)
class Use:
    """
    Args:
        oidc: True when a job with `id-token: write` uses the environment.
        tags: True when a job uses it that a pushed tag starts.
    """

    oidc: bool
    tags: bool

    def joined(self, other: "Use") -> "Use":
        return Use(self.oidc or other.oidc, self.tags or other.tags)


UNUSED = Use(False, False)


def grants_oidc(root, job) -> bool | None:
    """
    Returns:
        Whether the job, or the workflow when the job sets no permissions,
        grants `id-token: write`; None when neither sets any.
    """
    own = mapping_value(job, "permissions")
    permissions = mapping_value(root, "permissions") if own is None else own
    if permissions is None:
        return None
    return scalar(permissions) == "write-all" or scalar(mapping_value(permissions, "id-token")) == "write"


def jobs_of(root) -> list:
    return [job for _name, job in mapping_items(mapping_value(root, "jobs"))]


def holding_jobs(roots: dict, holds) -> list:
    """
    Args:
        roots: Workflow path to its root node.
        holds: Tells for the root node of a workflow and a job of it whether
            something holds for the job, None when it holds as for the caller
            of the workflow.

    Returns:
        Every job for which it holds, over others that call its workflow too.
    """
    jobs = [(path, job, holds(root, job)) for path, root in roots.items() for job in jobs_of(root)]
    called = set()
    while True:
        found = [job for path, job, held in jobs if (path in called if held is None else held)]
        more = {(scalar(mapping_value(job, "uses")) or "").removeprefix(LOCAL) for job in found}
        if more <= called:
            return found
        called |= more


def environment_uses(roots: dict) -> dict:
    """
    Args:
        roots: Workflow path to its root node.

    Returns:
        Environment name in lower case to its Use over every workflow; under
        None the Use of jobs whose environment only shows at runtime.
    """
    granted = holding_jobs(roots, grants_oidc)
    tagged = holding_jobs(roots, tag_started)
    found = {}
    for job in (job for root in roots.values() for job in jobs_of(root)):
        node = mapping_value(job, "environment")
        if node is not None:
            name = environment_name(node)
            use = Use(job in granted, job in tagged)
            found[name] = use.joined(found[name]) if name in found else use
    return found


def environment_name(node) -> str | None:
    name = scalar(node) or scalar(mapping_value(node, "name"))
    return None if name is None or "${{" in name else name.lower()


def tag_started(root, job) -> bool | None:
    """
    Returns:
        Whether a pushed tag starts the job, None when only one that starts
        the caller of its workflow does.
    """
    if not may_hold(scalar(mapping_value(job, "if")) or "", TAG_PUSH):
        return False
    tags = mapping_value(mapping_value(mapping_value(root, "on"), "push"), "tags")
    return None if tags is None else True


class Environments:
    def __init__(self, github, slug: str, branch, uses: dict):
        """
        Args:
            github: The GitHub client.
            slug: OWNER/NAME.
            branch: The Branch of the default branch.
            uses: The result of environment_uses().
        """
        self.github = github
        self.path = f"/repos/{slug}/environments"
        self.branch = branch
        self.uses = uses

    def results(self) -> tuple:
        """
        Returns:
            (off, uncovered): (its settings page, problem) per environment
            that breaches the deployment policy, and (name, reason) per read
            GitHub refused.
        """
        found, reason = read_all(self.github, self.path, lambda page: require(page, "environments", "environments"))
        if reason:
            return [], [("environments", reason)]
        off = []
        uncovered = []
        for environment in found:
            name = require(environment, "name", "environment")
            problem, why = self.problem(name, environment.get("deployment_branch_policy"))
            off += [(f"settings/environments/{name}", problem)] if problem else []
            uncovered += [(name, why)] if why else []
        return off, uncovered

    def use_of(self, name: str) -> Use:
        known = [self.uses[key] for key in (name.lower(), None) if key in self.uses]
        return known[0].joined(known[-1]) if known else UNUSED

    def problem(self, name: str, policy: dict | None) -> tuple:
        """
        Args:
            name: Name of an environment.
            policy: Its `deployment_branch_policy` as GitHub reports it.

        Returns:
            (problem, reason): why it breaches the policy, or why that
            cannot be told; both None when it does not.
        """
        use = self.use_of(name)
        base = f"{self.path}/{quote(name, safe='')}"
        if policy is None:
            return self.if_secret(base, use, NO_POLICY)
        if policy.get("custom_branch_policies"):
            return self.custom_problem(base, use)
        if use.tags:
            return BRANCH_ONLY, None
        covered, reason = self.branch.protected()
        return (None, None) if covered else (None, reason) if reason else self.if_secret(base, use, UNPROTECTED)

    def custom_problem(self, base: str, use: Use) -> tuple:
        policies, reason = read_all(
            self.github, f"{base}/deployment-branch-policies", lambda page: require(page, "branch_policies", "deployment branch policies")
        )
        if reason:
            return None, reason
        if use.tags and not any(policy.get("type") == TAG for policy in policies):
            return BRANCH_ONLY, None
        if any(ANY_REF.fullmatch(policy.get("name") or "") for policy in policies):
            return self.if_secret(base, use, OPEN_POLICY)
        return None, None

    def if_secret(self, base: str, use: Use, problem: str) -> tuple:
        if use.oidc:
            return problem, None
        document, reason = read(self.github, f"{base}/secrets?per_page=1")
        if reason:
            return None, reason
        return (problem if require(document, "total_count", "environment secrets") else None), None
