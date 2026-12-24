import re
from dataclasses import dataclass

from quality import QualityError
from quality.declared import document, known_keys
from quality.ruledata import gitignore_spec
from quality.suppress import UNCOMPILED, reason

PATH = ".quality/pins.yml"
SOURCES = "sources"
WAIVER = "waiver"
FILES = "files"
IMAGE = "image"
VERSION = "version"
UPDATER = "updater"
DECLARED = "declared"
UPDATED = "declared-updated"
TOP_KEYS = (SOURCES, WAIVER)
SOURCE_KEYS = (FILES, IMAGE, VERSION, UPDATER)
GLOB_SHOWN = 80


@dataclass(frozen=True)
class Source:
    """
    Args:
        files: Gitignore-style spec of the files the source names.
        image: Key whose value names an image, or None.
        version: Key whose value holds the version, or None.
        updater: Keys one of which stands beside a version that an updater
            of the repository itself moves.
    """

    files: object
    image: str | None
    version: str | None
    updater: tuple

    def origin(self, values: dict) -> str:
        """
        Args:
            values: The mapping that holds a pin of the source.

        Returns:
            UPDATED where a key of `updater` stands in it, else DECLARED.
        """
        return DECLARED if values.keys().isdisjoint(self.updater) else UPDATED


@dataclass(frozen=True)
class PinFile:
    """
    Args:
        sources: The declared Source entries.
        waiver: Compiled marker that keeps a pin as it is, or None.
    """

    sources: tuple
    waiver: re.Pattern | None


def fail(where: str, problem: str) -> QualityError:
    return QualityError(f"{PATH}: {where} {problem}")


def key_name(raw: dict, key: str, where: str) -> str | None:
    value = raw.get(key)
    if value is not None and (not isinstance(value, str) or not value):
        raise fail(f"{where}.{key}", "must be a key name")
    return value


def names(value) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and item for item in value)


def source(raw, where: str) -> Source:
    """
    Args:
        raw: One entry of `sources` as read.
        where: Its place in the file, for the error.

    Returns:
        The entry.

    Raises:
        QualityError: It is no mapping, holds another key, lacks `files`,
            names neither `image` nor `version`, has an `updater` that is
            no list of key names or a glob nobody can read.
    """
    if not isinstance(raw, dict):
        raise fail(where, f"must be a mapping of {', '.join(SOURCE_KEYS)}")
    known_keys(raw, SOURCE_KEYS, f"{PATH}: {where}")
    files = raw.get(FILES)
    if not files or not names(files):
        raise fail(f"{where}.{FILES}", "must be a non-empty list of globs")
    image = key_name(raw, IMAGE, where)
    version = key_name(raw, VERSION, where)
    if image is None and version is None:
        raise fail(where, f"names neither {IMAGE} nor {VERSION}")
    updater = raw.get(UPDATER, [])
    if not names(updater):
        raise fail(f"{where}.{UPDATER}", "must be a list of key names")
    for glob in files:
        if not readable(glob):
            raise fail(f"{where}.{FILES}", f"holds the glob {glob[:GLOB_SHOWN]!r}, which quality cannot read")
    return Source(gitignore_spec(files), image, version, tuple(updater))


def readable(glob: str) -> bool:
    try:
        gitignore_spec([glob])
    except (ValueError, re.error):
        return False
    return True


def waiver(value) -> re.Pattern | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise fail(WAIVER, "must be a regex string")
    try:
        return re.compile(value)
    except UNCOMPILED as error:
        raise fail(WAIVER, f"does not compile: {reason(error)}") from None


def parse(declared: dict) -> PinFile:
    """
    Args:
        declared: Content of .quality/pins.yml.

    Returns:
        Its sources and waiver marker.

    Raises:
        QualityError: A key is missing, unknown or malformed; the error
            names it.
    """
    known_keys(declared, TOP_KEYS, PATH)
    if SOURCES not in declared:
        raise fail("top level", f"is missing key {SOURCES!r}")
    raw = declared[SOURCES]
    if not isinstance(raw, list) or not raw:
        raise fail(SOURCES, "must be a non-empty list")
    entries = tuple(source(entry, f"{SOURCES}[{index}]") for index, entry in enumerate(raw))
    return PinFile(entries, waiver(declared.get(WAIVER)))


def read(snapshot) -> PinFile | None:
    """
    Args:
        snapshot: Snapshot of one side.

    Returns:
        The parsed .quality/pins.yml, or None when the side holds none.
    """
    declared = document(snapshot, PATH)
    return None if declared is None else parse(declared)
