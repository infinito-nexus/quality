import re

from quality import QualityError
from quality.declared import document, known_keys
from quality.ruledata import require

PATH = ".quality/ports.yml"
SOURCES = "sources"
WILDCARD = re.compile(r"\*+")
WHERE = "declared_globs of clean.duplicate-port"
BOUNDS = ("count", "length", "wildcards", "recursive", "star_run", "total")


def port_sources(snapshot, limits: dict) -> list:
    """
    Args:
        snapshot: Snapshot of one side.
        limits: `declared_globs` of the rule: `count`, the most globs
            `sources` lists, and the other BOUNDS `bounded` holds each glob
            to.

    Returns:
        The gitignore-style patterns `sources` of .quality/ports.yml lists,
        the files that define the repository's ports, such as
        `meta/services.yml`; empty without the file.

    Raises:
        QualityError: The file holds another key, or `sources` is missing or
            no non-empty list of non-empty strings, or it lists more globs
            than `count`, or a glob breaks a bound of `limits`, or `limits`
            misses one.
    """
    declared = document(snapshot, PATH)
    if declared is None:
        return []
    known_keys(declared, (SOURCES,), PATH)
    patterns = declared.get(SOURCES)
    if not isinstance(patterns, list) or not patterns or not all(isinstance(item, str) and item for item in patterns):
        raise QualityError(f"{PATH}: {SOURCES} must be a non-empty list of globs")
    within_bounds(patterns, {key: require(limits, key, WHERE) for key in BOUNDS})
    return patterns


def within_bounds(patterns: list, bounds: dict) -> None:
    """
    Args:
        patterns: The globs of `sources`.
        bounds: Every key of BOUNDS: `count`, the most globs, and the bounds
            `bounded` holds each glob to.

    Raises:
        QualityError: There are more globs than `count`, or a glob breaks a
            bound.
    """
    if len(patterns) > bounds["count"]:
        raise QualityError(f"{PATH}: {SOURCES} lists {len(patterns)} globs, more than the {bounds['count']} allowed")
    for pattern in patterns:
        if not bounded(pattern, bounds):
            raise QualityError(
                f"{PATH}: {SOURCES} glob {pattern[: bounds['length']]!r} is too long, or holds more than {bounds['wildcards']} wildcards in one path segment, "
                f"{bounds['total']} in all, {bounds['recursive']} `**` or {bounds['star_run']} consecutive `*`"
            )


def bounded(pattern: str, bounds: dict) -> bool:
    """
    Args:
        pattern: One glob of `sources`.
        bounds: `length`, the most characters of the glob; `wildcards`, the
            most runs of `*` in one path segment; `total`, the most runs of
            `*` in the whole glob, since `**` lets the segments between two of
            them backtrack together; `recursive`, the most `**`; `star_run`,
            the most consecutive `*` in a run, since pathspec compiles each
            star of a longer run into a quantifier of its own.

    Returns:
        False where the glob could make the regex pathspec compiles from it
        backtrack badly on a path: it breaks one of the bounds (measured with
        pathspec 1.0.4: `*a*a*a*a*a*a*b` on 200 characters ran over 20 s,
        `*****a*b` on 100 characters over 4 s, `**/` and eight `*a*a/`
        segments before `**/*a*b` on 239 characters 12 s, each further
        segment four times as long).
    """
    runs = WILDCARD.findall(pattern)
    return (
        len(pattern) <= bounds["length"]
        and len(runs) <= bounds["total"]
        and pattern.count("**") <= bounds["recursive"]
        and all(len(run) <= bounds["star_run"] for run in runs)
        and all(len(WILDCARD.findall(segment)) <= bounds["wildcards"] for segment in pattern.split("/"))
    )
