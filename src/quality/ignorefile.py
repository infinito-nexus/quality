import itertools
import posixpath
import re
from dataclasses import dataclass

import yaml

from quality import QualityError
from quality.declared.reader import loaded, read
from quality.linearglob import glob_spec
from quality.repo import IGNORE_FILE, NOCHECK_FILE
from quality.ruledata import RuleData
from quality.suppress import nocheck_names, rule_matches

PLANNED = "planned"
ALLOWED_KEYS = {"rule", "paths", "reason", PLANNED}
GLOB_CHARACTERS = re.compile(r"[*?\[\\]")
FOLDER_DIRECTIVE = re.compile(r"#\s*nocheck:\s*(?P<rule>[A-Za-z0-9_.\-]+)(?:\s+--\s+(?P<reason>\S.*))?")


@dataclass(frozen=True)
class FolderSpec:
    prefix: str

    def match_file(self, path: str) -> bool:
        return path.startswith(self.prefix)


@dataclass(frozen=True, eq=False)
class IgnoreEntry:
    rule: str
    paths: tuple
    reason: str
    spec: object
    source: str
    planned: bool

    def covers(self, rule_id: str, path: str) -> bool:
        if not rule_matches(rule_id, self.rule):
            return False
        return self.spec is None or self.spec.match_file(path)

    def literal_paths(self) -> set:
        return {item.removeprefix("/") for item in self.paths}

    def public(self) -> dict:
        return {"rule": self.rule, "paths": list(self.paths), "reason": self.reason}


def text_field(raw: dict, key: str, position: int) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise QualityError(f"{IGNORE_FILE}: entry {position} needs a non-empty {key}")
    return value


def path_list(raw: dict, position: int) -> tuple:
    paths = raw.get("paths")
    if paths is None:
        return ()
    if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
        raise QualityError(f"{IGNORE_FILE}: entry {position} paths must be a list of strings")
    if not paths:
        raise QualityError(f"{IGNORE_FILE}: entry {position} paths must not be empty")
    return tuple(paths)


def narrow_enough(pattern: str) -> bool:
    """
    Args:
        pattern: One gitignore pattern of a hard rule entry.

    Returns:
        True when its first segment is a literal name and it holds no `**`.
    """
    first = pattern.removeprefix("/").split("/", 1)[0]
    if "**" in pattern or pattern.startswith("!") or first in ("", ".", ".."):
        return False
    return GLOB_CHARACTERS.search(first) is None


def check_hard(rule: str, paths: tuple, position: int, data: RuleData) -> None:
    if not any(member.hard for member in data.members(rule)):
        return
    if not paths:
        raise QualityError(f"{IGNORE_FILE}: entry {position} names a hard rule and needs paths")
    for pattern in paths:
        if not narrow_enough(pattern):
            raise QualityError(
                f"{IGNORE_FILE}: entry {position} names a hard rule and rejects {pattern!r}: "
                "its first segment must be a literal name, and ** is not allowed"
            )


def literal_file(pattern: str) -> bool:
    return bool(pattern) and not pattern.startswith("!") and not pattern.endswith("/") and GLOB_CHARACTERS.search(pattern) is None


def planned_in(raw: dict, paths: tuple, position: int, data: RuleData) -> bool:
    """
    Args:
        raw: One entry of the file.
        paths: Its paths.
        position: Its place in the file.
        data: Rule data naming the rules whose entries the base side holds.

    Returns:
        Whether it stands there before its files do.

    Raises:
        QualityError: It says so without need or without naming the files.
    """
    if PLANNED not in raw:
        return False
    if raw[PLANNED] is not True:
        raise QualityError(f"{IGNORE_FILE}: entry {position} {PLANNED} must be true or absent")
    if not any(member.waived_from_base() for member in data.members(raw["rule"])):
        raise QualityError(f"{IGNORE_FILE}: entry {position} is {PLANNED}, but the change that adds the file can bring the entry for its rule")
    if not paths or not all(map(literal_file, paths)):
        raise QualityError(f"{IGNORE_FILE}: entry {position} is {PLANNED} and needs a list of literal file paths")
    return True


def check_literal(rule: str, paths: tuple, position: int, data: RuleData) -> None:
    if not any(member.id == rule and member.file_gap() for member in data.rules):
        return
    for pattern in paths or ("",):  # nocheck: clean.default-value -- an entry without paths is rejected like an empty path
        if not literal_file(pattern):
            raise QualityError(
                f"{IGNORE_FILE}: entry {position} names {rule}, which only a list of literal file paths waives, "
                f"and rejects {pattern!r}"
            )


def parse_entry(raw: object, position: int, data: RuleData) -> IgnoreEntry:
    if not isinstance(raw, dict):
        raise QualityError(f"{IGNORE_FILE}: entry {position} must be a mapping")
    unknown = sorted(str(key) for key in raw if key not in ALLOWED_KEYS)
    if unknown:
        raise QualityError(f"{IGNORE_FILE}: entry {position} has unknown keys {unknown}")
    rule = text_field(raw, "rule", position)
    paths = path_list(raw, position)
    reason = text_field(raw, "reason", position)
    check_hard(rule, paths, position, data)
    check_literal(rule, paths, position, data)
    return IgnoreEntry(rule, paths, reason, glob_spec(list(paths)) if paths else None, IGNORE_FILE, planned_in(raw, paths, position, data))


def parse(content: bytes | None, data: RuleData) -> list:
    """
    Args:
        content: File content, or None when the file is absent.
        data: Rule data deciding which rules are hard.

    Returns:
        The entries in file order.

    Raises:
        QualityError: The file breaks the schema. The message never quotes
            the file.
    """
    if content is None:
        return []
    try:
        document = loaded(content, IGNORE_FILE, repeats=True)
    except yaml.YAMLError:
        raise QualityError(f"{IGNORE_FILE}: not valid YAML") from None
    if document is None:
        return []
    if not isinstance(document, list):
        raise QualityError(f"{IGNORE_FILE}: top level must be a list of entries")
    refuse_oversize(document, data)
    return [parse_entry(raw, index, data) for index, raw in enumerate(document, start=1)]


def refuse_oversize(document: list, data: RuleData) -> None:
    """
    Args:
        document: The entries of the file as loaded.
        data: Rule data holding the limits `waiver_entries_max` and
            `waiver_globs_max`.

    Raises:
        QualityError: The file holds more entries, or its entries more paths
            in total, than the limits allow.
    """
    most = data.limit("waiver_entries_max")
    if len(document) > most:
        raise QualityError(f"{IGNORE_FILE}: {len(document)} entries exceed the limit of {most}")
    globs = sum(len(raw["paths"]) for raw in document if isinstance(raw, dict) and isinstance(raw.get("paths"), list))
    most = data.limit("waiver_globs_max")
    if globs > most:
        raise QualityError(f"{IGNORE_FILE}: {globs} paths exceed the limit of {most}")


def folder_entries(files: dict, data: RuleData) -> list:
    """
    Args:
        files: Folder, "" for the root, to the content of its `.nocheck` file.
        data: Rule data naming the catalogue rules and groups.

    Returns:
        One entry per `# nocheck: <rule> -- <reason>` line naming a catalogue
        rule or group, waiving its soft members in that folder and every
        folder below. Lines naming anything else belong to the project's own
        lints and are skipped.

    Raises:
        QualityError: A line naming a catalogue rule has no reason, or names
            only hard or changed_only rules, which only .qualityignore.yml
            waives.
    """
    entries = []
    for folder, content in sorted(files.items()):
        source = posixpath.join(folder, NOCHECK_FILE)
        for number, match in folder_lines(content):
            if data.members(match["rule"]):
                entries.append(folder_entry(match["rule"], match["reason"], f"{source}:{number}", folder, data))
    return entries


def folder_lines(content: bytes) -> list:
    """
    Args:
        content: Content of a `.nocheck` file.

    Returns:
        (line number, match) per `# nocheck: <name>` line, any name.
    """
    lines = enumerate(content.decode("utf-8", "replace").splitlines(), start=1)
    return [(number, match) for number, line in lines if (match := FOLDER_DIRECTIVE.fullmatch(line.strip())) is not None]


def entry_lines(content: bytes) -> list:
    """
    Args:
        content: Content of a `.qualityignore.yml` file.

    Returns:
        (name, line number) per entry whose `rule` is a scalar, merge keys
        resolved and the last `rule` winning as in parse(), at the line of
        that value; none for content that parse() refuses to read.
    """
    rules = [rule_node(item) for item in merged_entries(content)]
    return [(node.value, node.start_mark.line + 1) for node in rules if isinstance(node, yaml.ScalarNode)]


def merged_entries(content: bytes) -> list:
    """
    Args:
        content: Content of a `.qualityignore.yml` file.

    Returns:
        Each mapping entry of the top-level sequence, merge keys resolved;
        none for content that parse() refuses to read.
    """
    try:
        return read(content, IGNORE_FILE, True, flat_mappings)
    except (yaml.YAMLError, QualityError):
        return []


def flat_mappings(loader, root) -> list:
    items = [item for item in root.value if isinstance(item, yaml.MappingNode)] if isinstance(root, yaml.SequenceNode) else []
    for item in items:
        loader.flatten_mapping(item)
    return items


def rule_node(item: yaml.MappingNode) -> yaml.Node | None:
    values = [value for key, value in item.value if isinstance(key, yaml.ScalarNode) and key.value == "rule"]
    return values[-1] if values else None


def folder_entry(rule: str, reason: str | None, where: str, folder: str, data: RuleData) -> IgnoreEntry:
    if reason is None:
        raise QualityError(f"{where}: nocheck: {rule} needs a reason after --")
    if all(member.waived_from_base() for member in data.members(rule)):
        raise QualityError(f"{where}: {rule} names a hard or changed_only rule, which only {IGNORE_FILE} waives")
    if not folder:
        return IgnoreEntry(rule, (), reason, None, where, False)
    return IgnoreEntry(rule, (f"/{folder}/",), reason, FolderSpec(f"{folder}/"), where, False)


def split_ignored(hits: list, soft_entries: list, hard_entries: list) -> tuple:
    """
    Args:
        hits: Findings on the head side.
        soft_entries: Entries consulted for the other rules.
        hard_entries: Entries consulted for hard and changed_only rules,
            which `--base` reads from the base side.

    Returns:
        The remaining findings and the entries that applied.
    """
    soft, hard = Waivers(soft_entries), Waivers(hard_entries)
    kept = []
    applied = {}
    decided = {}
    for hit in hits:
        key = (hit.rule.id, hit.path)
        if key not in decided:
            decided[key] = (hard if hit.rule.waived_from_base() else soft).waiving(hit)
        entry = decided[key]
        if entry is None:
            kept.append(hit)
        else:
            applied[entry] = None
    return kept, list(applied)


class Waivers:
    """
    Args:
        entries: Entries in the order they are consulted, looked up by the
            rule they name and by their folder or literal path, so an entry
            costs only the findings it can waive.
    """

    def __init__(self, entries: list):
        self.entries = entries
        self.folders = {}
        self.literals = {}
        self.globs = {}
        for position, entry in enumerate(entries):
            for path in entry.literal_paths():
                self.literals.setdefault((entry.rule, path), position)
            if entry.spec is None or isinstance(entry.spec, FolderSpec):
                self.folders.setdefault((entry.rule, "" if entry.spec is None else entry.spec.prefix), position)
            else:
                self.globs.setdefault(entry.rule, []).append(position)

    def waiving(self, hit) -> IgnoreEntry | None:
        """
        Args:
            hit: A finding.

        Returns:
            The first entry that waives it, or None.
        """
        if hit.rule.unwaivable:
            return None
        names = nocheck_names([hit.rule.id])
        if hit.rule.file_gap():
            places = [self.literals[name, hit.path] for name in names if (name, hit.path) in self.literals]
        else:
            places = self.covering(names, hit)
        return self.entries[min(places)] if places else None

    def covering(self, names: list, hit) -> list:
        """
        Args:
            names: The names an entry may waive the finding's rule by.
            hit: A finding.

        Returns:
            Positions of entries that cover its path, the first one among
            them. A folder's own file covers a measure of the folder, and no
            other finding on it.
        """
        own = hit.path if hit.rule.metric is None else f"{hit.path}/"
        folders = ["", *(own[: cut.end()] for cut in re.finditer("/", own))]
        found = [self.folders[name, folder] for name in names for folder in folders if (name, folder) in self.folders]
        for name in names:
            waiving = (place for place in self.globs.get(name, []) if self.entries[place].covers(hit.rule.id, hit.path))
            found += itertools.islice(waiving, 1)
        return found


def arrived(entry: IgnoreEntry, paths: frozenset, data: RuleData) -> str | None:
    """
    Args:
        entry: An entry with a list of literal file paths.
        paths: Every file of the checked side.
        data: Rule data naming the rules it stands for.

    Returns:
        The first of the files it waives, None while there is none. A rule
        that takes literal file paths only goes by the path itself, each
        other one by the pattern the path makes.
    """
    kinds = {member.file_gap() for member in data.members(entry.rule)}
    named = entry.literal_paths() & paths if True in kinds else set()
    return min({*named, *(filter(entry.spec.match_file, paths) if False in kinds else ())}, default=None)


def planned_notes(entries: list, paths: frozenset, data: RuleData) -> list:
    """
    Args:
        entries: The checked side's `.qualityignore.yml` entries.
        paths: Every file of that side.
        data: Rule data naming the catalogue rules and groups.

    Returns:
        One note per entry that waits for its files.

    Raises:
        QualityError: Such an entry waives a file that is there.
    """
    planned = [entry for entry in entries if entry.planned]
    said = [
        f"{entry.source} entry is {PLANNED}, but it waives {path!r}, which is there, so remove {PLANNED} or name another file from the root, "
        f"with a / in front: {describe(entry)}"
        for entry in planned
        if (path := arrived(entry, paths, data)) is not None
    ]
    if said:
        raise QualityError("; ".join(said))
    return [f"{PLANNED} {entry.source} entry, its file is not there yet: {describe(entry)}" for entry in planned]


def refuse_stale(entries: list) -> None:
    stale = [entry for entry in entries if not entry.planned]
    if stale:
        raise QualityError("; ".join(f"stale {entry.source} entry: {describe(entry)}" for entry in stale))


def stale_names(entries: list, hits: list, checked: set, rule_ids: set) -> list:
    """
    Args:
        entries: Head side entries.
        hits: Findings before any entry applied.
        checked: Files this run checked.
        rule_ids: File-level changed_only rules of the running tiers.

    Returns:
        The entries naming one of those rules and a checked file that rule
        did not flag.
    """
    flagged = {(hit.rule.id, hit.path) for hit in hits}
    return [
        entry
        for entry in entries
        if entry.rule in rule_ids
        and any(path in checked and (entry.rule, path) not in flagged for path in entry.literal_paths())
    ]


def audit_lines(old: list, new: list) -> list:
    """
    Args:
        old: Entries on the base side.
        new: Entries on the head side.

    Returns:
        One audit line per added, removed or changed entry.
    """
    before = {(entry.rule, entry.paths): entry for entry in old}
    after = {(entry.rule, entry.paths): entry for entry in new}
    lines = []
    for key in sorted(before.keys() - after.keys()):
        lines.append(f"audit: {IGNORE_FILE} removed {describe(before[key])}")
    for key in sorted(after.keys() - before.keys()):
        lines.append(f"audit: {IGNORE_FILE} added {describe(after[key])}")
    for key in sorted(before.keys() & after.keys()):
        if describe(before[key]) != describe(after[key]):
            lines.append(f"audit: {IGNORE_FILE} changed {describe(after[key])}")
    return lines


def describe(entry: IgnoreEntry) -> str:
    state = f" {PLANNED}=true" if entry.planned else ""
    return f"rule={entry.rule} paths={list(entry.paths)}{state} reason={entry.reason}"
