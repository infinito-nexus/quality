import posixpath
import re

import yaml

from quality.embedded.workflow import (
    LITERAL_STYLE,
    POSIX_SHELLS,
    mapping_items,
    mapping_value,
    scalar,
    sequence_items,
    step_shell,
    workflow_runs,
)
from quality.generic.delivery.tree import Tree, above

FOLDER = ".github/workflows/"
LOCAL = "./"
CHECKOUT = "actions/checkout@"
EXPRESSION = "${{"
WINDOW = 200
ACTION_FILES = ("action.yml", "action.yaml", "Dockerfile")
NAME = r"[A-Za-z0-9][A-Za-z0-9._-]*\.ya?ml"
REFERENCE = re.compile(rf"(?:\.github|actions)/workflows/(?P<name>{NAME})(?P<dispatched>/dispatches)?")
DISPATCH = re.compile(rf"\bgh workflow run[ \t]+[\"']?(?P<name>{NAME})(?P<dispatched>)")
OTHER_REPOSITORY = re.compile(r"[ \t](?:--repo|-R)\b")
SEPARATOR = re.compile(r"[\s\"'`()\[\]<>=,|;]")
OWN_PREFIX = re.compile(r"(?:\.{1,2}/)*|.*[})]/|.*\$\w+/")
PATH = r"(?:\./)?(?:[\w.-]+/)+[\w.-]+\.(?:sh|bash|py|js|mjs|cjs|rb|pl|php|ps1)(?![\w./*-])"
SCRIPT = re.compile(rf"(?<![\w./$}}{{~*%@:+\\-]){PATH}")
OPTIONAL = re.compile(rf"(?:>|\btee|\btouch|\s-[oO]|--output|(?:\[|\btest)[ \t]+(?:![ \t]+)?-[efrsx])[ \t=]*[\"']?({PATH})")
SOURCED = re.compile(r"(?:^|[\s;&|({])(?:source|\.)[ \t]+[\"']?\$\{?SCRIPT_DIR\}?/([\w./-]+)")


def workflow_names(line: str) -> list:
    """
    Args:
        line: One line of a workflow, a shell script or a Makefile.

    Returns:
        (name, dispatched) per workflow file of this repository it names
        by its path or hands to `gh workflow run`. A path below a folder,
        a URL or `owner/name` belongs to another place.
    """
    found = []
    for match in REFERENCE.finditer(line):
        prefix = SEPARATOR.split(line[max(0, match.start() - WINDOW) : match.start()])[-1]
        if OWN_PREFIX.fullmatch(prefix):
            found.append((match["name"], match["dispatched"] is not None))
    if OTHER_REPOSITORY.search(line) is None:
        found += [(match["name"], True) for match in DISPATCH.finditer(line)]
    return found


def stale_workflows(text: str, tree: Tree) -> list:
    """
    Args:
        text: Content of a workflow, a shell script or a Makefile.
        tree: The Tree it is part of.

    Returns:
        The line of each workflow_names() entry the repository does not
        hold, or that is dispatched without a `workflow_dispatch` trigger.
    """
    rows = []
    for row, line in enumerate(text.split("\n"), start=1):
        for name, dispatched in workflow_names(line) if "workflow" in line else []:
            path = FOLDER + name
            if path not in tree.names or (dispatched and "workflow_dispatch" not in tree.text(path)):
                rows.append(row)
    return rows


def composed_jobs(text: str) -> list:
    """
    Args:
        text: Content of a workflow.

    Returns:
        (name, node) per job; none where it does not parse.
    """
    try:
        return mapping_items(mapping_value(yaml.compose(text, Loader=yaml.SafeLoader), "jobs"))
    except (yaml.YAMLError, RecursionError):
        return []


def checkouts(jobs: list) -> tuple:
    """
    Args:
        jobs: The composed_jobs() of a workflow.

    Returns:
        The names of the jobs that check out another repository into the
        root, and the folders a checkout writes to beside it.
    """
    foreign, folders = set(), set()
    seen = set()
    for name, job in jobs:
        steps = mapping_value(job, "steps")
        if id(steps) in seen:
            continue
        seen.add(id(steps))
        for step in sequence_items(steps):
            if (scalar(mapping_value(step, "uses")) or "").startswith(CHECKOUT):
                options = mapping_value(step, "with")
                repository = scalar(mapping_value(options, "repository"))
                folder = scalar(mapping_value(options, "path"))
                foreign |= {name} if repository and EXPRESSION not in repository and not folder else set()
                folders |= {posixpath.normpath(folder)} if folder else set()
    return foreign, folders


def missing_calls(jobs: list, tree: Tree) -> list:
    called = [mapping_value(job, "uses") for _, job in jobs]
    local = [node for node in called if (scalar(node) or "").startswith(LOCAL)]
    return [node.start_mark.line + 1 for node in local if posixpath.normpath(node.value) not in tree.names]


def missing_actions(jobs: list, tree: Tree) -> list:
    """
    Args:
        jobs: The composed_jobs() of a workflow.
        tree: The Tree it is part of.

    Returns:
        The line of each `uses: ./` that names no workflow file, for a job,
        or no folder of an action, for a step. A step may name an action a
        checkout brings.
    """
    foreign, folders = checkouts(jobs)
    rows, seen = missing_calls(jobs, tree), set()
    for name, job in jobs:
        steps = mapping_value(job, "steps")
        if name in foreign or id(steps) in seen:
            continue
        seen.add(id(steps))
        for step in sequence_items(steps):
            action = mapping_value(step, "uses")
            if (scalar(action) or "").startswith(LOCAL) and not holds_action(posixpath.normpath(action.value), folders, tree):
                rows.append(action.start_mark.line + 1)
    return rows


def holds_action(folder: str, brought: set, tree: Tree) -> bool:
    if not brought.isdisjoint(above(folder)[:-1]) or EXPRESSION in folder:
        return True
    return any(posixpath.normpath(posixpath.join(folder, name)) in tree.names for name in ACTION_FILES)


def script_rows(run) -> list:
    """
    Args:
        run: Node of a `run:`.

    Returns:
        (line, path) per script file its text names; a block that is not
        literal gives the line of the node for all of them.
    """
    literal = run.style == LITERAL_STYLE
    start = run.start_mark.line + 1
    return [
        (start + index if literal else start, posixpath.normpath(path))
        for index, line in enumerate(run.value.split("\n"), start=1)
        for path in SCRIPT.findall(line)
    ]


def shell_runs(text: str, jobs: list, foreign: set) -> list:
    """
    Args:
        text: Content of a workflow.
        jobs: Its composed_jobs().
        foreign: Names of the jobs to leave out.

    Returns:
        The node of each `run:` that bash or sh runs.
    """
    if not jobs:
        return []
    found = [(entity.partition("/")[0], run) for entity, run, *shells in workflow_runs(text) if step_shell(*shells) in POSIX_SHELLS]
    return [run for job, run in found if job not in foreign]


def missing_scripts(text: str, jobs: list, tree: Tree) -> list:
    """
    Args:
        text: Content of a workflow.
        jobs: Its composed_jobs().
        tree: The Tree it is part of.

    Returns:
        The line of each script file a `run:` of bash or sh names below a
        folder of the repository that is there under no folder, is named by
        no .gitignore and that no step writes or tests for. A job that
        checks out another repository into the root is not judged.
    """
    foreign, folders = checkouts(jobs)
    runs = shell_runs(text, jobs, foreign)
    optional = {posixpath.normpath(path) for run in runs for path in OPTIONAL.findall(run.value)}
    named = [found for run in runs for found in script_rows(run)]
    missing = {path for path in {path for _, path in named} - optional if not brought(path, folders, tree)}
    return sorted({row for row, path in named if path in missing})


def brought(path: str, folders: set, tree: Tree) -> bool:
    """
    Args:
        path: A script path a workflow names.
        folders: The folders its checkouts write to.
        tree: The Tree it is part of.

    Returns:
        Whether the repository or a checkout brings it, or its first folder
        is none of the repository's.
    """
    top = path.partition("/")[0]
    return top in folders or not tree.folder(top) or tree.ends(path) or tree.accounted(path)


def missing_helpers(text: str, folder: str, tree: Tree) -> list:
    """
    Args:
        text: Content of a shell script.
        folder: Its folder.
        tree: The Tree it is part of.

    Returns:
        The line of each file it sources from its SCRIPT_DIR that is there
        neither below its folder nor below a folder above it.
    """
    rows = []
    for row, line in enumerate(text.split("\n"), start=1):
        for name in SOURCED.findall(line):
            if not any(tree.accounted(posixpath.normpath(posixpath.join(place, name))) for place in above(folder)):
                rows.append(row)
    return rows
