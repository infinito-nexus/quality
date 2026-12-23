from dataclasses import dataclass
from pathlib import Path

from quality.bots.automerge.offline import (
    OFFLINE_CHECKS,
    automerge_hits,
    offline_rules,
    workflows_of,
)
from quality.bots.catalogue import (
    CONFIG_DRIFT,
    MISSING_CONFIG,
    NOT_ON_GITHUB,
    ON,
    UNCOVERED,
    load_catalogue,
    not_covered,
    rule_note,
    rule_of,
    verdict,
)
from quality.bots.export import drifted, render
from quality.bots.github import hosted
from quality.gate import Hit
from quality.scanning import from_snapshot

DEFAULT_OWNER = "*"


@dataclass(frozen=True)
class Record:
    """
    Args:
        check: MISSING_CONFIG or CONFIG_DRIFT.
        bot: Name of the bot in rules/bots.yml.
        path: The missing file, or the file without a default owner or
            with drift.
    """

    check: str
    bot: str
    path: str


def offline_results(catalogue, read, paths: set, scanning, visibility: str | None) -> tuple:
    """
    Args:
        catalogue: The bot Catalogue.
        read: Function from a path of `paths` to its bytes.
        paths: Every tracked path of the side.
        scanning: The side's Scanning.
        visibility: The visibility the GitHub API reported, or None.

    Returns:
        (records, uncovered): one Record per missing, ownerless or drifted
        bot file of every bot the repository needs, and for every bot whose
        requirement is switched off or unknown one entry (check, bot, reason).
    """
    records = []
    uncovered = []
    for entry in catalogue.bots:
        files = entry["evidence"].get("file")
        if not files:
            continue
        state, reason = verdict(entry, visibility, scanning)
        if state == UNCOVERED:
            checks = (MISSING_CONFIG, CONFIG_DRIFT) if "export" in entry else (MISSING_CONFIG,)
            uncovered += [(check, entry["name"], reason) for check in checks]
        elif state == ON:
            records += bot_records(catalogue, entry, read, paths)
    return records, uncovered


def bot_records(catalogue, entry: dict, read, paths: set) -> list:
    files = entry["evidence"]["file"]
    found = next((path for path in files if path in paths), None)
    if found is None:
        return [Record(MISSING_CONFIG, entry["name"], files[0])]
    if entry["evidence"].get("default_owner") and not has_default_owner(read(found)):
        return [Record(MISSING_CONFIG, entry["name"], found)]
    if "export" in entry:
        path, text = render(catalogue, entry["export"], paths)
        if path in paths and drifted(text, read(path)):
            return [Record(CONFIG_DRIFT, entry["name"], path)]
    return []


def has_default_owner(data: bytes) -> bool:
    """
    Args:
        data: Content of a CODEOWNERS file.

    Returns:
        True when the last rule for `*` names at least one owner; GitHub
        applies the last matching rule, so a later bare `*` unsets the owner.
    """
    owned = False
    for line in data.decode("utf-8", "replace").splitlines():
        fields = line.split("#", 1)[0].split()
        if fields and fields[0] == DEFAULT_OWNER:
            owned = len(fields) > 1
    return owned


def off_github(data) -> list:
    """
    Args:
        data: The run's RuleData.

    Returns:
        One not_covered note per running offline bot rule of a repository
        without a github.com remote.
    """
    rules = (rule_of(data, check) for check in (MISSING_CONFIG, CONFIG_DRIFT, *OFFLINE_CHECKS))
    return [rule_note(rule.id, NOT_ON_GITHUB) for rule in rules if rule is not None]


def snapshot_hits(data, rules_dir: Path, snapshot, visibility: str | None, head_side: bool) -> tuple:
    """
    Args:
        data: The run's RuleData.
        rules_dir: Directory holding rules/bots.yml.
        snapshot: Snapshot of one side.
        visibility: The visibility the GitHub API reported, or None.
        head_side: True for the checked side, whose malformed
            .quality/scanning.yml stops the check.

    Returns:
        (hits, notes): the findings of the offline repo.bots rules on the
        side, gated like any soft finding, and one not_covered note per bot
        check the repository switched off or whose requirement depends on an
        unknown visibility.
    """
    rules = {check: rule_of(data, check) for check in (MISSING_CONFIG, CONFIG_DRIFT)}
    merging = offline_rules(data)
    if not any(rules.values()) and not merging:
        return [], []
    scanning = from_snapshot(snapshot, head_side)
    catalogue = load_catalogue(rules_dir)
    records, uncovered = offline_results(catalogue, snapshot.data, set(snapshot.files), scanning, visibility)
    hits = [
        Hit(rules[record.check], record.path, None, record.bot, "", None, record.bot, None, False, frozenset(), ())
        for record in records
        if rules[record.check] is not None
    ]
    hits += automerge_hits(merging, catalogue.auto_merge, snapshot)
    notes = [not_covered(rules[check].id, bot, reason) for check, bot, reason in uncovered if rules[check] is not None]
    return hits, notes


def bot_hits(session, snapshot, head_side: bool) -> list:
    """
    Args:
        session: The running check, with its rule data, repository,
            rules_dir resource, visibility and notes.
        snapshot: Snapshot of a whole tree or index.
        head_side: True for the checked side, whose not_covered notes the
            report carries and whose workflows the online rules judge.

    Returns:
        The findings of the offline repo.bots rules on the side.
    """
    rules_dir = session.collector.runtime.resources["rules_dir"]
    if hosted(session.repo):
        hits, notes = snapshot_hits(session.data, rules_dir, snapshot, session.visibility, head_side)
    else:
        hits, notes = [], off_github(session.data)
    if head_side:
        session.notes.extend(note for note in notes if note not in session.notes)
    if head_side and session.visibility is not None:
        session.workflows.append(workflows_of(load_catalogue(rules_dir).auto_merge, snapshot))
    return hits
