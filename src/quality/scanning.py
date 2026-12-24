import json
from dataclasses import dataclass

import yaml

from quality import QualityError
from quality.declared import content
from quality.declared.reader import loaded
from quality.ruledata import gitignore_spec

SCANNING_FILE = ".quality/scanning.yml"
KNOWN_KEYS = ("tools", "paths", "docstring_style")
PATH_KEYS = ("exclude",)
TOOL_KEYS = ("enabled", "reason")


@dataclass(frozen=True)
class Tool:
    """
    Args:
        enabled: False switches the tool off for the repository, True opts
            into one that is optional by default.
        reason: Why, as the repository states it.
    """

    enabled: bool
    reason: str


@dataclass(frozen=True)
class Scanning:
    """
    Args:
        tools: Tool name to its Tool entry.
        exclude: Gitignore patterns of paths no tool scans.
        docstring_style: Name of the docstring style the repository
            declares, or None.
    """

    tools: dict
    exclude: tuple
    docstring_style: str | None

    def tool(self, name: str) -> Tool | None:
        return self.tools.get(name)

    def disabled(self, name: str) -> str | None:
        """
        Args:
            name: A tool or bot name.

        Returns:
            The reason when the repository switches that tool off, else None.
        """
        entry = self.tools.get(name)
        return entry.reason if entry is not None and not entry.enabled else None

    def excludes(self, path: str) -> bool:
        return bool(self.exclude) and gitignore_spec(list(self.exclude)).match_file(path)


EMPTY = Scanning({}, (), None)


def parse(data: bytes | None) -> Scanning:
    """
    Args:
        data: Content of `.quality/scanning.yml`, or None without the file.

    Returns:
        The opt-outs and opt-ins it declares; EMPTY without the file.

    Raises:
        QualityError: The file is no valid YAML, repeats a key at any
            level, sets a key outside the schema, names a tool by anything
            but a text, or an entry lacks `enabled` or a non-empty `reason`;
            or see reader.read().
    """
    if data is None:
        return EMPTY
    try:
        document = loaded(data, SCANNING_FILE, repeats=False)
    except yaml.YAMLError:
        message = f"{SCANNING_FILE} is not valid YAML"
        raise QualityError(message) from None
    if document is None:
        return EMPTY
    mapping = checked_mapping(document, SCANNING_FILE, KNOWN_KEYS)
    tools = checked_mapping(mapping.get("tools"), f"{SCANNING_FILE} tools", None)
    paths = checked_mapping(mapping.get("paths"), f"{SCANNING_FILE} paths", PATH_KEYS)
    exclude = paths.get("exclude")
    if exclude is None:
        exclude = []
    if not isinstance(exclude, list) or not all(isinstance(item, str) and item for item in exclude):
        raise QualityError(f"{SCANNING_FILE} paths.exclude must be a list of path patterns")
    return Scanning(
        {tool_name(name): tool_entry(name, entry) for name, entry in tools.items()},
        tuple(exclude),
        style_name(mapping.get("docstring_style")),
    )


def style_name(value) -> str | None:
    """
    Args:
        value: The loaded `docstring_style`, or None when the file sets none.

    Returns:
        The trimmed style name, or None.

    Raises:
        QualityError: The value is no non-empty string.
    """
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise QualityError(f"{SCANNING_FILE} docstring_style must be a non-empty style name")
    return value.strip()


def checked_mapping(value, where: str, keys: tuple | None) -> dict:
    """
    Args:
        value: A loaded YAML value, or None for an absent section.
        where: The section, for the error.
        keys: The keys it may set, or None for any.

    Returns:
        The mapping; empty for None.

    Raises:
        QualityError: The value is no mapping or sets another key.
    """
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise QualityError(f"{where} must be a mapping")
    unknown = sorted(str(key) for key in value if keys is not None and key not in keys)
    if unknown:
        raise QualityError(f"{where} sets unknown key {unknown[0]!r}")
    return value


def tool_name(name) -> str:
    if not isinstance(name, str):
        raise QualityError(f"{SCANNING_FILE} tools: the name {json.dumps(name, default=str)} is no text; put it in quotes")
    return name


def tool_entry(name: str, entry) -> Tool:
    where = f"{SCANNING_FILE} tools.{name}"
    checked = checked_mapping(entry, where, TOOL_KEYS)
    if not isinstance(checked.get("enabled"), bool):
        raise QualityError(f"{where} is missing key 'enabled' (true or false)")
    reason = checked.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise QualityError(f"{where} is missing key 'reason'; every entry states why")
    return Tool(checked["enabled"], reason.strip())


def from_snapshot(snapshot, head_side: bool) -> Scanning:
    """
    Args:
        snapshot: Snapshot of one side.
        head_side: True for the checked side, whose malformed file stops the
            check; a base side's malformed file reads as EMPTY, so a change
            can repair it.

    Returns:
        The file's Scanning, EMPTY without it.

    Raises:
        QualityError: On the head side, the file is a link, over the size
            limit or malformed.
    """
    try:
        return parse(content(snapshot, SCANNING_FILE))
    except QualityError:
        if head_side:
            raise
        return EMPTY
