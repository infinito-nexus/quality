from quality.bots.agents.labels import label_results
from quality.bots.agents.locks import Locks
from quality.bots.agents.switch import PATH
from quality.bots.automerge.online import answers
from quality.bots.catalogue import (
    AGENT_LABELS,
    AGENT_LOCK,
    AGENT_SECRET,
    rule_of,
)
from quality.bots.github import read_all
from quality.ruledata import require

AGENT_CHECKS = (AGENT_LOCK, AGENT_SECRET, AGENT_LABELS)
SECRET_LISTS = {"repository": "secrets", "organization": "organization-secrets"}
OPEN = "every branch can read it; store it in an environment that only the default branch or a version tag may use"
SHARED = "the organization shares it with every branch; store it in an environment that only the default branch or a version tag may use"
PROBLEMS = {"repository": OPEN, "organization": SHARED}
STALE = "names it in open_secrets, but no such secret is open to every branch; remove the entry"


def agent_rules(data) -> list:
    """
    Args:
        data: The run's RuleData.

    Returns:
        The repo.agents rules that run and ask GitHub.
    """
    return [rule for rule in (rule_of(data, check) for check in AGENT_CHECKS) if rule is not None]


def secret_results(github, slug: str, excepted: dict) -> tuple:
    """
    Args:
        github: The GitHub client.
        slug: OWNER/NAME.
        excepted: The open_secrets of .quality/agents.yml.

    Returns:
        (problems, uncovered): (path, problem) per secret outside an
        environment that the file does not name and per entry of the file
        without its secret, and (list, reason) per list GitHub refused. Only
        names are asked for.
    """
    found = {}
    uncovered = []
    for owner, name in SECRET_LISTS.items():
        listed, reason = read_all(github, f"/repos/{slug}/actions/{name}", lambda page: require(page, "secrets", "secrets"))
        uncovered += [(f"{owner} secrets", reason)] if reason else []
        found |= {require(secret, "name", "secret").upper(): PROBLEMS[owner] for secret in listed or []}
    problems = [(f"settings/secrets/actions/{name}", problem) for name, problem in sorted(found.items()) if name not in excepted]
    stale = [] if uncovered else sorted(set(excepted) - set(found))
    return problems + [(f"settings/secrets/actions/{name}", f"{PATH} {STALE}") for name in stale], uncovered


def agent_hits(data, github, remote, agents) -> tuple:
    """
    Args:
        data: The run's RuleData.
        github: The GitHub client.
        remote: The repository as GitHub reports it.
        agents: The Agents of the repository.

    Returns:
        (hits, notes): a branch or version tag another than the named
        accounts can change, a secret every branch can read, a label of the
        common set the repository lacks, and a not_covered note per read
        GitHub refused.
    """
    results = {
        AGENT_LOCK: lambda: Locks(github, remote, agents).results(),
        AGENT_SECRET: lambda: secret_results(github, remote.slug, agents.open_secrets),
        AGENT_LABELS: lambda: label_results(github, remote.slug),
    }
    return answers(agent_rules(data), results, remote.slug)
