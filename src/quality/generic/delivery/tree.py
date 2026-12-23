import bisect
import posixpath

from quality.linearglob import glob_spec

MOST_PATTERNS = 1000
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
    """

    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.names = {*snapshot.files, *snapshot.unchecked, *snapshot.irregular}
        self.ordered = sorted(self.names)
        self.endings = sorted(name[::-1] for name in self.names)
        self.ignores = {}
        self.texts = {}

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
            The spec of its .gitignore, empty where it holds none. The
            first MOST_PATTERNS lines count.
        """
        if folder not in self.ignores:
            text = self.text(posixpath.join(folder, ".gitignore"))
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
        if self.holds(target):
            return True
        for depth in range(len(parts)):
            place = "/".join(parts[:depth])
            if place in self.snapshot.irregular or self.generated(place, "/".join(parts[depth:])):
                return True
            if depth and not self.folder(place):
                return False
        return False

    def generated(self, folder: str, rest: str) -> bool:
        patterns = self.patterns(folder)
        return patterns.match_file(rest) or patterns.match_file(f"{rest}/_")
