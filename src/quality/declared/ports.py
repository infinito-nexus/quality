import re

from quality import QualityError
from quality.declared import document, known_keys
from quality.ruledata import require

PATH = ".quality/ports.yml"
SOURCES = "sources"
WILDCARD = re.compile(r"\*+")
WHERE = "declared_globs of clean.duplicate-port"


def port_sources(snapshot, limits: dict) -> list:
    """
    Args:
        snapshot: Snapshot of one side.
        limits: `declared_globs` of the rule: `length`, `wildcards` and
            `recursive`, the bounds `bounded` holds each glob to.

    Returns:
        The gitignore-style patterns `sources` of .quality/ports.yml lists,
        the files that define the repository's ports, such as
        `meta/services.yml`; empty without the file.

    Raises:
        QualityError: The file holds another key, or `sources` is missing or
            no non-empty list of non-empty strings, or a glob breaks a bound
            of `limits`, or `limits` misses one.
    """
    declared = document(snapshot, PATH)
    if declared is None:
        return []
    known_keys(declared, (SOURCES,), PATH)
    patterns = declared.get(SOURCES)
    if not isinstance(patterns, list) or not patterns or not all(isinstance(item, str) and item for item in patterns):
        raise QualityError(f"{PATH}: {SOURCES} must be a non-empty list of globs")
    length, wildcards, recursive = (require(limits, key, WHERE) for key in ("length", "wildcards", "recursive"))
    for pattern in patterns:
        if not bounded(pattern, length, wildcards, recursive):
            raise QualityError(f"{PATH}: {SOURCES} glob {pattern[:length]!r} is too long, or holds more than {wildcards} wildcards in one path segment or {recursive} `**`")
    return patterns


def bounded(pattern: str, length: int, wildcards: int, recursive: int) -> bool:
    """
    Args:
        pattern: One glob of `sources`.
        length: Most characters of the glob.
        wildcards: Most runs of `*` in one path segment.
        recursive: Most `**` in the glob.

    Returns:
        False where the glob could make the regex pathspec compiles from it
        backtrack badly on a path: it breaks one of the bounds (measured with
        pathspec 1.0.4: `*a*a*a*a*a*a*b` on 200 characters ran over 20 s).
    """
    segments = pattern.split("/")
    return (
        len(pattern) <= length
        and pattern.count("**") <= recursive
        and all(len(WILDCARD.findall(segment)) <= wildcards for segment in segments)
    )
