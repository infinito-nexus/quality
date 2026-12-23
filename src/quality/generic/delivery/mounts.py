import bisect
import posixpath
import re

from quality.linearglob import glob_spec

LONGEST_PATH = 4096
MOST_SOURCES = 1000
MOST_PATTERNS = 1000
UP = ".."
VARIABLE = re.compile(r"\$(?:\{(\w+)[^${}]*\}|(\w+))")
ASSIGNMENT = re.compile(r"^(?:export[ \t]+)?(\w+)=([^\n]*)$", re.MULTILINE)


def expanded(source: str, tables: list) -> str | None:
    """
    Args:
        source: A bind source as the compose file writes it.
        tables: Variable names to values, the table that wins first.

    Returns:
        The source with its variables filled in, or None when a table names
        one of them nowhere, a value holds a variable of its own or the
        path is longer than any file system takes.
    """
    if len(source) > LONGEST_PATH:
        return None
    names = [braced or plain for braced, plain in VARIABLE.findall(source)]
    values = {name: next((table[name] for table in tables if name in table), "$") for name in names}
    if len(source) + sum(len(values[name]) for name in names) > LONGEST_PATH:
        return None
    text = VARIABLE.sub(lambda found: values[found[1] or found[2]], source)
    return None if "$" in text else text


def above(folder: str) -> list:
    """
    Args:
        folder: A folder relative to the root, empty for the root.

    Returns:
        The folder and every folder above it, the root last.
    """
    parts = folder.split("/") if folder else []
    return ["/".join(parts[:depth]) for depth in range(len(parts), -1, -1)]


class Tree:
    """
    Args:
        snapshot: Snapshot of the whole tree or index.
        env_files: Names of the files that set the variables of a compose
            file, the one that wins first.
    """

    def __init__(self, snapshot, env_files: list):
        self.snapshot = snapshot
        self.env_files = env_files
        self.names = {*snapshot.files, *snapshot.unchecked, *snapshot.irregular}
        self.ordered = sorted(self.names)
        self.tables = {}
        self.ignores = {}

    def folder(self, path: str) -> bool:
        index = bisect.bisect_left(self.ordered, f"{path}/")
        return index < len(self.ordered) and self.ordered[index].startswith(f"{path}/")

    def variables(self, folder: str) -> list:
        """
        Args:
            folder: Folder of a compose file.

        Returns:
            The variables of each env file in it and in the folders above.
        """
        paths = [posixpath.join(place, name) for place in above(folder) for name in self.env_files]
        for path in paths:
            if path in self.snapshot.files and path not in self.tables:
                text = self.snapshot.data(path).decode("utf-8", "replace")
                self.tables[path] = {name: value.strip().strip("\"'") for name, value in ASSIGNMENT.findall(text)}
        return [self.tables[path] for path in paths if path in self.tables]

    def patterns(self, folder: str):
        """
        Args:
            folder: A folder relative to the root.

        Returns:
            The spec of its .gitignore, empty where it holds none. The
            first MOST_PATTERNS lines count.
        """
        if folder not in self.ignores:
            path = posixpath.join(folder, ".gitignore")
            text = self.snapshot.data(path).decode("utf-8", "replace") if path in self.snapshot.files else ""
            self.ignores[folder] = glob_spec(text.split("\n", MOST_PATTERNS)[:MOST_PATTERNS])
        return self.ignores[folder]

    def accounted(self, target: str) -> bool:
        """
        Args:
            target: A normalised path relative to the root.

        Returns:
            Whether it is there for whoever clones the repository: it is a
            file or folder of the tree, stands below a link or submodule,
            is named by a .gitignore and so generated, or only leads up to
            a folder that holds the clone.
        """
        parts = target.split("/")
        if target == "." or set(parts) == {UP}:
            return True
        if parts[0] == UP:
            return False
        if target in self.names or self.folder(target):
            return True
        for depth in range(len(parts)):
            place = "/".join(parts[:depth])
            if place in self.snapshot.irregular:
                return True
            if depth and not self.folder(place):
                return False
            rest = "/".join(parts[depth:])
            if self.patterns(place).match_file(rest) or self.patterns(place).match_file(f"{rest}/_"):
                return True
        return False


def missing_sources(sources: list, folder: str, tree: Tree) -> list:
    """
    Args:
        sources: (line, source) per bind mount of a compose file.
        folder: Folder of the file.
        tree: The Tree it is part of.

    Returns:
        The line of each relative source that is accounted for from neither
        the folder of the file nor a folder above it, since a compose
        project may start in each of them. The first MOST_SOURCES missing
        ones count.
    """
    tables = tree.variables(folder)
    places = above(folder)
    rows = []
    for row, source in sources:
        path = expanded(source, tables)
        if path is None or not path.startswith("."):
            continue
        if not any(tree.accounted(posixpath.normpath(posixpath.join(place, path))) for place in places):
            rows.append(row)
            if len(rows) == MOST_SOURCES:
                break
    return sorted(set(rows))
