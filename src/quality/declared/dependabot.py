from dataclasses import dataclass

import yaml

from quality.embedded.workflow import mapping_value, scalar, sequence_items
from quality.linearglob import GlobSpec, glob_spec
from quality.uniqueyaml import document

CONFIGS = (".github/dependabot.yml", ".github/dependabot.yaml")
STAR, STARS = "*", "**"
LITERAL = str.maketrans({"\\": "\\\\", "[": "\\[", "?": "\\?"})
LITERAL_START = ("!", "#")
MOST_CHARACTERS = 50_000


class Folders:
    """
    Args:
        rows: (line, pattern) per `directory` value of one ecosystem, `*`
            in it for one folder level and `**` for any depth.
    """

    def __init__(self, rows: list):
        parts = [(line, [part for part in pattern.strip().split("/") if part]) for line, pattern in rows]
        self.spec = glob_spec(["/" + "/".join(named).translate(LITERAL) for _, named in parts if named])
        places = iter(self.spec.selects)
        self.rows = [(line, names_root(named), next(places) if named else None) for line, named in parts]
        self.rooted = any(rooted for _, rooted, _ in self.rows)
        self.everything = any(place is None for _, _, place in self.rows)

    def holds(self, folder: str) -> bool:
        """
        Args:
            folder: A folder relative to the root, empty for the root.

        Returns:
            Whether a pattern names that folder itself.
        """
        return self.spec.naming(folder) != 0 if folder else self.rooted

    def covers(self, folder: str) -> bool:
        """
        Args:
            folder: As for holds().

        Returns:
            Whether a pattern names that folder or one above it.
        """
        return self.everything or (self.spec.match_file(folder) if folder else self.rooted)

    def unheld(self, folders: set) -> list:
        """
        Args:
            folders: Folders as for holds().

        Returns:
            The line of each pattern that names none of them.
        """
        named = 0
        for folder in folders - {""}:
            named |= self.spec.naming(folder)
        held = [(rooted and "" in folders) or (place is not None and named >> place & 1) for _, rooted, place in self.rows]
        return [row[0] for row, holds in zip(self.rows, held, strict=True) if not holds]


def names_root(parts: list) -> bool:
    return all(part == STARS for part in parts[:-1]) and parts[-1:] in ([], [STAR], [STARS])


@dataclass(frozen=True)
class Update:
    """
    Args:
        folders: The Folders its entries name.
        excluded: Spec of their `exclude-paths`.
    """

    folders: Folders
    excluded: GlobSpec


def literal_start(pattern: str) -> str:
    return f"\\{pattern}" if pattern.startswith(LITERAL_START) else pattern


def directories(entry) -> list:
    listed = mapping_value(entry, "directories")
    named = sequence_items(listed) if listed is not None else [mapping_value(entry, "directory")]
    return [node for node in named if isinstance(node, yaml.ScalarNode)]


def updates(data: bytes) -> dict | None:
    """
    Args:
        data: Content of dependabot.yml.

    Returns:
        Each package ecosystem to the Update its entries make together;
        empty where the file is no valid update list, None where its
        directories and `exclude-paths` hold more than MOST_CHARACTERS.
    """
    listed = {}
    left = MOST_CHARACTERS
    entries = sequence_items(mapping_value(document(data), "updates"))
    for entry in {id(node): node for node in entries}.values():
        ecosystem = scalar(mapping_value(entry, "package-ecosystem"))
        if ecosystem is None:
            continue
        named = directories(entry)
        excluded = [scalar(node) or "" for node in sequence_items(mapping_value(entry, "exclude-paths"))]
        left -= len(named) + len(excluded) + sum(len(node.value) for node in named) + sum(map(len, excluded))
        if left < 0:
            return None
        rows, paths = listed.setdefault(ecosystem, ([], []))
        rows += [(node.start_mark.line + 1, node.value) for node in named]
        paths += map(literal_start, excluded)
    return {ecosystem: Update(Folders(rows), glob_spec(paths)) for ecosystem, (rows, paths) in listed.items()}
