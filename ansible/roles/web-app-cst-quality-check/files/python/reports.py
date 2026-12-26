# nocheck: mirrored-unit-test (its tests live in this role's own repository under tests/service, which core cannot mirror); nocheck: clean.comment -- the marker before this one is core's lint directive
import json
import os
import re
from collections import Counter

JOB_FILE = re.compile(r"^[0-2]-[0-9a-f]{32}(-[0-9a-f]{32})?\.json$")
REPORT_FILE = re.compile(r"^([0-9a-f]{32})\.(json|running)$")
TIERS = ("member", "registered", "anonymous")
REPORT_SHARE = 2
REPORT_INODES = 2
TEXT, LINE, NOTHING, OPTIONAL = (str,), (int, type(None)), type(None), frozenset({"related", "ux"})
FINDING = {"rule": TEXT, "path": TEXT, "line": LINE, "summary": TEXT, "commit": (str, NOTHING), "severity": {"critical", "high", "medium", "low"}, "value": (int, float, str, NOTHING), "lens": (str, NOTHING), "related": [{"path": TEXT, "start": (int,), "end": (int,)}]}
IGNORED = {"rule": TEXT, "paths": "strings", "reason": TEXT}
NOCHECK = {"path": TEXT, "line": LINE, "rule": TEXT}
REPORT = {"findings": [FINDING], "ignored": [IGNORED], "nocheck": [NOCHECK], **dict.fromkeys(("architecture", "legal", "legal_blockers", "legal_unchecked", "ux"), (int, NOTHING))}
REPORT.update({"unchecked": "strings", "notes": "strings", "incomplete": "strings", "parse_incomplete": "strings"})
STOPPED = {"stopped": {"seconds": (int,), "open": [(dict,)]}}
OPEN_RULE, OPEN_TOOL = {"rule": TEXT, "file": (str, NOTHING)}, {"tool": TEXT, "files": LINE}
CUT_MARK = " […]"


def fits(value, kind):
    """
    Args:
        value: Parsed JSON value of the scan step.
        kind: "strings", a one-item list, a key map whose OPTIONAL keys may be missing, a set of allowed strings, or a tuple of exact types.

    Returns:
        True when value has exactly that shape; bool never counts as a number.
    """
    if kind == "strings":
        return isinstance(value, list) and all(type(item) is str for item in value)
    if isinstance(kind, list):
        return isinstance(value, list) and all(fits(item, kind[0]) for item in value)
    if isinstance(kind, dict):
        return fits_map(value, kind)
    if isinstance(kind, set):
        return isinstance(value, str) and value in kind
    return type(value) in kind


def fits_map(value, kind):
    shaped = isinstance(value, dict) and set(kind) - OPTIONAL <= set(value) <= set(kind)
    return shaped and all(fits(value[key], kind[key]) for key in value)


def stopped(output, most):
    """
    Args:
        output: What a scan step that did not finish printed.
        most: Characters the answer may have.

    Returns:
        The reason to show: what was still open when the check stopped at its own time limit, or that nothing was checked.
    """
    try:
        document = json.loads(output)
    except (ValueError, RecursionError):
        return "not checked"
    if not fits(document, STOPPED) or not all(fits(step, OPEN_RULE) or fits(step, OPEN_TOOL) for step in document["stopped"]["open"]):
        return "not checked"
    steps = document["stopped"]["open"]
    still = ", ".join(map(opened, steps)) if steps else "no rule and no tool"
    return cut(f"timeout after {document['stopped']['seconds']} seconds, still open: {still}", most)


def opened(step):
    kind, name, place = ("rule", step["rule"], step["file"]) if "rule" in step else ("tool", step["tool"], step["files"])
    if place is None:
        return f"{kind} {name}"
    return f"{kind} {name} at {place}" if kind == "rule" else f"{kind} {name} with {place} file(s)"


def entries(value):
    """
    Args:
        value: Report of the scan step, or a part of it, whose shape fits().

    Returns:
        Number of items in all its lists, those in the lists inside an item included.
    """
    if isinstance(value, dict):
        return sum(entries(item) for item in value.values())
    if isinstance(value, list):
        return len(value) + sum(entries(item) for item in value)
    return 0


def cut(value, most):
    """
    Args:
        value: Report of the scan step, or a part of it.
        most: Characters a text may have.

    Returns:
        The same value with every longer text cut to that length, CUT_MARK at its end.
    """
    if isinstance(value, dict):
        return {key: cut(item, most) for key, item in value.items()}
    if isinstance(value, list):
        return [cut(item, most) for item in value]
    if isinstance(value, str) and len(value) > most:
        return value[: most - len(CUT_MARK)] + CUT_MARK
    return value


def job_file_name(tier, job_id, principal):
    """
    Args:
        tier: Tier the job is charged to.
        job_id: Id of the job and of its report.
        principal: Hexadecimal name of the visitor or account whose share the report takes; the job id when nobody is known.
    """
    return f"{TIERS.index(tier)}-{job_id}-{principal}.json"


def job_id_of(name):
    return name[2:34]


def charged_to(name):
    """
    Args:
        name: Job file name; a web app from before the share per principal leaves the principal out.

    Returns:
        (tier, principal) whose share the job's report takes; a job without a principal is one of its own.
    """
    return TIERS[int(name[0])], name.removesuffix(".json").rsplit("-", 1)[1]


def charge(limits, size):
    """
    Args:
        limits: The launcher's limits.
        size: Bytes of the report, 0 while its job runs or when it is empty.

    Returns:
        Bytes the report takes of the share: its size, or the bytes that belong to its REPORT_INODES of state_inodes when it is smaller, so that one sum bounds both bytes and inodes.
    """
    return max(size, limits["state_bytes"] * REPORT_INODES // limits["state_inodes"])


def stored_sizes(state):
    """
    Args:
        state: The launcher's state directory.

    Returns:
        Counter of the bytes of every stored report by its id.
    """
    found = [(REPORT_FILE.match(entry.name), entry) for entry in os.scandir(os.path.join(state, "reports"))]
    return Counter({match.group(1): entry.stat(follow_symlinks=False).st_size for match, entry in found if match and match.group(2) == "json"})


def held(state, limits):
    """
    Args:
        state: The launcher's state directory.
        limits: The launcher's limits.

    Returns:
        Counter of the charge per (tier, principal): of every job file in claimed/, which is a running job or the ledger entry of a report, and of every report without one, which counts as an anonymous visitor of its own.
    """
    sizes = stored_sizes(state)
    jobs = [name for name in os.listdir(os.path.join(state, "claimed")) if JOB_FILE.match(name)]
    jobs += [job_file_name("anonymous", report_id, report_id) for report_id in sizes.keys() - {job_id_of(name) for name in jobs}]
    charges = Counter()
    for name in jobs:
        charges[charged_to(name)] += charge(limits, sizes[job_id_of(name)])
    return charges


def allowance(limits, tier, others):
    """
    Args:
        limits: The launcher's limits.
        tier: Tier of the job.
        others: Charge of the tier's other principals.

    Returns:
        Bytes one principal may hold: principal_percent of what the others leave free of the tier's report_percent of the store's share.
    """
    share = limits["state_bytes"] // REPORT_SHARE * limits["report_percent"][tier] // 100
    return (share - others) * limits["principal_percent"][tier] // 100


def has_room(state, limits, name, more):
    """
    Args:
        state: The launcher's state directory.
        limits: The launcher's limits.
        name: Job file name.
        more: Bytes the job adds to the charge of its principal.

    Returns:
        True when the principal's charge stays within its allowance.
    """
    tier, principal = charged_to(name)
    charges = held(state, limits)
    mine = charges[tier, principal]
    others = sum(cost for (owner, _principal), cost in charges.items() if owner == tier) - mine
    return mine + more <= allowance(limits, tier, others)


def refusal(state, limits, name, size):
    """
    Args:
        state: The launcher's state directory.
        limits: The launcher's limits.
        name: Claimed job file name, which already counts the least charge.
        size: Bytes of the job's report.

    Returns:
        Reason not to store the report, or None.
    """
    more = charge(limits, size) - charge(limits, 0)
    if more == 0:
        return None
    if size > allowance(limits, charged_to(name)[0], 0):
        return "too large"
    return None if has_room(state, limits, name, more) else "report storage full"
