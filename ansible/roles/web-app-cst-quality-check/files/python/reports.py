# nocheck: mirrored-unit-test (its tests live in this role's own repository under tests/service, which core cannot mirror); nocheck: clean.comment -- the marker before this one is core's lint directive
import contextlib
import os
import re

UNSTORED = "unstored"
JOB_FILE = re.compile(r"^([0-2])-([0-9a-f]{32})\.json$")
REPORT_FILE = re.compile(r"^([0-9a-f]{32})\.(json|running)$")
TIERS = ("member", "registered", "anonymous")
REPORT_SHARE = 2
REPORT_INODES = 2
TEXT, LINE, NOTHING, OPTIONAL = (str,), (int, type(None)), type(None), frozenset({"related"})
FINDING = {"rule": TEXT, "path": TEXT, "line": LINE, "summary": TEXT, "commit": (str, NOTHING), "severity": {"critical", "high", "medium", "low"}, "value": (int, float, NOTHING), "lens": (str, NOTHING), "related": [{"path": TEXT, "start": (int,), "end": (int,)}]}
IGNORED = {"rule": TEXT, "paths": "strings", "reason": TEXT}
NOCHECK = {"path": TEXT, "line": LINE, "rule": TEXT}
REPORT = {"findings": [FINDING], "ignored": [IGNORED], "nocheck": [NOCHECK], **dict.fromkeys(("architecture", "legal", "legal_blockers", "legal_unchecked"), (int, NOTHING))}
REPORT.update({"unchecked": "strings", "notes": "strings", "incomplete": "strings", "parse_incomplete": "strings"})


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


def unstored_inode(state):
    """
    Args:
        state: The launcher's state directory.

    Returns:
        Inode number of the shared empty report every "not stored" report links to, or None while it does not exist.
    """
    try:
        return os.stat(os.path.join(state, UNSTORED), follow_symlinks=False).st_ino
    except FileNotFoundError:
        return None


def link_unstored(state, final):
    """
    Args:
        state: The launcher's state directory.
        final: Path of the report that becomes a hard link to the shared empty file, whose mtime this refreshes, so every link lives until retention_hours after the newest one.
    """
    shared = os.path.join(state, UNSTORED)
    with contextlib.suppress(FileExistsError):
        with open(shared, "x", encoding="utf-8"):
            os.chmod(shared, 0o644)
    os.utime(shared)
    os.link(shared, final)


def drop_unlinked_unstored(state):
    """
    Args:
        state: The launcher's state directory, whose shared empty file goes once no report links to it.
    """
    shared = os.path.join(state, UNSTORED)
    with contextlib.suppress(FileNotFoundError):
        if os.stat(shared, follow_symlinks=False).st_nlink < 2:
            os.unlink(shared)


def held(state, tier):
    """
    Args:
        state: The launcher's state directory.
        tier: Tier whose reports are counted.

    Returns:
        Size of each stored report charged to the tier: those whose job file in claimed/, their ledger entry, names the tier and every report without an entry; links to the shared empty file are not charged.
    """
    shared, digit = unstored_inode(state), str(TIERS.index(tier))
    tiers = {name[2:34]: name[0] for name in os.listdir(os.path.join(state, "claimed")) if JOB_FILE.match(name)}
    sizes = []
    for entry in os.scandir(os.path.join(state, "reports")):
        match = REPORT_FILE.match(entry.name)
        if match and match.group(2) == "json" and (match.group(1) not in tiers or tiers[match.group(1)] == digit):
            info = entry.stat(follow_symlinks=False)
            if info.st_ino != shared:
                sizes.append(info.st_size)
    return sizes


def has_inode(state, limits, tier):
    """
    Args:
        state: The launcher's state directory.
        limits: The launcher's limits.
        tier: Tier of the job.

    Returns:
        True when one more report and its ledger entry stay within the tier's part of state_inodes.
    """
    share = limits["state_inodes"] // REPORT_SHARE * limits["report_percent"][tier]
    return (len(held(state, tier)) + 1) * REPORT_INODES * 100 <= share


def has_room(state, limits, size, tier):
    """
    Args:
        state: The launcher's state directory.
        limits: The launcher's limits.
        size: Bytes of the report about to be stored.
        tier: Tier of the job; each tier may only fill its report_percent of the store's share.

    Returns:
        True when the tier's stored reports plus this one stay within the tier's part of the store's share of state_bytes and state_inodes.
    """
    fits_bytes = (sum(held(state, tier)) + size) * 100 <= limits["state_bytes"] // REPORT_SHARE * limits["report_percent"][tier]
    return fits_bytes and has_inode(state, limits, tier)
