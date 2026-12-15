import re

from quality import QualityError
from quality.declared import document, known_keys

PATH = ".quality/ports.yml"
SOURCES = "sources"
WILDCARD = re.compile(r"\*+")
MAX_LENGTH = 256
MAX_WILDCARDS = 2
MAX_RECURSIVE = 2


def port_sources(snapshot) -> list:
    """
    Args:
        snapshot: Snapshot of one side.

    Returns:
        The gitignore-style patterns `sources` of .quality/ports.yml lists,
        the files that define the repository's ports, such as
        `meta/services.yml`; empty without the file.

    Raises:
        QualityError: The file holds another key, or `sources` is missing or
            no non-empty list of non-empty strings.
    """
    declared = document(snapshot, PATH)
    if declared is None:
        return []
    known_keys(declared, (SOURCES,), PATH)
    patterns = declared.get(SOURCES)
    if not isinstance(patterns, list) or not patterns or not all(isinstance(item, str) and item for item in patterns):
        raise QualityError(f"{PATH}: {SOURCES} must be a non-empty list of globs")
    for pattern in patterns:
        if not bounded(pattern):
            raise QualityError(f"{PATH}: {SOURCES} glob {pattern[:MAX_LENGTH]!r} is too long, or holds more than {MAX_WILDCARDS} wildcards in one path segment or {MAX_RECURSIVE} `**`")
    return patterns


def bounded(pattern: str) -> bool:
    """
    Args:
        pattern: One glob of `sources`.

    Returns:
        False where the glob could make the regex pathspec compiles from it
        backtrack badly on a path: it is longer than MAX_LENGTH, or one
        segment holds more than MAX_WILDCARDS runs of `*`, or it holds more
        than MAX_RECURSIVE `**` (measured with pathspec 1.0.4: `*a*a*a*a*a*a*b`
        on 200 characters ran over 20 s).
    """
    segments = pattern.split("/")
    return (
        len(pattern) <= MAX_LENGTH
        and pattern.count("**") <= MAX_RECURSIVE
        and all(len(WILDCARD.findall(segment)) <= MAX_WILDCARDS for segment in segments)
    )
