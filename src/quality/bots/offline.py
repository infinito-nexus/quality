from dataclasses import dataclass, replace
from pathlib import Path

from quality.bots.agents.guide import common_part, faults
from quality.bots.agents.rights import cloud_rights, open_rights, push_rules, stopped_rights
from quality.bots.agents.skills import form_faults, place_faults, skill_limits
from quality.bots.agents.switch import PATH, switch_of
from quality.bots.automerge.offline import (
    OFFLINE_CHECKS,
    automerge_hits,
    file_hit,
    line_hit,
    offline_rules,
    workflows_of,
)
from quality.bots.catalogue import (
    AGENT_GUIDE,
    AGENT_RIGHTS,
    CONFIG_DRIFT,
    MISSING_CONFIG,
    NOT_ON_GITHUB,
    ON,
    SKILL_FORM,
    SKILL_PLACE,
    UNCOVERED,
    UNKNOWN_VISIBILITY,
    load_catalogue,
    not_covered,
    rule_note,
    rule_of,
    verdict,
)
from quality.bots.export import drifted, render
from quality.bots.github import hosted
from quality.gate import Hit
from quality.limit.board import BOARD
from quality.scanning import from_snapshot

DEFAULT_OWNER = "*"
BOT_RULES = "repo.bots.*"
OFFLINE = (MISSING_CONFIG, CONFIG_DRIFT, *OFFLINE_CHECKS)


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


def offline_ids(data) -> list:
    rules = (rule_of(data, check) for check in OFFLINE)
    return [rule.id for rule in rules if rule is not None]


def off_github(data) -> list:
    """
    Args:
        data: The run's RuleData.

    Returns:
        One not_covered note per running offline bot rule of a repository
        without a github.com remote.
    """
    return [rule_note(name, NOT_ON_GITHUB) for name in offline_ids(data)]


def unjudged_ids(data, repo) -> set:
    """
    Args:
        data: The run's RuleData.
        repo: The checked Repo.

    Returns:
        The offline bot rules that judge nothing there: all of them without
        a github.com remote, else those --rule left out.
    """
    every = {rule.id for rule in data.rules if rule.enforcer in OFFLINE}
    return every - set(offline_ids(data)) if hosted(repo) else every


def snapshot_hits(data, rules_dir: Path, snapshot, visibility: str | None, head_side: bool) -> tuple:
    """
    Args:
        data: The run's RuleData.
        rules_dir: Directory holding rules/bots.yml.
        snapshot: Snapshot of one side; its `unjudged` grows, see
            open_notes().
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
        Hit(rules[record.check], record.path, None, record.bot, record.bot, None, record.bot, None, False, frozenset(), ())
        for record in records
        if rules[record.check] is not None
    ]
    hits += automerge_hits(merging, catalogue.auto_merge, snapshot)
    return hits, open_notes(rules, uncovered, snapshot.unjudged)


def open_notes(rules: dict, uncovered: list, unjudged: set) -> list:
    """
    Args:
        rules: MISSING_CONFIG and CONFIG_DRIFT to their rule, None for one that
            does not run.
        uncovered: As offline_results() returns it.
        unjudged: Gains each rule that left a bot out because nobody read the
            visibility.

    Returns:
        One not_covered note per entry of a running rule.
    """
    left = [(rules[check].id, bot, reason) for check, bot, reason in uncovered if rules[check] is not None]
    unjudged.update(name for name, _bot, reason in left if reason == UNKNOWN_VISIBILITY)
    return [not_covered(*entry) for entry in left]


def wrong(reason: str) -> str:
    """
    Args:
        reason: What is wrong, then what to do about it behind a `;`.
    """
    return reason.partition(";")[0]


def guide_faults(files, read, part: bytes) -> list:
    return [(path, reason, wrong(reason)) for path, reason in faults(files, read, part)]


def agent_hits(data, rules_dir: Path, snapshot, touched) -> list:
    """
    Args:
        data: The run's RuleData.
        rules_dir: Directory holding the rule data.
        snapshot: Snapshot of one side.
        touched: Paths the change names on either side, so one that
            deletes .quality/agents.yml is still judged.

    Returns:
        The findings of the repo.agents rules that ask nobody.
    """
    if PATH not in snapshot.files and PATH not in touched:
        return []
    hits = []
    for check, faults_of, source in ((AGENT_GUIDE, guide_faults, common_part), (AGENT_RIGHTS, open_rights, push_rules), (AGENT_RIGHTS, stopped_rights, cloud_rights)):
        rule = rule_of(data, check)
        if rule is not None:
            with BOARD.rule(rule.id):
                hits += [file_hit(rule, *fault) for fault in faults_of(snapshot.files, snapshot.data, source(rules_dir))]
    return hits


def skill_hits(data, rules_dir: Path, snapshot, head_side: bool) -> list:
    """
    Args:
        data: The run's RuleData.
        rules_dir: Directory holding the rule data.
        snapshot: Snapshot of one side.
        head_side: As for place_faults().

    Returns:
        The repo.skills findings of the side.

    Raises:
        QualityError: See place_faults().
    """
    hits = []
    for check, faults_of in ((SKILL_FORM, lambda side: form_faults(side, skill_limits(rules_dir))), (SKILL_PLACE, lambda side: place_faults(side, head_side))):
        rule = rule_of(data, check)
        if rule is not None:
            with BOARD.rule(rule.id):
                hits += [fault_hit(rule, snapshot, *fault) for fault in faults_of(snapshot)]
    return hits


def fault_hit(rule, snapshot, path: str, line: int | None, reason: str) -> Hit:
    """
    Args:
        rule: Catalogue rule.
        snapshot: Snapshot holding the line.
        path: The file or folder with the fault.
        line: Its line, None for a fault of the whole file or folder. The
            gate then tells it from others by the path and by what is wrong,
            the part of the reason before the advice.
        reason: What is wrong, then what to do about it.
    """
    if line is None:
        return file_hit(rule, path, reason, f"{path}: {wrong(reason)}")
    return line_hit(rule, path, line, reason, snapshot)


@BOARD.rule(BOT_RULES)
def bot_hits(session, snapshot, head_side: bool, touched) -> list:
    """
    Args:
        session: The running check, with its rule data, repository,
            rules_dir resource, visibility and notes.
        snapshot: Snapshot of a whole tree or index; its `unjudged` gains
            the unjudged_ids().
        head_side: True for the checked side, whose not_covered notes the
            report carries and whose workflows and .quality/agents.yml the
            online rules judge.
        touched: As for agent_hits().

    Returns:
        The findings of the offline repo.bots, repo.agents and repo.skills
        rules on the side.

    Raises:
        QualityError: The checked side's .quality/agents.yml or
            .quality/skills.yml is malformed.
    """
    rules_dir = session.collector.runtime.resources["rules_dir"]
    snapshot.unjudged.update(unjudged_ids(session.data, session.repo))
    if hosted(session.repo):
        hits, notes = snapshot_hits(session.data, rules_dir, snapshot, session.visibility, head_side)
    else:
        hits, notes = [], off_github(session.data)
    agents = switch_of(snapshot) if head_side else None
    if head_side:
        session.notes.extend(note for note in notes if note not in session.notes)
    if head_side and session.visibility is not None:
        workflows = workflows_of(load_catalogue(rules_dir).auto_merge, snapshot, False)
        session.workflows.append(replace(workflows, agents=agents))
    return hits + agent_hits(session.data, rules_dir, snapshot, touched) + skill_hits(session.data, rules_dir, snapshot, head_side)
