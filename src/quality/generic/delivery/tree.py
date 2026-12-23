import bisect
import posixpath

from quality.linearglob import glob_spec

MOST_PATTERNS = 1000
MOST_CHARACTERS = 20_000
MOST_MATCHED = 5_000_000
UP = ".."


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

    Attributes:
        left: Characters of paths accounted() still looks up in the tree and
            its .gitignore files. Once they are used up, every path counts
            as accounted for.
    """

    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.names = {*snapshot.files, *snapshot.unchecked, *snapshot.irregular}
        self.ordered = sorted(self.names)
        self.endings = sorted(name[::-1] for name in self.names)
        self.ignores = {}
        self.texts = {}
        self.known = {}
        self.left = MOST_MATCHED

    def text(self, path: str) -> str:
        if path not in self.texts:
            self.texts[path] = self.snapshot.data(path).decode("utf-8", "replace") if path in self.snapshot.files else ""
        return self.texts[path]

    def ends(self, path: str) -> bool:
        """
        Args:
            path: A relative path.

        Returns:
            Whether a file of the tree has that path below some folder.
        """
        wanted = f"/{path}"[::-1]
        index = bisect.bisect_left(self.endings, wanted)
        return index < len(self.endings) and self.endings[index].startswith(wanted)

    def folder(self, path: str) -> bool:
        index = bisect.bisect_left(self.ordered, f"{path}/")
        return index < len(self.ordered) and self.ordered[index].startswith(f"{path}/")

    def holds(self, path: str) -> bool:
        return path in self.names or self.folder(path)

    def patterns(self, folder: str):
        """
        Args:
            folder: A folder relative to the root.

        Returns:
            The spec of its .gitignore, empty where it holds none. Its first
            MOST_PATTERNS lines within its first MOST_CHARACTERS count.
        """
        if folder not in self.ignores:
            text = self.text(posixpath.join(folder, ".gitignore"))
            whole = text if len(text) <= MOST_CHARACTERS else text[:MOST_CHARACTERS].rpartition("\n")[0]
            self.ignores[folder] = glob_spec(whole.split("\n", MOST_PATTERNS)[:MOST_PATTERNS])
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
        if target not in self.known:
            self.known[target] = self.left < 0 or self.found(target)
        return self.known[target]

    def found(self, target: str) -> bool:
        parts = target.split("/")
        if target == "." or set(parts) == {UP}:
            return True
        return parts[0] != UP and (self.holds(target) or self.brought(target, parts))

    def brought(self, target: str, parts: list) -> bool:
        for depth in range(len(parts)):
            self.left -= len(target)
            place = "/".join(parts[:depth])
            if self.left < 0 or place in self.snapshot.irregular or self.generated(place, "/".join(parts[depth:])):
                return True
            if depth and not self.folder(place):
                return False
        return False

    def generated(self, folder: str, rest: str) -> bool:
        patterns = self.patterns(folder)
        return bool(patterns.selects) and (patterns.match_file(rest) or patterns.match_file(f"{rest}/_"))
