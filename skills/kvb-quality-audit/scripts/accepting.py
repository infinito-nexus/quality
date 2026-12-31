import unicodedata
from pathlib import Path

from rundir import SEVERITIES
from scope import UNSCANNED, Usage, shell_word

from quality import printable
from quality.agent import ledger as shared
from quality.agent.state import root as council_root

REASON_CHARS = 200
CONTROL = frozenset({"Cc", "Cf"})
LOWEST = {"info": "informational"}


def traced(item: dict, seed: dict) -> bool:
    places = [*item.get("trace", []), *item.get("evidence", [])]
    return any(place.get("file") == seed["path"] and seed["line"] in (None, place.get("line")) for place in places)


def waived(item: dict, seed: dict) -> str | None:
    """
    Args:
        item: The record of a MEDUSA seed.
        seed: The seed.

    Returns:
        Why the record asks the operator to accept the finding: the reason
        of a rejection, or that of the impact when it confirms the finding
        below the severity MEDUSA gave it; None when it does neither.
    """
    if item["verdict"] == "rejected":
        return item["reason"]
    if item["verdict"] != "confirmed":
        return None
    rated, given = item["severity"]["overall_severity"], seed["severity"]
    if given in LOWEST:
        given = LOWEST[given]
    if SEVERITIES.index(rated) <= SEVERITIES.index(given):
        return None
    return f"confirmed as {rated}, MEDUSA says {given}: {item['severity']['impact']['reason']}"


def accepted(root: Path, plan: dict, findings: list, script: Path) -> tuple[list[dict], list[str]]:
    """
    Args:
        root: The target's work tree.
        plan: The derived plan holding the MEDUSA seeds.
        findings: The validated findings.
        script: The installed security.py that records an accepted finding.

    Returns:
        The seeds a record rejects or rates below MEDUSA, as waived() tells,
        and, per seed, the `security.py accept` command that records it under this run's
        council root; nothing is recorded here. A record of a seed whose trace
        and evidence never name its path and line, or a seed whose sha1
        `security.py accept` would refuse, is refused. The seed of a file
        MEDUSA never reads names no finding to accept, so it gets no row.
    """
    by_print = {seed["fingerprint"]: seed for seed in plan["seeds"]}
    accept = ["env", f"AGENTS_COUNCIL_ROOT={council_root()}", str(script), "accept", "--repo", str(root)]
    rows, commands = [], []
    for item in findings:
        seed = by_print.get(item["fingerprint"])
        if seed is None:
            continue
        if not traced(item, seed):
            raise Usage(f"the {item['verdict']} record of {seed['fingerprint']} never names {seed['path']}:{seed['line']} in its trace or evidence")
        why = None if seed["rule"] == UNSCANNED else waived(item, seed)
        if why is None:
            continue
        problem = shared.refusal(shared.readable(root / seed["path"]), seed["path"], seed["line"], seed["sha1"])
        if problem is not None:
            raise Usage(f"security.py accept would refuse {seed['fingerprint']}: {problem}")
        reason = plain(why)[:REASON_CHARS]
        flags = ["--rule", seed["rule"], "--path", seed["path"], "--sha1", seed["sha1"], "--reason", printable(f"audit: {reason}")]
        if seed["line"] is not None:
            flags += ["--line", str(seed["line"])]
        commands.append(" ".join(map(shell_word, [*accept, *flags])))
        rows.append({key: seed[key] for key in ("rule", "path", "line", "sha1")})
    return rows, commands


def plain(text: str) -> str:
    """
    Args:
        text: An agent-written reason.

    Returns:
        text without control and format characters (Unicode categories
        CONTROL), its whitespace runs collapsed to one space, so no escape
        sequence, bell or bidirectional override reaches the operator's
        terminal through an accept command.
    """
    return " ".join("".join(char for char in text if char.isspace() or unicodedata.category(char) not in CONTROL).split())
