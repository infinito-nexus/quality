import posixpath
import re
from dataclasses import dataclass, field

from quality.gate import code_hit
from quality.generic.source.make.reader import (
    PATH_MARKS,
    REFERENCE,
    Makefile,
    names_a_path,
)

MAKEFILES = ("GNUmakefile", "makefile", "Makefile")
FOLDED_NAMES = frozenset(name.lower() for name in MAKEFILES)
FRAGMENT = ".mk"
COMMAND_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
OBJECT_RULES = re.compile(r"(?i)dep|\.d\b|\.env\b")
WILDCARD = re.compile(r"[*?\[]")
EXPANSION = "$"
PATTERN = "%"
OWN_NAME = re.compile(r"\$[({]?@")
STARTS = 16
CONVENTIONAL = frozenset({"FORCE", "TAGS", "tags"})


@dataclass
class Known:
    """
    Attributes:
        defined: Names the rules of a group of makefiles define.
        declared: Names their .PHONY lines declare.
        needed: Words of their prerequisites.
        variables: Variables they assign or read.
        generated: Whether a rule may define names no text spells out.
        computed: Whether a .PHONY line declares such names.
    """

    defined: set = field(default_factory=set)
    declared: set = field(default_factory=set)
    needed: set = field(default_factory=set)
    variables: set = field(default_factory=set)
    generated: bool = False
    computed: bool = False

    def learn(self, makefile: Makefile) -> None:
        self.generated |= makefile.evaluates
        self.variables |= makefile.variables
        defined, unknown = spelled(makefile, [word for rule in makefile.rules for word, _ in rule.names])
        self.defined |= defined
        self.generated |= not all(names_a_path(word) for word in unknown)
        declared, unknown = spelled(makefile, [word for word, _ in makefile.phony])
        self.declared |= declared
        self.computed |= bool(unknown)
        self.needed.update(word for rule in makefile.rules for word in rule.needs)


def spelled(makefile: Makefile, words: list) -> tuple:
    """
    Args:
        makefile: One makefile.
        words: Words of its target or .PHONY lines.

    Returns:
        The names they stand for, and the words whose names the file does
        not tell.
    """
    names, unknown = set(), []
    for word in dict.fromkeys(words):
        found = None if PATTERN in word else makefile.words(word)
        names.update(found or [])
        if found is None:
            unknown.append(word)
    return names, unknown


class Tree:
    """
    Args:
        snapshot: Snapshot of the whole tree or index.

    Attributes:
        files: Path to Makefile of every makefile and fragment of the tree
            and of every other file one of them includes.
        folders: Every folder of the tree, the root as an empty name.
        known: Per group() the Known of its files.
    """

    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.folders = {""}
        self.fragments = {}
        self.files = {}
        self.groups = {}
        self.known = {}
        pending, unread = [], set()
        for path in snapshot.files:
            self.add_folders(posixpath.dirname(path))
            if posixpath.basename(path).lower() in FOLDED_NAMES or path.lower().endswith(FRAGMENT):
                pending.append(path)
                self.fragments.setdefault(posixpath.dirname(path), []).append(path)
        while pending:
            path = pending.pop()
            if path not in self.files:
                self.files[path] = Makefile(snapshot.data(path).decode("utf-8", "replace"))
                pending += self.joined(path, unread)
        for path, makefile in self.files.items():
            known = self.known.setdefault(self.group(path), Known())
            known.learn(makefile)
            known.generated |= path in unread or path in snapshot.links

    def add_folders(self, folder: str) -> None:
        while folder not in self.folders:
            self.folders.add(folder)
            folder = posixpath.dirname(folder)

    def group(self, path: str) -> str:
        """
        Args:
            path: A file of the tree.

        Returns:
            The file that stands for every file its includes tie it to.
        """
        root = path
        while root in self.groups:
            root = self.groups[root]
        while path != root:
            self.groups[path], path = root, self.groups[path]
        return root

    def joined(self, path: str, unread: set) -> list:
        """
        Args:
            path: A makefile just read.
            unread: Makefiles with an include that names no file of the
                tree; extended in place, unless the include reads like
                generated object rules or an env file.

        Returns:
            The files it includes, each now in its group.
        """
        found, above = [], ancestors(posixpath.dirname(path))
        starts = [*above[:STARTS], *above[STARTS:][-1:]]
        for word in dict.fromkeys(self.files[path].includes):
            included = self.included(starts, word)
            found += included
            if not included and not OBJECT_RULES.search(word):
                unread.add(path)
        for other in found:
            root = self.group(path)
            if self.group(other) != root:
                self.groups[self.group(other)] = root
        return found

    def included(self, starts: list, word: str) -> list:
        """
        Args:
            starts: The folders make may start in: that of the including
                file, the STARTS nearest above it, and the root.
            word: The path it includes.

        Returns:
            The files of the tree it names, looked up from each of them; a
            wildcard stands for every fragment of its folder.
        """
        tail = REFERENCE.sub("", word).lstrip("/")
        if EXPANSION in tail:
            return []
        for start in starts:
            place = posixpath.normpath(posixpath.join(start, tail))
            if place in self.snapshot.files:
                return [place]
            if WILDCARD.search(tail) and posixpath.dirname(place) in self.fragments:
                return self.whole(posixpath.dirname(place))
        return []

    def whole(self, folder: str) -> list:
        near = self.fragments[folder]
        self.fragments[folder] = near[:1]
        for other in near[1:]:
            if self.group(other) != self.group(near[0]):
                self.groups[self.group(other)] = self.group(near[0])
        return near

    def above(self, folder: str) -> list:
        """
        Args:
            folder: A folder of the tree.

        Returns:
            The makefile of that folder and of each folder above it.
        """
        return [path for start in ancestors(folder) for path in self.inside(start)]

    def inside(self, folder: str) -> list:
        """
        Args:
            folder: A folder of the tree.

        Returns:
            The makefile a `make` in that folder reads, if it has one.
        """
        return [path for name in MAKEFILES if (path := posixpath.join(folder, name)) in self.files][:1]

    def lacks(self, makefiles: list, name: str) -> bool:
        """
        Args:
            makefiles: Paths of makefiles.
            name: A goal.

        Returns:
            Whether there is one and none defines the goal or may define it
            by a name its text does not spell out.
        """
        known = [self.known[self.group(path)] for path in makefiles]
        return bool(known) and not any(name in one.defined or one.generated for one in known)


def ancestors(folder: str) -> list:
    """
    Args:
        folder: A folder relative to the root, the root as an empty name.

    Returns:
        The folder and each one above it, the root last.
    """
    found = [folder]
    while folder:
        folder = posixpath.dirname(folder)
        found.append(folder)
    return found


class Builds:
    """
    Args:
        makefile: A makefile.

    Attributes:
        paths: Per prerequisite in it whether it names files.
        values: Per variable of it the names it stands for.
    """

    def __init__(self, makefile: Makefile):
        self.paths = {need: is_path(makefile, need) for need in {need for rule in makefile.rules for need in rule.needs}}
        self.values = {name: frozenset(makefile.words(f"$({name})") or []) for name in makefile.values}

    def names(self, rule) -> set:
        """
        Args:
            rule: Rule of the makefile.

        Returns:
            The words that read as a file the rule builds: the targets its
            recipe names, also through a variable, or without a recipe those
            an implicit rule links from an object such as `name.o`; every
            target of it where the recipe writes `$@` or every prerequisite
            is a path.
        """
        goals, recipe = {name for name, _ in rule.names}, "\n".join(rule.recipe)
        if OWN_NAME.search(recipe) or (rule.needs and all(map(self.paths.get, rule.needs))):
            return goals
        if not rule.recipe:
            return {need.partition(".")[0] for need in rule.needs if "." in need}
        used = (self.values[name] for name in self.values.keys() & REFERENCE.findall(recipe))
        return goals.intersection(COMMAND_NAME.findall(recipe)).union(*map(goals.intersection, used))


def is_path(makefile: Makefile, word: str) -> bool:
    """
    Args:
        makefile: A makefile.
        word: A prerequisite in it.

    Returns:
        Whether it names files; a variable whose names the file does not
        tell is taken for a list of them.
    """
    names = makefile.words(word)
    return names is None or (bool(names) and all(any(mark in name for mark in PATH_MARKS) for name in names))


def undeclared(makefile: Makefile, known: Known) -> list:
    """
    Args:
        makefile: One makefile.
        known: The Known of its group.

    Returns:
        The line of each target named like a command that no .PHONY line
        declares and no rule builds as a file, see Builds. `FORCE` is meant
        to name no file, and `tags` is what its program writes.
    """
    if known.computed:
        return []
    first, built, builds = {}, set(CONVENTIONAL), Builds(makefile)
    for rule in makefile.rules:
        names = {name: line for name, line in rule.names if COMMAND_NAME.fullmatch(name) and name not in known.declared}
        for name, line in names.items():
            first.setdefault(name, line)
        built |= builds.names(rule) & names.keys()
    return [line for name, line in first.items() if name not in built]


def orphaned(makefile: Makefile, known: Known) -> list:
    """
    Args:
        makefile: One makefile.
        known: The Known of its group.

    Returns:
        The line of each .PHONY word that names a target no rule defines or
        needs.
    """
    if known.generated:
        return []
    lines = {word: line for word, line in reversed(makefile.phony)}
    return [line for word, line in lines.items() if any(name not in known.defined and name not in known.needed for name in makefile.words(word) or [])]


def phony_gaps(item, snapshot) -> list:
    """
    Args:
        item: Bound rule and the makefiles it judges.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per line with a target that undeclared() or a .PHONY
        word that orphaned() names.
    """
    tree = Tree(snapshot)
    hits = []
    for path in item.files:
        makefile, known = tree.files[path], tree.known[tree.group(path)]
        rows = sorted({*undeclared(makefile, known), *orphaned(makefile, known)})
        hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in rows]
    return hits
