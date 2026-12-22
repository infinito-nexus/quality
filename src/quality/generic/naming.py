import itertools
import posixpath
import re

import yaml

from quality.gate import code_hit
from quality.generic.workflows import composed, entries, text_of
from quality.ruledata import require

NULL_TAG = "tag:yaml.org,2002:null"
ALPHANUMERIC = re.compile("[0-9A-Za-z](?!\ufe0f?\u20e3)")
DISPATCH = "workflow_dispatch"
SCHEDULE = "schedule"
OTHER = "other"
RUN_EVENT = re.compile(r"github\.event(?:_name|\.schedule)\b")
ROOT_FOLDER = "."
WORDS = "[a-z0-9]+(?:-[a-z0-9]+)*"


def setting(item, name: str):
    return require(item.binding.settings, name, f"enforcer of {item.binding.rule.id}")


def by_document(rows_of):
    """
    Args:
        rows_of: Function from the bound rule, the path and the root node of
            a YAML or JSON file to the lines it holds a finding on.

    Returns:
        The builtin that applies it to every file of the rule that parses.
    """

    def check(item, snapshot) -> list:
        hits = []
        for path in item.files:
            root = composed(snapshot.data(path).replace(b"\t", b" "))
            rows = [] if root is None else rows_of(item, path, root)
            hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in sorted(set(rows))]
        return hits

    return check


def row_of(node) -> int:
    return node.start_mark.line + 1


def named(node) -> bool:
    return isinstance(node, yaml.ScalarNode) and node.tag != NULL_TAG


def triggers(root) -> tuple:
    """
    Args:
        root: Root node of a workflow.

    Returns:
        The events of its `on:` block, each with the node of its settings or
        None, and the line of the key.
    """
    pairs = root.value if isinstance(root, yaml.MappingNode) else []
    for key, node in pairs:
        if text_of(key) == "on":
            names = [node] if isinstance(node, yaml.ScalarNode) else node.value
            events = entries(node) if isinstance(node, yaml.MappingNode) else {text_of(name): None for name in names}
            return events, row_of(key)
    return {}, 1


def distinct(nodes) -> list:
    """
    Args:
        nodes: YAML nodes, of which aliases may repeat one.

    Returns:
        Each node once, in their order.
    """
    return list({id(node): node for node in nodes}.values())


def run_names(root) -> list:
    """
    Args:
        root: Root node of a workflow.

    Returns:
        The `name` node of each of its jobs, then of each step, None without
        one.
    """
    jobs = [entries(job) for job in distinct(entries(entries(root).get("jobs")).values())]
    lists = distinct(job["steps"] for job in jobs if isinstance(job.get("steps"), yaml.SequenceNode))
    steps = distinct(step for listed in lists for step in listed.value)
    return [node.get("name") for node in [*jobs, *map(entries, steps)]]


def shown_names(root) -> list:
    """
    Args:
        root: Root node of a workflow.

    Returns:
        The nodes of the texts its runs and its dispatch form show: its name,
        the names of its jobs and steps and the descriptions of the inputs of
        workflow_dispatch. A node several aliases name counts once.
    """
    inputs = distinct(entries(entries(triggers(root)[0].get(DISPATCH)).get("inputs")).values())
    found = [entries(root).get("name"), *(entries(spec).get("description") for spec in inputs), *run_names(root)]
    return [node for node in found if named(node)]


def step_names(item, _path: str, root) -> list:
    width = setting(item, "width")
    return [row_of(node) for node in shown_names(root) if not node.value or ALPHANUMERIC.match(node.value) or len(node.value) > width]


def dispatch_name(item, _path: str, root) -> list:
    name = entries(root).get("name")
    long = named(name) and len(name.value) > setting(item, "width")
    return [row_of(name)] if long and DISPATCH in triggers(root)[0] else []


def file_prefix(item, path: str, root) -> list:
    """
    Args:
        item: Bound rule whose `prefixes` map an event to the prefix of the
            file names it asks for, the first event a workflow has deciding,
            and `other` to that of every other workflow. `clock` is the sign
            of a run the schedule started.
        path: Path of the workflow.
        root: Its root node.

    Returns:
        The line of its `on:` for a file name without the prefix, and for a
        scheduled workflow the line of a name that starts with the clock and
        of a run-name that does not show the clock, or that never asks for
        the event of the run although another event starts it too.
    """
    prefixes = setting(item, "prefixes")
    clock = setting(item, "clock")
    events, line = triggers(root)
    event = next((name for name in prefixes if name in events), OTHER)
    rows = [] if posixpath.basename(path).startswith(prefixes[event]) else [line]
    if event == SCHEDULE:
        fields = entries(root)
        title = fields.get("name")
        run_name = fields.get("run-name")
        shown = text_of(run_name)
        if text_of(title).startswith(clock):
            rows.append(row_of(title))
        if clock not in shown or (len(events) > 1 and not RUN_EVENT.search(shown)):
            rows.append(line if run_name is None else row_of(run_name))
    return rows


def settings_order(item, _path: str, root) -> list:
    """
    Args:
        item: Bound rule whose `lists` names lists by their dotted keys.
        _path: Path of the settings file.
        root: Its root node.

    Returns:
        Per list of texts that is not in ascending order, the line of the
        first entry that sorts before the one above it.
    """
    rows = []
    for dotted in setting(item, "lists"):
        node = root
        for key in dotted.split("."):
            node = entries(node).get(key)
        listed = node.value if isinstance(node, yaml.SequenceNode) else []
        if all(isinstance(entry, yaml.ScalarNode) for entry in listed):
            late = [entry for before, entry in itertools.pairwise(listed) if entry.value < before.value]
            rows += [row_of(entry) for entry in late[:1]]
    return rows


def branch_name(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose `prefixes` may stand before the topic of a
            branch and whose `others` are regexes for any other name.
        snapshot: Snapshot of the repository.

    Returns:
        One finding on the root folder when the checked-out branch fits
        neither. None on a detached commit, as a pull request in CI is, and
        none unless every file is checked: a change does not name its branch.
    """
    branch = snapshot.repo.branch() if len(item.files) == len(snapshot.files) else None
    forms = [rf"(?:{'|'.join(setting(item, 'prefixes'))})(?:/{WORDS})+", *setting(item, "others")]
    if branch is None or any(re.fullmatch(form, branch) for form in forms):
        return []
    return [code_hit(item.binding.rule, ROOT_FOLDER, None, "", snapshot)]


BUILTINS = {
    "branch-name": branch_name,
    "claude-settings-order": by_document(settings_order),
    "workflow-step-name": by_document(step_names),
    "workflow-dispatch-name": by_document(dispatch_name),
    "workflow-file-prefix": by_document(file_prefix),
}
