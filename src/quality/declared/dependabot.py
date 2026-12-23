from dataclasses import dataclass

import yaml

from quality.embedded.workflow import (
    mapping_items,
    mapping_value,
    scalar,
    sequence_items,
)
from quality.linearglob import EXACT, NONE, GlobSpec, compile_glob, glob_spec

CONFIGS = (".github/dependabot.yml", ".github/dependabot.yaml")
STAR, STARS = "*", "**"
LITERAL = str.maketrans({"\\": "\\\\", "[": "\\[", "?": "\\?"})


class Folders:
    """
    Args:
        pattern: A `directory` value of dependabot.yml, `*` for one folder
            level and `**` for any depth.
    """

    def __init__(self, pattern: str):
        parts = [part for part in pattern.strip().split("/") if part]
        self.root = all(part == STARS for part in parts[:-1]) and parts[-1:] in ([], [STAR], [STARS])
        self.everything = not parts
        self.glob = compile_glob("/" + "/".join(parts).translate(LITERAL))

    def holds(self, folder: str) -> bool:
        """
        Args:
            folder: A folder relative to the root, empty for the root.

        Returns:
            Whether the pattern names that folder itself.
        """
        if not folder or self.glob is None:
            return not folder and self.root
        return self.glob.matches(folder.split("/")) == EXACT

    def covers(self, folder: str) -> bool:
        """
        Args:
            folder: As for holds().

        Returns:
            Whether the pattern names that folder or one above it.
        """
        if self.everything or not folder:
            return self.root
        return self.glob is not None and self.glob.matches(folder.split("/")) != NONE


@dataclass(frozen=True)
class Update:
    """
    Args:
        line: Line of the directory in dependabot.yml, counted from 1.
        folders: The Folders it names.
        excluded: Spec of the `exclude-paths` of its entry.
    """

    line: int
    folders: Folders
    excluded: GlobSpec


def updates(data: bytes) -> dict:
    """
    Args:
        data: Content of dependabot.yml.

    Returns:
        Each package ecosystem to its Update per directory; empty where the
        file is no valid update list.
    """
    try:
        root = yaml.compose(data, Loader=yaml.SafeLoader)
    except (yaml.YAMLError, RecursionError):
        return {}
    found = {}
    for entry in sequence_items(mapping_value(root, "updates")):
        ecosystem = scalar(mapping_value(entry, "package-ecosystem"))
        listed = mapping_value(entry, "directories")
        named = sequence_items(listed) if listed is not None else [mapping_value(entry, "directory")]
        excluded = glob_spec([scalar(node) or "" for node in sequence_items(mapping_value(entry, "exclude-paths"))])
        rows = [Update(node.start_mark.line + 1, Folders(node.value), excluded) for node in named if isinstance(node, yaml.ScalarNode)]
        if ecosystem is not None and mapping_items(entry):
            found.setdefault(ecosystem, []).extend(rows)
    return found
