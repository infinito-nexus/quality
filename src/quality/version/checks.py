from quality.gate import code_hit
from quality.ruledata import gitignore_spec, require
from quality.version.literal import literal_places
from quality.version.pinrules import BUILTINS as PIN_BUILTINS
from quality.version.spot import copies_of, pairs_of, source_versions


def drifted(version: str, pinned: set) -> str | None:
    """
    Args:
        version: Version a copy spells.
        pinned: Every version the source pins.

    Returns:
        The message of a copy no source pin agrees with, else None.
    """
    return None if version in pinned else f"{version} against {', '.join(sorted(pinned))}"


def literal(version: str, _pinned: set) -> str:
    """
    Args:
        version: Version a copy spells.
        _pinned: Unused; any literal copy is a finding.

    Returns:
        The message of the literal copy.
    """
    return f"literal {version}"


def build_files(item, paths: list, sources: dict) -> list:
    """
    Args:
        item: Bound rule whose `files` patterns name the build files.
        paths: Candidate files.
        sources: Ecosystem to its source patterns, which are no build files.

    Returns:
        The candidates that are build files outside the rule's excludes.
    """
    rule = item.binding.rule
    named = gitignore_spec(require(item.binding.settings, "files", f"enforcer of {rule.id}"))
    pinning = gitignore_spec([pattern for patterns in sources.values() for pattern in patterns])
    return [path for path in paths if named.match_file(path) and not pinning.match_file(path) and not rule.excludes(path)]


def spot_hits(item, snapshot, judge) -> list:
    """
    Args:
        item: Bound rule; settings carry the `pairs` catalogue, the `sources`
            patterns per ecosystem and the `files` of the run.
        snapshot: Snapshot of the whole tree or index.
        judge: drifted or literal.

    Returns:
        A finding per copy the judge names, for each pair whose source the
        snapshot pins. Copies are looked for in every build file when a file
        of the run pins the source, such as a Dependabot bump of the
        lockfile, else in the build files of the run. A copy computed from
        the source spells no version and is never found.
    """
    rule, settings = item.binding.rule, item.binding.settings
    where = f"enforcer of {rule.id}"
    sources = require(settings, "sources", where)
    hits = []
    for pair in pairs_of(settings, where):
        pinned = source_versions(snapshot, pair, require(sources, pair.ecosystem, where))
        candidates = snapshot.paths() if pinned.keys() & set(item.files) else item.files
        versions = set().union(*pinned.values())
        for copy in copies_of(snapshot, pair, build_files(item, candidates, sources) if pinned else []):
            message = judge(copy.version, versions)
            if message is not None:
                hits.append(code_hit(rule, copy.path, copy.row, message, snapshot))
    return hits


def spot_drift(item, snapshot) -> list:
    return spot_hits(item, snapshot, drifted)


def spot_literal(item, snapshot) -> list:
    return spot_hits(item, snapshot, literal)


def duplicate_literals(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose `files` patterns name the build files.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        A finding per line of a file of the run that spells a version literal
        of a name which another build file of the snapshot spells too.
    """
    paths = build_files(item, snapshot.paths(), {})
    changed = set(item.files)
    return [
        code_hit(item.binding.rule, path, row, f"{name} {version}", snapshot)
        for (name, version), places in sorted(literal_places(snapshot, paths).items())
        if len(places) > 1
        for path, rows in sorted(places.items())
        if path in changed
        for row in sorted(set(rows))
    ]


BUILTINS = {
    **PIN_BUILTINS,
    "spot-drift": spot_drift,
    "spot-literal": spot_literal,
    "duplicate-literal": duplicate_literals,
}
