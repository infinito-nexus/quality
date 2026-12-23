import posixpath
import re
from collections import defaultdict

import yaml

from quality.embedded.recipes import MAKE_VARIABLE, make_recipes
from quality.embedded.workflow import (
    LITERAL_STYLE,
    POSIX_SHELLS,
    default_shell,
    first_visit,
    mapping_items,
    mapping_value,
    scalar,
    sequence_items,
    step_shell,
)
from quality.gate import code_hit
from quality.generic.source.commands import TOP, Word, called, read
from quality.generic.source.make.guide import guide_gaps
from quality.generic.source.make.tree import COMMAND_NAME, EXPANSION, MAKEFILES, Tree
from quality.uniqueyaml import document

MAKES = frozenset({"make", "gmake"})
PUSH = "pushd"
POP = "popd"
MOVES = frozenset({"cd", PUSH, POP})
MISSED_SPACE = re.compile(r"([A-Za-z][A-Za-z0-9_]*-[A-Za-z0-9_-]*)=")
SWITCHES = "-[bBdeikLmnpqrRsStvw]*"
FOLDER_OPTION = re.compile(rf"(?:{SWITCHES}C|--directory(?:=|$))")
OTHER_FILE = re.compile(rf"{SWITCHES}f|--(?:make)?file\b")
VALUE_OPTION = re.compile(rf"{SWITCHES}[IjloW]")
HANDED_ON = re.compile(r"--|--command|.*\.sh")
KNOWN_PLACE = re.compile(r"(?i)\$[({]?_*(?:(?:(?:repo|repository|project|git|top|workspace)_?)?root(?:_?(?:dir|path|folder))?|(?:github_)?workspace|toplevel|ci_project_dir|pwd)_*(?![A-Za-z0-9_])|--show-toplevel|\bdirname\b|BASH_SOURCE|\$\{?0(?![0-9])")
OTHER_MACHINES = frozenset({"chroot", "docker", "docker-compose", "incus", "kubectl", "lxc", "machinectl", "nerdctl", "nsenter", "oc", "podman", "podman-compose", "ssh", "vagrant"})
EXPANDED = re.compile(r"[)}`]|\$\w+")
RECURSION = re.compile(r"(,\s*)?\"?\$[({]MAKE[)}]\"?")
RECIPE_PREFIX = re.compile(r"^\t[ \t@+-]*", re.M)
WORKFLOW_EXPRESSION = re.compile(r"\$\{\{[^{}\n]*\}\}")
ONE_SHELL = ".ONESHELL"
NO_NAME = re.compile(r"\W+")
WORKFLOW_KIND = "workflow"
MARKDOWN_KIND = "markdown"
CONTINUATION = "\\"
RUN = "run"
WORKING_FOLDER = "working-directory"
CHECKOUT = "actions/checkout@"


class Calls:
    """
    Args:
        tree: The makefiles of the tree.
        folder: Folder the calling file lies in, or the one its commands
            start in.
        start: Paths of the makefiles a `make` may read there.
    """

    def __init__(self, tree: Tree, folder: str, start: list):
        self.tree = tree
        self.folder = folder
        self.start = start

    def moved(self, word) -> list:
        """
        Args:
            word: The folder a `cd` or `make -C` names, or None.

        Returns:
            The makefiles a `make` may read there: for a folder of the tree
            its own, for an expansion that names the repository's root or
            the script's own place those the calling file started with, for
            `..` those of the folder it leads to, else none.
        """
        text = "" if word is None else word.value.replace('"', "")
        if not text:
            return []
        if EXPANSION in text or "`" in text:
            if not KNOWN_PLACE.search(text):
                return []
            text = EXPANDED.split(text)[-1].lstrip("/")
        return self.within(text) if text.strip("./-") or text.startswith("/") else self.climbed(text)

    def climbed(self, path: str) -> list:
        """
        Args:
            path: A folder spelled by dots alone, or nothing.

        Returns:
            The makefiles a `make` may read there.
        """
        if ".." not in path:
            return self.start
        place = posixpath.normpath(posixpath.join(self.folder, path))
        return self.tree.above("" if place == "." else place) if place in self.tree.folders or place == "." else []

    def within(self, path: str) -> list:
        for base in (self.folder, ""):
            place = posixpath.normpath(posixpath.join(base, path))
            if place in self.tree.folders:
                return self.tree.inside(place)
        return []

    def gaps(self, text: str) -> list:
        """
        Args:
            text: Shell text.

        Returns:
            The line of each make goal, or goal run into the variable after
            it, that no makefile it may read defines.
        """
        reader = read(text)
        if reader is None:
            return []
        found, places, left = [], {TOP: self.start}, defaultdict(list)
        for command in reader.commands:
            place = scoped(places, reader.parents, command.scope)
            words = command.words[called(command.words) :]
            if words and words[0].value in MOVES:
                places[command.scope] = self.entered(words, place, left[command.scope])
            else:
                found += self.missing(make_arguments(words), place)
        return found

    def entered(self, words: list, place: list, left: list) -> list:
        """
        Args:
            words: A `cd`, `pushd` or `popd` call.
            place: The makefiles a `make` may read before it.
            left: Those of each folder a `pushd` of the scope left, the last
                one last; updated in place.

        Returns:
            The makefiles a `make` may read after it, none where a `popd`
            leads to a folder the scope did not leave itself.
        """
        name, folder = words[0].value, words[1] if len(words) > 1 else None
        if name == POP:
            return left.pop() if left and folder is None else []
        if name == PUSH:
            left.append(place)
        return self.moved(folder)

    def missing(self, words: list, place: list) -> list:
        """
        Args:
            words: The arguments of a make call.
            place: The makefiles it may read.

        Returns:
            As gaps(), for that call.
        """
        goals, folders = split_arguments(words)
        for folder in folders:
            place = self.moved(folder)
        return [word.line for word in goals if (name := goal_of(word.value)) and self.unmet(place, name, word.value)]

    def unmet(self, place: list, name: str, text: str) -> bool:
        assigned = name != text and any(name in self.tree.known[self.tree.group(path)].variables for path in place)
        return not assigned and self.tree.lacks(place, name)


def split_arguments(words: list) -> tuple:
    """
    Args:
        words: The arguments of a make call.

    Returns:
        The words that are no option, and the folders of its `-C` options;
        neither where `-f` names a makefile of its own.
    """
    if any(OTHER_FILE.match(word.value) for word in words):
        return [], []
    goals, folders, waiting = [], [], None
    for word in words:
        folder = FOLDER_OPTION.match(word.value)
        if waiting is not None:
            waiting.append(word)
            waiting = None
        elif folder and folder.end() < len(word.value):
            folders.append(Word(word.value[folder.end() :], word.line, word.end))
        elif folder:
            waiting = folders
        elif VALUE_OPTION.fullmatch(word.value):
            waiting = []
        else:
            goals.append(word)
    return goals, folders


def goal_of(text: str) -> str | None:
    if COMMAND_NAME.fullmatch(text):
        return text
    missed = MISSED_SPACE.match(text)
    return missed[1] if missed else None


def scoped(places: dict, parents: dict, scope: int) -> list:
    """
    Args:
        places: Scope to the makefiles a `make` reads there; the scope is
            added with those of the nearest scope around it.
        parents: Per scope the scope around it.
        scope: Scope of a command.

    Returns:
        The makefiles of that scope.
    """
    passed = []
    around = scope
    while around not in places:
        passed.append(around)
        around = parents[around]
    for inner in passed:
        places[inner] = places[around]
    return places[scope]


def make_arguments(words: list) -> list:
    """
    Args:
        words: A command without its wrappers.

    Returns:
        The words after `make`, also where a script or `--` hands the rest
        on as a command; empty where the command calls no make, or a program
        such as `kubectl exec` runs it on another machine.
    """
    if words and posixpath.basename(words[0].value) in OTHER_MACHINES:
        return []
    for place, word in enumerate(words):
        if posixpath.basename(word.value) in MAKES and (not place or HANDED_ON.fullmatch(words[place - 1].value)):
            return words[place + 1 :]
    return []


def recipe_shell(text: str) -> str:
    """
    Args:
        text: Content of a makefile.

    Returns:
        make_recipes() of it, with `$(MAKE)` as `make`, every other variable
        as a shell parameter, whose text no reader takes for a goal, and the
        `@`, `-` and `+` before a command dropped.
    """
    called_make = RECURSION.sub(lambda found: ";make" if found[1] else "make", text)
    return RECIPE_PREFIX.sub("\t", make_recipes(MAKE_VARIABLE.sub(r"$${\1}", called_make)))


def workflow_steps(data: bytes) -> list:
    """
    Args:
        data: Content of a workflow.

    Returns:
        (run node, working directory or None) of each step bash or sh runs,
        the steps of a job that checks out another repository left out.
    """
    root = document(data)
    found, seen = {}, set()
    for _, job in mapping_items(mapping_value(root, "jobs")):
        listed = mapping_value(job, "steps")
        steps = sequence_items(listed) if first_visit(seen, id(listed)) else []
        if any(map(foreign_checkout, steps)):
            continue
        shells, folders = (default_shell(job), default_shell(root)), [default_folder(job), default_folder(root)]
        for step in steps:
            run = posix_run(step, shells)
            if run is not None:
                places = filter(None, [scalar(mapping_value(step, WORKING_FOLDER)), *folders])
                found.setdefault(id(run), (run, next(places, None)))
    return list(found.values())


def posix_run(step: yaml.Node, shells: tuple) -> yaml.ScalarNode | None:
    """
    Args:
        step: A step of a job.
        shells: The default shell of the job and of the workflow.

    Returns:
        Its `run:` value where bash or sh runs it, else None.
    """
    run = mapping_value(step, RUN)
    return run if isinstance(run, yaml.ScalarNode) and step_shell(step, shells) in POSIX_SHELLS else None


def default_folder(scope) -> str | None:
    return scalar(mapping_value(mapping_value(mapping_value(scope, "defaults"), RUN), WORKING_FOLDER))


def foreign_checkout(step) -> bool:
    named = scalar(mapping_value(step, "uses")) or ""
    options = mapping_value(step, "with")
    return named.startswith(CHECKOUT) and mapping_value(options, "repository") is not None and mapping_value(options, "path") is None


def workflow_gaps(tree: Tree, data: bytes) -> list:
    """
    Args:
        tree: The makefiles of the tree.
        data: Content of a workflow.

    Returns:
        The line of each make goal of its steps that no makefile defines; a
        script that is no literal block counts on its first line.
    """
    found = []
    for run, folder in workflow_steps(data):
        start = tree.inside("" if folder is None else posixpath.normpath(folder).removeprefix("."))
        first = run.start_mark.line + 1
        script = WORKFLOW_EXPRESSION.sub(expression_name, run.value)
        found += [first + line if run.style == LITERAL_STYLE else first for line in Calls(tree, "", start).gaps(script)]
    return found


def expression_name(found) -> str:
    return "$" + NO_NAME.sub("_", found.group())


def makefile_gaps(tree: Tree, path: str, text: str) -> list:
    """
    Args:
        tree: The makefiles of the tree.
        path: A makefile.
        text: Its content.

    Returns:
        The line of each goal its recipes make and no makefile defines.
    """
    folder = posixpath.dirname(path)
    calls = Calls(tree, folder, [path] if posixpath.basename(path) in MAKEFILES else [path, *tree.above(folder)])
    return [first + line for first, script in recipe_scripts(text) for line in calls.gaps(script)]


def recipe_scripts(text: str) -> list:
    """
    Args:
        text: Content of a makefile.

    Returns:
        (lines before it, script) per script its recipes hand to a shell:
        each recipe line with those it continues in, or under .ONESHELL each
        recipe.
    """
    scripts, continued, whole = [], False, ONE_SHELL in text
    for index, line in enumerate(recipe_shell(text).split("\n")):
        if continued:
            scripts[-1][1].append(line)
        elif line.strip():
            scripts.append((index, [line]))
        continued = line.endswith(CONTINUATION) or (whole and bool(line.strip()))
    return [(first, "\n".join(lines)) for first, lines in scripts]


def missing_goals(item, snapshot) -> list:
    """
    Args:
        item: Bound rule and the scripts, makefiles, workflows and agent
            guides it judges.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per line that makes a goal no makefile defines.
    """
    tree = Tree(snapshot)
    hits = []
    for path in item.files:
        data = snapshot.data(path)
        kinds = snapshot.kinds_of(path)
        if WORKFLOW_KIND in kinds:
            rows = workflow_gaps(tree, data)
        elif path in tree.files:
            rows = makefile_gaps(tree, path, data.decode("utf-8", "replace"))
        else:
            folder = posixpath.dirname(path)
            calls, text = Calls(tree, folder, tree.above(folder)), data.decode("utf-8", "replace")
            rows = guide_gaps(calls, text) if MARKDOWN_KIND in kinds else calls.gaps(text)
        hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in sorted(set(rows))]
    return hits
