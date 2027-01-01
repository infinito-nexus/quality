import re
from dataclasses import dataclass, replace

from quality.bots.agents.switch import Agents
from quality.bots.automerge.files import Files, composed
from quality.bots.automerge.jobs.workflows import merging_steps
from quality.bots.automerge.owners import (
    OWNER_FILE,
    owned,
    owner_rules,
    sole_owner,
)
from quality.bots.automerge.shell.scope import Scope
from quality.bots.automerge.triggers import assumptions
from quality.bots.catalogue import (
    AUTOMERGE_GATE,
    MERGE_PIN,
    MERGE_SIGNATURE,
    WORKFLOW_OWNER,
    rule_of,
)
from quality.bots.environments import environment_uses
from quality.gate import Hit

MERGE_CHECKS = (AUTOMERGE_GATE, MERGE_PIN, MERGE_SIGNATURE)
OFFLINE_CHECKS = (*MERGE_CHECKS, WORKFLOW_OWNER)
WORKFLOW_DIR = ".github/workflows/"
WORKFLOW_SUFFIXES = (".yml", ".yaml")
OWNER_FILES = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")
NO_OWNER = "no rule gives the workflows to the operator"
OTHER_OWNER = "the last CODEOWNERS rule for it does not name the operator"


@dataclass(frozen=True)
class Workflows:
    """
    Args:
        merging: Workflow path to its Merging steps.
        uses: Environment name to its Use; under None what a job whose
            environment only shows at runtime does.
        agents: The Agents that .quality/agents.yml declares, or None
            without that file.
    """

    merging: dict
    uses: dict
    agents: Agents | None


def offline_rules(data) -> dict:
    """
    Args:
        data: The run's RuleData.

    Returns:
        Enforcer to rule for each offline auto-merge rule that runs.
    """
    rules = {check: rule_of(data, check) for check in OFFLINE_CHECKS}
    return {check: rule for check, rule in rules.items() if rule is not None}


def workflow_paths(snapshot) -> list:
    return sorted(path for path in snapshot.files if path.startswith(WORKFLOW_DIR) and path.endswith(WORKFLOW_SUFFIXES))


def owner_file(snapshot) -> str | None:
    return next((path for path in OWNER_FILES if path in snapshot.files), None)


def operator_pattern(config: dict, snapshot) -> re.Pattern:
    """
    Args:
        config: The catalogue's auto_merge section.
        snapshot: Snapshot of one side.

    Returns:
        What names the operator in a script: the login and, where the
        operator alone owns `*`, the CODEOWNERS file.
    """
    login = rf"(?<![\w-]){re.escape(config['operator'])}(?![\w-])"
    path = owner_file(snapshot)
    sole = path is not None and sole_owner(owner_rules(snapshot.data(path)), config["operator"])
    return re.compile(rf"{login}|\b{OWNER_FILE}\b" if sole else login, re.IGNORECASE)


def workflows_of(config: dict, snapshot, signed: bool) -> Workflows:
    """
    Args:
        config: The catalogue's auto_merge section.
        snapshot: Snapshot of one side.
        signed: As in merging_steps().

    Returns:
        What its workflows merge and which environments they use, without
        its Agents.
    """
    paths = workflow_paths(snapshot)
    if not paths:
        return Workflows({}, {}, None)
    files = Files(snapshot)
    scope = Scope(operator_pattern(config, snapshot))
    checks = assumptions(config["label"], config["operator"])
    roots = {path: root for path in paths if (root := composed(snapshot.data(path))) is not None}
    merging = {path: merging_steps(root, scope, files, checks, signed) if files.may_merge(files.text(path)) else [] for path, root in roots.items()}
    return Workflows(merging, environment_uses(roots), None)


def merge_hits(rules: dict, workflows: Workflows, snapshot) -> list:
    """
    Args:
        rules: The result of offline_rules().
        workflows: What the workflows of the side merge.
        snapshot: Snapshot of the side.

    Returns:
        One finding per rule and step that breaks it. The one about the
        signature names the step, so it goes by the code of the step
        instead: one that gets another name is no new finding, and one that
        is repaired does not hide another in the same file.
    """
    found = []
    for path, steps in workflows.merging.items():
        for step in steps:
            for check, why in ((AUTOMERGE_GATE, step.gate), (MERGE_PIN, step.pin), (MERGE_SIGNATURE, step.signature)):
                if why and check in rules:
                    hit = line_hit(rules[check], path, step.line, "; ".join(why), snapshot)
                    found.append(replace(hit, message=step.code, source=step.code) if check == MERGE_SIGNATURE else hit)
    return found


def line_hit(rule, path: str, line: int, reason: str, snapshot) -> Hit:
    return Hit(rule, path, line, reason, snapshot.source_key(path, line), reason, "", None, False, frozenset(), ())


def owner_hits(rule, config: dict, snapshot) -> list:
    """
    Args:
        rule: The repo.bots.workflow-owner rule.
        config: The catalogue's auto_merge section.
        snapshot: Snapshot of one side.

    Returns:
        One finding on the CODEOWNERS file when it gives no workflow file to
        the operator, else one per workflow file another rule takes.
    """
    files = sorted(path for path in snapshot.files if path.startswith(WORKFLOW_DIR))
    path = owner_file(snapshot)
    rules = [] if path is None else owner_rules(snapshot.data(path))
    foreign = [name for name in files if not owned(rules, name, config["operator"])]
    if files and len(foreign) == len(files):
        return [file_hit(rule, path or OWNER_FILES[0], NO_OWNER, NO_OWNER)]
    return [file_hit(rule, name, OTHER_OWNER, OTHER_OWNER) for name in foreign]


def file_hit(rule, path: str, reason: str, source: str) -> Hit:
    """
    Args:
        rule: Catalogue rule.
        path: The file it is about.
        reason: What is wrong, as the report says it.
        source: What tells this fault from another one of the rule, empty
            where the gate only counts them.
    """
    return Hit(rule, path, None, reason, source, reason, "", None, False, frozenset(), ())


def automerge_hits(rules: dict, config: dict, snapshot) -> list:
    """
    Args:
        rules: The result of offline_rules().
        config: The catalogue's auto_merge section.
        snapshot: Snapshot of one side.

    Returns:
        The repo.bots.automerge-gate, merge-pin, merge-signature and
        workflow-owner findings of the side.
    """
    merging = not rules.keys().isdisjoint(MERGE_CHECKS)
    hits = merge_hits(rules, workflows_of(config, snapshot, MERGE_SIGNATURE in rules), snapshot) if merging else []
    return hits + (owner_hits(rules[WORKFLOW_OWNER], config, snapshot) if WORKFLOW_OWNER in rules else [])
