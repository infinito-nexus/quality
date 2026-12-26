import bisect
import functools
import posixpath
import re

import yaml

from quality.gate import code_hit, row_hits
from quality.ruledata import require
from quality.uniqueyaml import YAML_LOADER, document, roots_of
from quality.yamltree import below

FOLDER = ".github/workflows/"
LOCAL_PREFIX = "./.github/workflows/"
ALWAYS = re.compile(r"\balways\(\s*\)")
STATUS_CHECK = re.compile(r"\b(?:always|cancelled|failure|success)\s*\(", re.IGNORECASE)
FORK_TRIGGER = re.compile(r"\bpull_request_target\b")
FORK_HEAD = re.compile(r"\n|(?P<head>\bgithub\.event\.pull_request\.head\.(?:sha|ref)\b)")
SOFT = "continue-on-error"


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


def quick_document(text):
    """
    Args:
        text: Text of a YAML file.

    Returns:
        What uniqueyaml.document() returns, sooner: libyaml reads first, and PyYAML
        only what it refuses.
    """
    try:
        roots = roots_of(text, YAML_LOADER)
    except yaml.YAMLError:
        return document(text)
    return roots[0] if len(roots) == 1 else None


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


def refuses(job: dict) -> bool:
    """
    Args:
        job: Entries of a gate.

    Returns:
        Whether a red step of it stops the jobs that need it: it has steps,
        and neither it nor one of them sets continue-on-error to anything
        but false. A step is read once, however many aliases it has.
    """
    listed = job.get("steps")
    steps = [entries(step) for step in set(listed.value)] if isinstance(listed, yaml.SequenceNode) else []
    soft = [part[SOFT] for part in (job, *steps) if SOFT in part]
    return bool(steps) and all(text_of(node).lower() == "false" for node in soft)


def scalars_of(nodes) -> dict:
    """
    Args:
        nodes: YAML nodes.

    Returns:
        Start to end offset of every scalar they hold, aliases included.
        Each node is visited once.
    """
    pending = list(nodes)
    seen, found = set(), {}
    while pending:
        node = pending.pop()
        if node in seen:
            continue
        seen.add(node)
        if isinstance(node, yaml.ScalarNode):
            found[node.start_mark.index] = node.end_mark.index
        else:
            pending += below(node)
    return found


def gated_jobs(listed: yaml.MappingNode, jobs: dict, gates: list) -> set:
    """
    Args:
        listed: The `jobs:` mapping of a workflow.
        jobs: The jobs_of() that workflow.
        gates: Ids of the jobs that refuse the code of an untrusted fork.

    Returns:
        The nodes of the jobs that run only after a green gate: they need
        one that refuses(), and their `if:` asks for no status itself, which
        would replace the check for the needed jobs. Each `needs:` and `if:`
        is read once, however many jobs share it.
    """
    strict = {gate for gate in gates if gate in jobs and refuses(jobs[gate])}

    @functools.cache
    def guarded(needs) -> bool:
        return any(text_of(node) in strict for node in (needs.value if isinstance(needs, yaml.SequenceNode) else [needs]))

    @functools.cache
    def asks(condition) -> bool:
        return STATUS_CHECK.search(text_of(condition)) is not None

    read = {node: entries(node) for node in {node for _, node in listed.value}}
    return {node for node, job in read.items() if guarded(job.get("needs")) and not asks(job.get("if"))}


def gated_spans(data: bytes, gates: list) -> list:
    """
    Args:
        data: Content of a workflow.
        gates: As for gated_jobs().

    Returns:
        (start, end) offsets of each scalar the workflow holds only in jobs
        behind a gate, sorted; none overlap. One that another job or a key
        beside `jobs:` shares through an alias is none of them.
    """
    root = composed(data)
    listed = entries(root).get("jobs")
    if not isinstance(listed, yaml.MappingNode):
        return []
    gated = gated_jobs(listed, jobs_of(root), gates)
    others = [node for _, node in listed.value if node not in gated] + [node for _, node in root.value if node is not listed]
    free = scalars_of(others)
    return sorted((start, end) for start, end in scalars_of(gated).items() if start not in free)


def fork_heads(data: bytes, gates: list) -> list:
    """
    Args:
        data: Content of a workflow.
        gates: As for gated_jobs().

    Returns:
        Each line that uses the fork's head outside gated_spans(), none in
        a workflow that names pull_request_target nowhere.
    """
    text = data.decode("utf-8", "replace")
    if FORK_TRIGGER.search(text) is None:
        return []
    spans = gated_spans(data, gates)
    rows, line = [], 1
    for match in FORK_HEAD.finditer(text):
        if not match["head"]:
            line += 1
        elif line not in rows[-1:] and not inside(spans, match):
            rows.append(line)
    return rows


def inside(spans: list, match) -> bool:
    place = bisect.bisect_right(spans, match.start(), key=lambda span: span[0]) - 1
    return place >= 0 and match.end() <= spans[place][1]


def fork_checkouts(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose `gates` setting lists the ids of the jobs
            that refuse the code of an untrusted fork.
        snapshot: Snapshot holding the workflows.

    Returns:
        One finding per line of fork_heads().
    """
    gates = require(item.binding.settings, "gates", f"enforcer of {item.binding.rule.id}")

    def rows(path: str) -> list:
        data = snapshot.text(path)
        return [] if data is None else fork_heads(data, gates)

    return row_hits(item, snapshot, rows)


BUILTINS = {"workflow-cancel-always": cancel_always, "workflow-fork-checkout": fork_checkouts}
