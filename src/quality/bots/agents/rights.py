import json
import re
from dataclasses import dataclass
from pathlib import Path

from quality.ruledata import BOTS_FILE, read_yaml, require

SETTINGS = ".claude/settings.json"
PUSH_RULES, CLOUD_RIGHTS = "push_rules", "cloud_rights"
PERMISSIONS = "permissions"
STOPPING = ("deny", "ask")
SANDBOX, ON, ALONE = "sandbox", "enabled", "autoAllowBashIfSandboxed"
SHELL = "Bash"
CONNECTOR = "mcp__"
ENTRY = re.compile(r"([^()]+)(?:\((.*)\))?", re.DOTALL)
ANY, OLD_TAIL, TAIL = "*", ":*", " *"
NAME_IT = f"name each under `{PERMISSIONS}.{STOPPING[0]}` or `{STOPPING[1]}`"
NARROW_IT = f"narrow the entry of `{PERMISSIONS}.{STOPPING[0]}` or `{STOPPING[1]}` that matches"


def push_rules(rules_dir: Path) -> list:
    """
    Args:
        rules_dir: Directory holding rules/bots.yml.

    Returns:
        Each `right` an agent never has, with the `calls` that would use it: a
        command or the name of a tool of a connector.
    """
    return require(read_yaml(rules_dir / BOTS_FILE), PUSH_RULES, BOTS_FILE)


def cloud_rights(rules_dir: Path) -> list:
    """
    Args:
        rules_dir: As for push_rules().

    Returns:
        Each `right` an agent needs where nobody answers a question, with the
        `calls` that use it.
    """
    return require(read_yaml(rules_dir / BOTS_FILE), CLOUD_RIGHTS, BOTS_FILE)


@dataclass(frozen=True)
class Stops:
    """
    Args:
        deny: The entries that refuse a call.
        ask: Those that ask a person first.
        boxed: True when a sandbox may take the place of an entry in `ask`
            for every command, so that such a command runs unasked.
    """

    deny: list
    ask: list
    boxed: bool

    def stop(self, call: str) -> bool:
        """
        Args:
            call: As push_rules() names it.

        Returns:
            Whether one of them surely keeps an agent from it alone.
        """
        waived = self.boxed and not call.startswith(CONNECTOR)
        return any(stops(entry, call) for entry in self.deny) or any(stops(entry, call) for entry in self.ask if not (waived and stops(entry, "")))


def stops_of(data: bytes) -> Stops | None:
    """
    Args:
        data: Content of a settings file of Claude Code.

    Returns:
        What stops a call, None for a file nobody can read. An entry that is
        no text stops nothing.
    """
    try:
        settings = json.loads(data, parse_constant=refused)
    except (ValueError, RecursionError):
        return None
    rights = held_by(settings, PERMISSIONS)
    lists = [None] if rights is None else [rights[name] if name in rights else [] for name in STOPPING]
    if not all(isinstance(entries, list) for entries in lists):
        return None
    deny, ask = ([entry for entry in entries if isinstance(entry, str)] for entries in lists)
    return Stops(deny, ask, unasked(held_by(settings, SANDBOX)))


def refused(word: str) -> None:
    """
    Args:
        word: `NaN` or an infinity, which is no JSON.

    Raises:
        ValueError: Always.
    """
    raise ValueError(word)


def held_by(settings, key: str) -> dict | None:
    """
    Returns:
        The mapping under a key of the settings, None without one.
    """
    found = settings[key] if isinstance(settings, dict) and key in settings else None
    return found if isinstance(found, dict) else None


def unasked(sandbox: dict | None) -> bool:
    """
    Returns:
        Whether a sandbox is on that lets commands run without a question,
        which it does unless it says otherwise.
    """
    return sandbox is not None and ON in sandbox and sandbox[ON] is True and not (ALONE in sandbox and sandbox[ALONE] is False)


def fits(pattern: str, text: str) -> bool:
    """
    Args:
        pattern: Text in which each `*` stands for any text.
        text: What it is compared with.

    Returns:
        Whether it matches all of the text.
    """
    first, *others = pattern.split(ANY)
    if not others:
        return pattern == text
    *middle, last = others
    inside = text[len(first) : len(text) - len(last)]
    return len(text) >= len(first) + len(last) and text.startswith(first) and text.endswith(last) and in_turn(middle, inside)


def in_turn(pieces: list, text: str) -> bool:
    """
    Returns:
        Whether the text holds the pieces one behind the other.
    """
    place = 0
    for piece in pieces:
        found = text.find(piece, place)
        if found < 0:
            return False
        place = found + len(piece)
    return True


def stops(entry: str, call: str) -> bool:
    """
    Args:
        entry: An entry of a settings file, `Tool` or `Tool(what)`.
        call: As push_rules() names it.

    Returns:
        Whether Claude Code applies the entry to the call, as its
        documentation describes it: a `:*` at the end means a blank and any
        text, and where that is the only `*` the command alone matches too.
    """
    found = ENTRY.fullmatch(entry)
    if found is None:
        return False
    tool, what = found.groups()
    if what is not None:
        return tool == SHELL and runs(what, call)
    if not call.startswith(CONNECTOR):
        return fits(tool, SHELL)
    return fits(tool, call) or (tool.startswith(CONNECTOR) and call.startswith(f"{tool}__"))


def runs(what: str, call: str) -> bool:
    """
    Args:
        what: What an entry says about commands.
        call: As in stops().

    Returns:
        Whether it matches the call, which is no tool of a connector.
    """
    pattern = what.removesuffix(OLD_TAIL) + TAIL if what.endswith(OLD_TAIL) else what
    alone = pattern.count(ANY) == 1 and pattern == call + TAIL
    return not call.startswith(CONNECTOR) and (alone or fits(pattern, call))


def open_rights(files, read, rules: list) -> list:
    """
    Args:
        files: Tracked paths of a side.
        read: Function from such a path to its content.
        rules: The push_rules().

    Returns:
        (path, reason, right) per right the settings of the side let an
        agent use without a question. Without the file, or with one nobody
        can read, that is each of them, in one entry without a right.
    """
    if SETTINGS not in files:
        return [(SETTINGS, f"is missing, so nothing stops {rules[0]['right']}; {NAME_IT}", "")]
    found = stops_of(read(SETTINGS))
    if found is None:
        return [(SETTINGS, f"holds no `{PERMISSIONS}` that can be read, so nothing stops {rules[0]['right']}; {NAME_IT}", "")]
    passing = [(rule["right"], [call for call in rule["calls"] if not found.stop(call)]) for rule in rules]
    return [(SETTINGS, f"lets {right} pass: {listed(calls)}; {NAME_IT}", right) for right, calls in passing if calls]


def stopped_rights(files, read, rules: list) -> list:
    """
    Args:
        files: As for open_rights().
        read: As for open_rights().
        rules: The cloud_rights().

    Returns:
        (path, reason, right) per right the settings of the side keep from an
        agent nobody answers. A file that stops nothing keeps none from it.
    """
    found = stops_of(read(SETTINGS)) if SETTINGS in files else None
    if found is None:
        return []
    kept = [(rule["right"], [call for call in rule["calls"] if found.stop(call)]) for rule in rules]
    return [(SETTINGS, f"stops {right}, where nobody in the cloud answers: {listed(calls)}; {NARROW_IT}", right) for right, calls in kept if calls]


def listed(calls: list) -> str:
    return ", ".join(f"`{call}`" for call in calls)
