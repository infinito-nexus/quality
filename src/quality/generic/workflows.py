import posixpath
import re

import yaml

from quality.gate import code_hit
from quality.ruledata import require
from quality.uniqueyaml import document

FOLDER = ".github/workflows/"
LOCAL_PREFIX = "./.github/workflows/"
ALWAYS = re.compile(r"\balways\(\s*\)")


def entries(node) -> dict:
    """
    Args:
        node: A composed YAML node, or None.

    Returns:
        Key text to value node of a mapping; empty for any other node.
    """
    if not isinstance(node, yaml.MappingNode):
        return {}
    return {key.value: value for key, value in node.value if isinstance(key, yaml.ScalarNode)}


def text_of(node) -> str:
    return node.value if isinstance(node, yaml.ScalarNode) else ""


def composed(data: bytes):
    return document(data.decode("utf-8", "replace"))


def cancels(root) -> bool:
    """
    Args:
        root: Root node of a workflow.

    Returns:
        Whether its concurrency group sets cancel-in-progress to anything
        but false.
    """
    node = entries(entries(root).get("concurrency")).get("cancel-in-progress")
    return isinstance(node, yaml.ScalarNode) and node.value.lower() != "false"


def jobs_of(root) -> dict:
    """
    Args:
        root: Root node of a workflow.

    Returns:
        Job id to the entries of each job, which a job and its aliases
        share.
    """
    jobs = {job_id: job for job_id, job in entries(entries(root).get("jobs")).items() if isinstance(job, yaml.MappingNode)}
    read = {node: entries(node) for node in set(jobs.values())}
    return {job_id: read[job] for job_id, job in jobs.items()}


def cancellable(documents: dict) -> set:
    """
    Args:
        documents: Workflow file name to its root node.

    Returns:
        The names of the workflows that cancel in progress and of every
        workflow they call through a local `uses:`, transitively.
    """
    pending = [name for name, root in documents.items() if cancels(root)]
    seen = set()
    while pending:
        name = pending.pop()
        if name in seen or name not in documents:
            continue
        seen.add(name)
        pending += [
            text_of(job["uses"])[len(LOCAL_PREFIX) :]
            for job in jobs_of(documents[name]).values()
            if "uses" in job and text_of(job["uses"]).startswith(LOCAL_PREFIX)
        ]
    return seen


def workflow_documents(snapshot) -> dict:
    """
    Args:
        snapshot: Snapshot of the whole tree or index.

    Returns:
        File name to root node of every workflow directly under
        .github/workflows that parses.
    """
    documents = {}
    for path in snapshot.paths():
        if path.startswith(FOLDER) and path.endswith(".yml") and "/" not in path[len(FOLDER) :]:
            data = snapshot.text(path)
            root = None if data is None else composed(data)
            if root is not None:
                documents[posixpath.basename(path)] = root
    return documents


def cancel_always(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose `reporters` setting lists `file.yml:job`
            names exempt from the check.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per job whose `if:` calls always(), in a workflow that
        cancel-in-progress can cancel, on the line of the condition.
    """
    reporters = set(require(item.binding.settings, "reporters", f"enforcer of {item.binding.rule.id}"))
    documents = workflow_documents(snapshot)
    inside = cancellable(documents)
    changed = set(item.files)
    hits = []
    for name in sorted(inside):
        if FOLDER + name not in changed:
            continue
        for job_id, job in jobs_of(documents[name]).items():
            condition = job.get("if")
            if f"{name}:{job_id}" not in reporters and ALWAYS.search(text_of(condition)):
                hits.append(code_hit(item.binding.rule, FOLDER + name, condition.start_mark.line + 1, "", snapshot))
    return hits


BUILTINS = {"workflow-cancel-always": cancel_always}
