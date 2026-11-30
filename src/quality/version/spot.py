import json
import re
from dataclasses import dataclass

from quality import QualityError
from quality.gate import package_name
from quality.legal.dependencies import PYPI, read_dependencies
from quality.ruledata import gitignore_spec, require
from quality.version.literal import VERSION

EXACT_VERSION = re.compile(VERSION)
PLACEHOLDER = "<version>"
NODE_MODULES = "node_modules/"
PIP_READER = "requirements"


@dataclass(frozen=True)
class Pair:
    """
    Args:
        name: Name of the pair in the catalogue.
        ecosystem: Ecosystem of the source pin, a key of READERS.
        package: Package the source pins.
        copy: Pattern of a copy, its version in the group `version`.
    """

    name: str
    ecosystem: str
    package: str
    copy: re.Pattern


@dataclass(frozen=True)
class Copy:
    """
    Args:
        path: File holding the copy.
        row: Its line.
        version: The version it spells.
    """

    path: str
    row: int
    version: str


def copy_pattern(text: str, where: str) -> re.Pattern:
    """
    Args:
        text: Copy of the catalogue, such as `image:v<version>`.
        where: The pair, for the error.

    Returns:
        A pattern matching the text literally, `<version>` as an exact
        `major.minor.patch`, with a semver prerelease such as `-beta.1`,
        that no further digit or dot extends.

    Raises:
        QualityError: The text holds `<version>` other than once.
    """
    pieces = str(text).split(PLACEHOLDER)
    if len(pieces) != 2:
        raise QualityError(f"rule data: {where} copy must hold {PLACEHOLDER} exactly once")
    head, tail = (re.escape(piece) for piece in pieces)
    return re.compile(rf"{head}(?P<version>{VERSION})(?![.\d]){tail}")


def pair_of(entry, sources: dict, where: str) -> Pair:
    """
    Args:
        entry: One pair of the catalogue.
        sources: Ecosystem to the file patterns of its source pins.
        where: The enforcer, for the error.

    Returns:
        The pair.

    Raises:
        QualityError: The entry lacks its name, source, ecosystem, package or
            copy, or names an ecosystem without a reader or source patterns.
    """
    name = require(entry, "name", f"{where} pair")
    place = f"{where} pair {name}"
    source = require(entry, "source", place)
    ecosystem = require(source, "ecosystem", place)
    if ecosystem not in READERS or ecosystem not in sources:
        raise QualityError(f"rule data: {place} names ecosystem {ecosystem!r} without a reader and source patterns")
    return Pair(name, ecosystem, require(source, "package", place), copy_pattern(require(entry, "copy", place), place))


def pairs_of(settings: dict, where: str) -> list:
    """
    Args:
        settings: Enforcer settings with the `pairs` catalogue and the
            `sources` patterns per ecosystem.
        where: The enforcer, for the error.

    Returns:
        One Pair per catalogue entry.
    """
    sources = require(settings, "sources", where)
    return [pair_of(entry, sources, where) for entry in require(settings, "pairs", where)]


def npm_versions(snapshot, path: str, package: str) -> set:
    """
    Args:
        snapshot: Snapshot holding the lockfile.
        path: An npm lockfile of version 2 or later.
        package: Package name.

    Returns:
        Every version the lockfile installs the package at, dev-only installs
        included; none when it does not parse.
    """
    key = f"{NODE_MODULES}{package}"
    try:
        packages = json.loads(snapshot.data(path))["packages"]
        return {
            str(entry["version"])
            for name, entry in packages.items()
            if (name == key or name.endswith(f"/{key}")) and isinstance(entry, dict) and "version" in entry
        }
    except (ValueError, LookupError, TypeError, AttributeError):
        return set()


def pip_versions(snapshot, path: str, package: str) -> set:
    """
    Args:
        snapshot: Snapshot holding the requirements file.
        path: A pip requirements file.
        package: Package name in any PEP 503 spelling.

    Returns:
        Every exact version an `==` pin of the package names.
    """
    wanted = package_name(PYPI, package)
    found = read_dependencies(PIP_READER, snapshot, path) or []
    return {item.version for item in found if item.name == wanted and EXACT_VERSION.fullmatch(item.version)}


def copy_versions(line: str, pair: Pair) -> list:
    """
    Args:
        line: One line of a build file.
        pair: The pair whose copy pattern is searched.

    Returns:
        The version of each copy on the line, in order.
    """
    return [found.group("version") for found in pair.copy.finditer(line)]


def source_versions(snapshot, pair: Pair, patterns: list) -> dict:
    """
    Args:
        snapshot: Snapshot of the whole tree or index.
        pair: The pair whose source is read.
        patterns: Files that may pin the source.

    Returns:
        Each such file that pins the package, to the versions it pins.
    """
    spec = gitignore_spec(patterns)
    paths = [path for path in snapshot.paths() if spec.match_file(path)]
    snapshot.export(paths)
    found = {}
    for path in paths:
        versions = READERS[pair.ecosystem](snapshot, path, pair.package)
        if versions:
            found[path] = versions
    return found


def copies_of(snapshot, pair: Pair, paths: list) -> list:
    snapshot.export(paths)
    return [
        Copy(path, row, version)
        for path in paths
        for row, line in enumerate(snapshot.lines(path), 1)
        for version in copy_versions(line, pair)
    ]


READERS = {
    "npm": npm_versions,
    "pip": pip_versions,
}
