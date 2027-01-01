import re
from pathlib import PurePosixPath

from .target import Change, blob_text, changed_paths, target_blobs

TEXT = ".md"
NO_GUIDE_NAME = re.compile(r"(?i)(?:changelog|changes|history|licen[cs]es?|copying|notices?|authors)(?:[-_.].*)?")
NO_GUIDE_FOLDER = frozenset({"requirements", "changelog", "changelogs", "licences", "licenses", "fixtures", "node_modules", "spec", "specs", "test", "testdata", "tests", "third_party", "upstream", "vendor"})
MADE = re.compile(r"(?i)\b(?:auto-?generated|(?:generated|made) by|do not edit)\b")
HEAD_LINES = 5


def is_guide(path: str) -> bool:
    """
    Args:
        path: Repository path of a file.

    Returns:
        Whether somebody acts on it by its place and name alone: a Markdown
        text such as SKILL.md, README.md or a page of docs/, but no
        requirement, changelog, licence, test data or copy of another project.
    """
    place = PurePosixPath(path)
    if place.suffix.lower() != TEXT or NO_GUIDE_NAME.fullmatch(place.stem):
        return False
    return not NO_GUIDE_FOLDER & {folder.lower() for folder in place.parts[:-1]}


def guides(change: Change) -> frozenset:
    """
    Args:
        change: The reviewed change.

    Returns:
        The guides it adds or changes, without one whose first lines say that
        a program makes it.
    """
    blobs = target_blobs(change, {path for path in changed_paths(change) if is_guide(path)})
    heads = {path: blob_text(change.repo, oid).split("\n")[:HEAD_LINES] for (path, _commit), oid in blobs.items()}
    return frozenset(path for path, lines in heads.items() if not any(map(MADE.search, lines)))
