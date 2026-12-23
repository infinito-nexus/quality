from quality.bots.catalogue import (
    AUTOMERGE_GATE,
    ENVIRONMENT_POLICY,
    MERGE_PIN,
    not_covered,
    rule_of,
)
from quality.bots.environments import Environments
from quality.bots.github import read_all
from quality.bots.protection import Branch
from quality.gate import Hit

ONLINE_CHECKS = (AUTOMERGE_GATE, MERGE_PIN, ENVIRONMENT_POLICY)
NO_LABEL_EVENT = "no labeled event of the label on the pull request"


def online_rules(data) -> list:
    """
    Args:
        data: The run's RuleData.

    Returns:
        The auto-merge rules that run and ask GitHub.
    """
    return [rule for rule in (rule_of(data, check) for check in ONLINE_CHECKS) if rule is not None]


def label_actor(github, slug: str, number: int, label: str) -> tuple:
    """
    Returns:
        (login, reason): who set the label last, as the issue events of the
        pull request tell, or why that cannot be told.
    """
    events, reason = read_all(github, f"/repos/{slug}/issues/{number}/events", list)
    if reason:
        return None, reason
    actors = [
        (event.get("actor") or {}).get("login")
        for event in events
        if event.get("event") == "labeled" and label_name(event.get("label")) == label.lower()
    ]
    return (actors[-1], None) if actors and actors[-1] else (None, NO_LABEL_EVENT)


def label_name(label: dict | None) -> str:
    return ((label or {}).get("name") or "").lower()


def label_results(github, slug: str, config: dict) -> tuple:
    """
    Args:
        github: The GitHub client.
        slug: OWNER/NAME.
        config: The catalogue's auto_merge section.

    Returns:
        (wrong, uncovered): (path, problem) per open pull request whose label
        was set by another than the operator, and (where, reason) per read
        GitHub refused.
    """
    pulls, reason = read_all(github, f"/repos/{slug}/pulls", list)
    if reason:
        return [], [("pull requests", reason)]
    wrong = []
    uncovered = []
    for pull in pulls:
        if config["label"].lower() not in [label_name(label) for label in pull.get("labels") or []]:
            continue
        actor, reason = label_actor(github, slug, pull["number"], config["label"])
        if actor is None:
            uncovered.append((f"pull request {pull['number']}", reason))
        elif actor.lower() != config["operator"].lower():
            wrong.append((f"pull/{pull['number']}", f"label set by {actor}"))
    return wrong, uncovered


def branch_results(branch: Branch, name: str, workflows) -> tuple:
    """
    Args:
        branch: The default branch as GitHub protects it.
        name: Its name.
        workflows: The offline.Workflows of the checked side.

    Returns:
        (problems, uncovered): (path, problem) per way in which the branch
        does not hold back the merges of the workflows, and (where, reason)
        per read GitHub refused.
    """
    steps = [step for found in workflows.merging.values() for step in found]
    problems, reasons = branch.problems(any(step.user for step in steps)) if steps else ([], [])
    return [(f"tree/{name}", problem) for problem in problems], [(name, reason) for reason in reasons]


def remote_hit(rule, path: str, reason: str) -> Hit:
    return Hit(rule, path, None, reason, "", reason, "", None, True, frozenset(), ())


def answers(rules: list, results: dict, slug: str) -> tuple:
    """
    Args:
        rules: Catalogue rules asked on GitHub.
        results: Per enforcer of one a function that reads GitHub and returns
            its (path, reason) findings and its (name, reason) gaps.
        slug: The repository, `<owner>/<name>`.

    Returns:
        (hits, notes): a finding per path, and a not_covered note per gap.
    """
    hits = []
    notes = []
    for rule in rules:
        found, uncovered = results[rule.enforcer]()
        hits += [remote_hit(rule, f"github.com/{slug}/{path}", reason) for path, reason in found]
        notes += [not_covered(rule.id, name, reason) for name, reason in uncovered]
    return hits, notes


def policy_hits(data, github, remote, config: dict, workflows) -> tuple:
    """
    Args:
        data: The run's RuleData.
        github: The GitHub client.
        remote: The repository as GitHub reports it.
        config: The catalogue's auto_merge section.
        workflows: The offline.Workflows of the checked side.

    Returns:
        (hits, notes): an open pull request whose label another than the
        operator set, a default branch that does not hold back the merges of
        the workflows, an environment without an effective deployment
        policy, and a not_covered note per read GitHub refused.
    """
    branch = Branch(github, remote.slug, remote.branch)
    results = {
        AUTOMERGE_GATE: lambda: label_results(github, remote.slug, config),
        MERGE_PIN: lambda: branch_results(branch, remote.branch, workflows),
        ENVIRONMENT_POLICY: lambda: Environments(github, remote.slug, branch, workflows.uses).results(),
    }
    return answers(online_rules(data), results, remote.slug)
