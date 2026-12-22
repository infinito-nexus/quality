import shutil

from quality.bots.catalogue import rule_note
from quality.ruledata import BUILTIN

IN_REPOSITORY = "in_repository"


def reads_repository(adapter) -> bool:
    """
    Args:
        adapter: A tool's adapter module, or None for the builtin rules.

    Returns:
        True when the tool reads the repository's work tree instead of a
        snapshot, through the adapter's `in_repository` hook.
    """
    return hasattr(adapter, IN_REPOSITORY)


def reads_worktree(rule, registry: dict) -> bool:
    """
    Args:
        rule: A catalogue rule.
        registry: Tool name to its adapter module.

    Returns:
        True when a tool of its enforcer reads the work tree, so only the
        checked side runs it.
    """
    enforcer = rule.enforcer if isinstance(rule.enforcer, dict) else {}
    return any(reads_repository(registry.get(settings.get("tool"))) for settings in enforcer.values())


def worktree_tools(bindings: dict, registry: dict) -> dict:
    """
    Args:
        bindings: Tool name to its rule bindings.
        registry: Tool name to its adapter module.

    Returns:
        Each bound tool that reads the work tree, mapped to the reason a
        side of the differential gate other than the checked one leaves it
        out, for a snapshot's `uncovered`.
    """
    return {tool: f"{tool} reads the work tree" for tool in bindings if reads_repository(registry.get(tool))}


def applies(adapter, bound: list, snapshot) -> bool:
    """
    Args:
        adapter: A tool's adapter module, or None for the builtin rules.
        bound: Its rules with their files.
        snapshot: Snapshot holding them.

    Returns:
        False only when the adapter's `applies` hook rules the run out.
    """
    return not hasattr(adapter, "applies") or adapter.applies(bound, snapshot)


def runnable(tools: list, data, runtime, snapshot) -> list:
    """
    Args:
        tools: Each tool bound for this run with its rules and their files.
        data: Rule data holding tools.yml.
        runtime: The run's Runtime, whose `path_value` is the PATH of
            quality's own environment, read only for an unbundled tool.
        snapshot: Snapshot they run on; its `uncovered` gains each tool left
            out with the reason.

    Returns:
        The tools less those tools.yml marks `unbundled` that the PATH lacks.
    """
    kept = []
    for tool, bound in tools:
        if tool != BUILTIN and data.tool(tool).get("unbundled") and shutil.which(tool, path=runtime.path_value) is None:
            snapshot.uncovered[tool] = f"{tool} not on PATH"
        else:
            kept.append((tool, bound))
    return kept


def executable(data, tool: str) -> str:
    """
    Args:
        data: Rule data holding tools.yml.
        tool: Tool name from tools.yml.

    Returns:
        The program its entry runs: the one `binary` names, such as ruff for
        a second run with other settings, else the one of its own name.
    """
    settings = data.tool(tool)
    return settings["binary"] if "binary" in settings else tool


def uncovered_ids(snapshot, bindings: dict) -> set:
    """
    Args:
        snapshot: Snapshot whose `uncovered` names the tools left out.
        bindings: Tool name to its rule bindings.

    Returns:
        The ids of the rules those tools enforce.
    """
    return {binding.rule.id for tool in snapshot.uncovered for binding in bindings[tool]}


def uncovered_notes(snapshot, bindings: dict) -> list:
    """
    Args:
        snapshot: The checked side.
        bindings: Tool name to its rule bindings.

    Returns:
        One not_covered line per rule of each tool left out, with its reason.
    """
    return [
        rule_note(rule_id, reason)
        for tool, reason in sorted(snapshot.uncovered.items())
        for rule_id in sorted({binding.rule.id for binding in bindings[tool]})
    ]
