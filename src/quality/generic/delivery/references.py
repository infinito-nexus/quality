import posixpath
import re
from dataclasses import dataclass

from quality.embedded.workflow import (
    LITERAL_STYLE,
    POSIX_SHELLS,
    composed_runs,
    scalar,
    sequence_items,
    step_shell,
)
from quality.generic.delivery.tree import Tree, above
from quality.uniqueyaml import Merged, document

FOLDER = ".github/workflows/"
LOCAL = "./"
CHECKOUT = "actions/checkout@"
EXPRESSION = "${{"
CONTINUATION = "\\"
WINDOW = 200
LONGEST_PATH = 4096
ACTION_FILES = ("action.yml", "action.yaml", "Dockerfile")
NAME = r"[A-Za-z0-9][A-Za-z0-9._-]*\.ya?ml"
REFERENCE = re.compile(rf"(?:\.github|actions)/workflows/(?P<name>{NAME})(?P<dispatched>/dispatches)?")
DISPATCH = re.compile(rf"\bgh workflow run[ \t]+[\"']?(?P<name>{NAME})")
OTHER_REPOSITORY = re.compile(r"(?:^|[ \t])(?:--repo|-R)\b")
SEPARATOR = re.compile(r"[\s\"'`()\[\]<>=,|;]")
OWN_PREFIX = re.compile(r"(?:\.{1,2}/)*|.*[})]/|.*\$\w+/")
PATH = r"(?:\./)?(?:[\w.-]+/)+[\w.-]+\.(?:sh|bash|py|js|mjs|cjs|rb|pl|php|ps1)(?![\w./*-])"
SCRIPT = re.compile(rf"(?<![\w./$}}{{~*%@:+\\-]){PATH}")
TEST = r"(?:\[|\btest)[ \t]+(?:![ \t]+)?-[efrsx]"
WRITTEN = rf"(?:\btee(?:[ \t]+-a)?|\btouch|--output|{TEST})[ \t=]+"
OPTIONAL = re.compile(rf"(?:>[ \t]*|\s-[oO][ \t=]*|{WRITTEN})[\"']?({PATH})")
OWN_FOLDER = r"[\"']?\$\{?SCRIPT_DIR\}?/([\w./-]+)"
SOURCED = re.compile(rf"(?:^|[\s;&|({{])(?:source|\.)[ \t]+{OWN_FOLDER}")
TESTED = re.compile(rf"{TEST}[ \t]+{OWN_FOLDER}")


def commands(text: str) -> list:
    """
    Args:
        text: Content of a workflow, a shell script or a Makefile.

    Returns:
        (line, text) of the lines of each command, one that ends in a
        backslash going on in the next.
    """
    found = [[]]
    for row, line in enumerate(text.split("\n"), start=1):
        found[-1].append((row, line))
        if not line.endswith(CONTINUATION):
            found.append([])
    return found


def workflow_names(line: str) -> list:
    """
    Args:
        line: One line of a workflow, a shell script or a Makefile.

    Returns:
        (name, dispatched) per workflow file of this repository it names by
        its path. A path below a folder, a URL or `owner/name` belongs to
        another place.
    """
    found = []
    for match in REFERENCE.finditer(line):
        prefix = SEPARATOR.split(line[max(0, match.start() - WINDOW) : match.start()])[-1]
        if OWN_PREFIX.fullmatch(prefix):
            found.append((match["name"], match["dispatched"] is not None))
    return found


def named_workflows(command: list) -> list:
    """
    Args:
        command: One of the commands() of a text.

    Returns:
        (line, (name, dispatched)) per workflow file it names. A `gh
        workflow run` dispatches the file it names unless its command names
        another repository.
    """
    lines = [(row, line) for row, line in command if "workflow" in line]
    found = [(row, named) for row, line in lines for named in workflow_names(line)]
    if lines and not any(OTHER_REPOSITORY.search(line) for _, line in command):
        found += [(row, (match["name"], True)) for row, line in lines for match in DISPATCH.finditer(line)]
    return found


def stale_workflows(text: str, tree: Tree) -> list:
    """
    Args:
        text: Content of a workflow, a shell script or a Makefile.
        tree: The Tree it is part of.

    Returns:
        The line of each named_workflows() entry the repository does not
        hold, or that is dispatched without a `workflow_dispatch` trigger.
    """
    found = [entry for command in commands(text) for entry in named_workflows(command)]
    stale = {named for named in {named for _, named in found} if not runnable(*named, tree)}
    return [row for row, named in found if named in stale]


def runnable(name: str, dispatched: bool, tree: Tree) -> bool:
    path = FOLDER + name
    return path in tree.names and (not dispatched or "workflow_dispatch" in tree.text(path))


@dataclass(frozen=True)
class Steps:
    """
    Args:
        foreign: Whether one of them checks out another repository into the
            root.
        folders: The folders their checkouts write to beside it, as written.
        actions: The node of each `uses: ./`.
    """

    foreign: bool
    folders: frozenset
    actions: list


class Workflow:
    """
    Args:
        path: Path of a workflow.
        text: Its content.

    Attributes:
        jobs: Name to node of each job, none where the text does not parse.
        steps: Name of each job to its Steps, a list or a step that aliases
            share read once.
        folders: The normalised folders of all of them.

    Raises:
        QualityError: See Merged.keyed().
    """

    def __init__(self, path: str, text: str):
        self.root = document(text)
        self.nodes = Merged(path)
        self.jobs = self.nodes.entries(self.nodes.value(self.root, "jobs"))
        lists = {name: self.nodes.value(job, "steps") for name, job in self.jobs.items()}
        read = {key: self.read(node) for key, node in {id(node): node for node in lists.values()}.items()}
        self.steps = {name: read[id(node)] for name, node in lists.items()}
        self.folders = {posixpath.normpath(folder) for folder in frozenset().union(*(steps.folders for steps in read.values()))}

    def named(self, node, *keys) -> str:
        """
        Args:
            node: A node of the workflow.
            keys: Keys that lead to a scalar below it.

        Returns:
            Its text; empty without one or with one longer than any path.
        """
        for key in keys:
            node = self.nodes.value(node, key)
        value = scalar(node)
        return "" if value is None or len(value) > LONGEST_PATH else value

    def read(self, steps) -> Steps:
        foreign, folders, actions = False, set(), {}
        for step in {id(step): step for step in sequence_items(steps)}.values():
            used, node = self.named(step, "uses"), self.nodes.value(step, "uses")
            if used.startswith(LOCAL):
                actions[id(node)] = node
            elif used.startswith(CHECKOUT):
                repository, folder = self.named(step, "with", "repository"), self.named(step, "with", "path")
                foreign |= bool(repository) and EXPRESSION not in repository and not folder
                folders |= {folder} if folder else set()
        return Steps(foreign, frozenset(folders), list(actions.values()))

    def scripts(self) -> list:
        """
        Returns:
            The node of each `run:` that bash or sh runs, but those of the
            jobs that check out another repository into the root.
        """
        found = [(entity.partition("/")[0], run) for entity, run, *shells in composed_runs(self.root) if step_shell(*shells) in POSIX_SHELLS]
        return [run for job, run in found if job not in self.steps or not self.steps[job].foreign]


def missing_calls(workflow: Workflow, tree: Tree) -> list:
    called = {id(node): node for node in (workflow.nodes.value(job, "uses") for job in workflow.jobs.values())}
    local = [node for node in called.values() if (scalar(node) or "").startswith(LOCAL)]
    return [node.start_mark.line + 1 for node in local if posixpath.normpath(node.value) not in tree.names]


def missing_actions(workflow: Workflow, tree: Tree) -> list:
    """
    Args:
        workflow: A Workflow.
        tree: The Tree it is part of.

    Returns:
        The line of each `uses: ./` that names no workflow file, for a job,
        or no folder of an action, for a step. A step may name an action a
        checkout brings.
    """
    actions = {id(node): node for steps in workflow.steps.values() if not steps.foreign for node in steps.actions}
    missing = [node for node in actions.values() if not holds_action(posixpath.normpath(node.value), workflow.folders, tree)]
    return missing_calls(workflow, tree) + [node.start_mark.line + 1 for node in missing]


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


def missing_scripts(workflow: Workflow, tree: Tree) -> list:
    """
    Args:
        workflow: A Workflow.
        tree: The Tree it is part of.

    Returns:
        The line of each script file one of its scripts() names below a
        folder of the repository that is there under no folder, is named by
        no .gitignore and that no step writes or tests for.
    """
    runs = workflow.scripts()
    optional = {posixpath.normpath(path) for run in runs for path in OPTIONAL.findall(run.value)}
    named = [found for run in runs for found in script_rows(run)]
    missing = {path for path in {path for _, path in named} - optional if not brought(path, workflow.folders, tree)}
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
        The line of each file it sources from its SCRIPT_DIR without a test
        for it that is there neither below its folder nor below a folder
        above it.
    """
    places = above(folder)
    named = [(row, name) for row, line in enumerate(text.split("\n"), start=1) for name in SOURCED.findall(line)]
    missing = {
        name
        for name in {name for _, name in named} - set(TESTED.findall(text))
        if not any(tree.accounted(posixpath.normpath(posixpath.join(place, name))) for place in places)
    }
    return [row for row, name in named if name in missing]
