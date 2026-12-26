from dataclasses import replace

from quality.bots.catalogue import rule_note
from quality.ruledata import RuleData
from quality.scanning import from_snapshot

TOOL_OFF = "not_covered: tool "
ONLINE = "online"


def disabled_tools(scanning, known: dict) -> dict:
    """
    Args:
        scanning: The repository's Scanning of `.quality/scanning.yml`.
        known: tools.yml, whose keys name the tools quality runs.

    Returns:
        Per tool of tools.yml the repository switches off, its reason. Other
        names, such as the bots of requirement 014, are left to their owners.
    """
    return {name: scanning.disabled(name) for name in sorted(known) if scanning.disabled(name) is not None}


def not_covered_notes(disabled: dict) -> list:
    return [f"{TOOL_OFF}{name}: {reason}" for name, reason in disabled.items()]


def tier_notes(data: RuleData, tier: str, modes: tuple) -> list:
    """
    Args:
        data: Rule data of the run.
        tier: A tier the mode of the run leaves out.
        modes: The modes that run it.

    Returns:
        One not_covered line per rule of that tier this run would hold
        otherwise, naming the modes that run it.
    """
    reason = f"runs only with {' or '.join(f'--{mode}' for mode in modes)}"
    return [rule_note(rule.id, reason) for rule in data.rules if rule.tier == tier and not rule.pending and data.runs(rule)]


def without_tools(data: RuleData, tools) -> RuleData:
    """
    Args:
        data: Rule data of the run.
        tools: Names of tools.yml the repository switched off.

    Returns:
        The rule data whose rules no longer bind those tools; runner checks
        and the bindings of every other tool stay.
    """
    rules = tuple(
        replace(rule, enforcer={kind: settings for kind, settings in rule.enforcer.items() if settings.get("tool") not in tools})
        if isinstance(rule.enforcer, dict)
        else rule
        for rule in data.rules
    )
    return replace(data, rules=rules)


def silenced(data: RuleData, tools) -> set:
    """
    Args:
        data: Rule data of the run, before any tool was switched off.
        tools: Names of tools.yml the repository switched off.

    Returns:
        The ids of the rules that lose a binding with them, since a finding
        their waiver names may be one of that tool.
    """
    return {binding.rule.id for tool, bindings in data.bindings().items() if tool in tools for binding in bindings}


def switch_off(collector, snapshot) -> dict:
    """
    Args:
        collector: The run's collector; its rule data loses the bindings of
            every tool the repository switches off.
        snapshot: The checked side, holding `.quality/scanning.yml`; its
            `unjudged` gains the rules silenced().

    Returns:
        Per tool switched off, its reason.
    """
    disabled = disabled_tools(from_snapshot(snapshot, True), collector.data.tools)
    snapshot.unjudged.update(silenced(collector.data, disabled))
    collector.data = without_tools(collector.data, disabled)
    return disabled


def checked_entries(data: RuleData, entries: list, disabled: dict, unjudged: set) -> list:
    """
    Args:
        data: Rule data of the run, before any tool was switched off.
        entries: The checked side's ignore entries.
        disabled: Tools the repository switched off, with their reasons.
        unjudged: Ids of the rules that judge nothing in this repository.

    Returns:
        The entries whose rules all ran: --rule kept them, none of them is
        unjudged or enforced by a switched-off or missing tool, so an unused
        one is stale. A group with one such member, or with an online
        rule among its members, is left out, since the finding it waives may
        be that member's. An entry naming a rule that refuses waivers is left
        out: the refused-waiver check reports it instead; a group name stays
        in.
    """
    quiet = silenced(data, disabled) | unjudged | {rule.id for rule in data.rules if rule.tier == ONLINE}
    refused = data.unwaivable_ids()
    checked = []
    for entry in entries:
        members = data.members(entry.rule)
        selected = all(map(data.runs, members))
        enforced = not any(member.id in quiet for member in members)
        if selected and enforced and entry.rule not in refused:
            checked.append(entry)
    return checked
