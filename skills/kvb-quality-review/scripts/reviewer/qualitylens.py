import hashlib
import os
from dataclasses import replace
from pathlib import Path

from quality import QualityError, __version__
from quality.agent.scratch import Scratch
from quality.modes import FAST, Options, check, check_base, open_session, tier_of
from quality.online.outcome import online_outcome, prepared
from quality.optout import ONLINE, TOOL_OFF
from quality.report import architecture_of, legal_of, public_finding, ux_of
from quality.ruledata import RuleData

from . import judgement, ledger
from .document import Result, failed, skipped
from .guides import guides
from .options import ALL, BASE, RANGE, STAGED, Request
from .target import HEAD, Change, PinnedRepo, blob_text, finding_blobs

QUALITY = "quality"
DEEP = "quality-deep"
LEGAL = "legal"
ARCHITECTURE = "architecture"
UX = judgement.UX
UX_JUDGEMENT = "ux-judgement"
LENSES = (QUALITY, LEGAL, ARCHITECTURE, UX)
LEDGER_LENSES = (LEGAL, ARCHITECTURE, UX)
CHECK_MODES = {STAGED: "staged", ALL: "all", BASE: "base", RANGE: "base"}
DATABASE_NOTE = "vulnerability database:"
NOT_COVERED = "not_covered: "
UNCHECKED_MARK = "~"
DIGEST_LENGTH = 16
STAGED_DEEP = "quality check --staged runs the fast tier only"
OUTSIDE_UX = "the change touches no page, no line that speaks to a person and no text somebody acts on"
NOT_JUDGED = "a judgement, not a measurement: judge by ux.md beside SKILL.md and pass the answer with --ux-judgement"
NO_DATABASE = "the deep tier needs a vulnerability database: pass --db <dir>"


def rules_digest(directory: Path) -> str:
    """
    Args:
        directory: The rule data quality check reads.

    Returns:
        The leading DIGEST_LENGTH hex digits of one sha256 over the path and
        content of every rule file, the rule-set version.
    """
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*.yml")):
        digest.update(path.relative_to(directory).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()[:DIGEST_LENGTH]


def deep_reason(request: Request) -> str | None:
    if request.mode == STAGED:
        return STAGED_DEEP
    return NO_DATABASE if request.db is None else None


def options_of(request: Request, change: Change, data: RuleData, deep: bool) -> Options:
    """
    Args:
        request: The parsed command line.
        change: The reviewed change.
        data: The packaged rule data.
        deep: True to run the deep tier too.

    Returns:
        The options of `quality check`: --base and --range check from the
        merge base, and without the deep tier a diff or --all run leaves its
        rules out, so it needs no database.
    """
    fast = None if deep or request.mode == STAGED else [rule.id for rule in data.rules if tier_of(rule) in (FAST, ONLINE)]
    return Options(CHECK_MODES[request.mode], change.base, None, request.db, False, change.repo.root, None, fast, False, True)


def outcome_of(options: Options, pin: str | None):
    """
    Args:
        options: The options of `quality check`.
        pin: The end of a --range, or None.

    Returns:
        The outcome of `quality check` without --online: no request leaves,
        and each rule that needs one is noted as not_covered.
    """
    return online_outcome(checked(options, pin), prepared(False, options, os.environ))


def checked(options: Options, pin: str | None):
    """
    Args:
        options: The options of `quality check`.
        pin: The end of a --range, or None.

    Returns:
        The outcome of `check()`, for a --range that of `--base` with HEAD
        pinned to the range end.
    """
    if pin is None:
        return check(options)
    with Scratch("quality-review-", None) as scratch:
        session = open_session(options, scratch)
        moved = replace(session, repo=PinnedRepo(session.repo, pin))
        outcome = check_base(moved, options)
        return replace(outcome, notes=[*outcome.notes, *moved.notes])


def lens_of(hit, interface: frozenset | None) -> str:
    """
    Args:
        hit: Internal finding of quality check.
        interface: The changed files inside the scope of the UX score, None
            for --all.

    Returns:
        The lens of the weight its rule carries; a UX finding outside the
        scope, as in a test, belongs to quality.
    """
    if hit.rule.legal:
        return LEGAL
    if hit.rule.ux and (interface is None or hit.path in interface):
        return UX
    return ARCHITECTURE if hit.rule.architecture else QUALITY


def message_of(item: dict) -> str:
    value = "" if item["value"] is None else f" (value {item['value']})"
    principle = "" if item["lens"] is None else f" (principle {item['lens']})"
    return f"{item['summary']}{value}{principle}"


def finding_of(hit, blobs: dict, interface: frozenset | None) -> dict:
    """
    Args:
        hit: Internal finding of quality check.
        blobs: (path, commit) to blob hash.
        interface: As lens_of() takes it.

    Returns:
        The review finding; its message is the rule's summary, never the
        tool's text, which may quote a secret.
    """
    item = public_finding(hit)
    return {
        "lens": lens_of(hit, interface),
        "rule": item["rule"],
        "severity": item["severity"],
        "path": item["path"],
        "line": item["line"],
        "message": message_of(item),
        "commit": item["commit"],
        "tier": tier_of(hit.rule),
        "blob": blobs.get((hit.path, hit.commit)),
    }


def accepted_out(change: Change, pairs: list, revision: str) -> list:
    """
    Args:
        change: The reviewed change.
        pairs: (hit, review finding) of every finding.
        revision: The commit the findings come from.

    Returns:
        The pairs without the legal, architecture and UX findings a row of the
        shared accepted-findings ledger accepts.
    """
    reviewed = ledger.rows(change.repo.root, revision)
    bound = [index for index, (_hit, item) in enumerate(pairs) if item["lens"] in LEDGER_LENSES]
    items = [pairs[index][1] for index in bound]
    flags = ledger.kept(items, ledger_texts(change, items, reviewed), reviewed)
    dropped = {index for index, flag in zip(bound, flags, strict=True) if not flag}
    return [pair for index, pair in enumerate(pairs) if index not in dropped]


def ledger_texts(change: Change, items: list, reviewed: set) -> dict:
    """
    Args:
        change: The reviewed change.
        items: Review findings the ledger binds.
        reviewed: The ledger's rows.

    Returns:
        Path to its text at the target, read only for a finding whose rule
        and path a row names.
    """
    named = ledger.wanted(reviewed)
    oids = {item["path"]: item["blob"] for item in items if (item["rule"], item["path"]) in named and item["blob"]}
    return {path: blob_text(change.repo, oid) for path, oid in oids.items()}


def scores_of(outcome, hits: list) -> dict:
    """
    Args:
        outcome: The outcome of `quality check`.
        hits: Its findings left after --path and the ledger.

    Returns:
        The legal and architecture values of those findings, `~<n>` for a
        legal value with unchecked licences; both None for --all, which has
        no base to ratchet against.
    """
    if outcome.legal is None:
        return {LEGAL: None, ARCHITECTURE: None}
    legal = legal_of(hits, []).score
    return {
        LEGAL: f"{UNCHECKED_MARK}{legal}" if outcome.legal.unchecked else legal,
        ARCHITECTURE: architecture_of(hits),
    }


def version_of(digest: str, outcome, deep: bool) -> str:
    version = f"quality {__version__} rules sha256:{digest}"
    notes = [note for note in outcome.notes if note.startswith(DATABASE_NOTE)] if deep else []
    return "; ".join([version, *notes])


def quality_results(request: Request, change: Change, data: RuleData, rules: Path) -> list:
    """
    Args:
        request: The parsed command line.
        change: The reviewed change.
        data: The packaged rule data.
        rules: Its directory.

    Returns:
        The results of the lenses quality check fills: quality, its deep
        tier, legal, architecture and UX. A failing check is a tool error of
        each; rules it left pending are one of the quality lens.
    """
    reason = deep_reason(request)
    deep = reason is None
    tier = [] if deep else [skipped(DEEP, reason)]
    try:
        revision = change.repo.head() or HEAD
        outcome = outcome_of(options_of(request, change, data, deep), change.pin)
        pairs = reviewed_pairs(request, change, outcome, revision)
    except QualityError as error:
        return [failed(lens, f"quality check: {error}") for lens in LENSES + ((DEEP,) if deep else ())] + tier
    version = version_of(rules_digest(rules), outcome, deep)
    checked = lens_results(outcome, pairs, version) + ux_results(request, change, outcome, pairs, version)
    return checked + ([Result(DEEP, version, [], {}, None, None)] if deep else tier)


def reviewed_pairs(request: Request, change: Change, outcome, revision: str) -> list:
    """
    Args:
        request: The parsed command line.
        change: The reviewed change.
        outcome: The outcome of `quality check`.
        revision: The commit its findings come from, read before it ran.

    Returns:
        (hit, review finding) of every finding inside --path that no row of
        the accepted-findings ledger accepts.
    """
    hits = [hit for hit in outcome.findings if request.covers(hit.path)]
    blobs = finding_blobs(change, hits)
    return accepted_out(change, [(hit, finding_of(hit, blobs, outcome.interface)) for hit in hits], revision)


def lens_results(outcome, pairs: list, version: str) -> list:
    """
    Args:
        outcome: The outcome of `quality check`.
        pairs: Its (hit, review finding) pairs left after --path and the ledger.
        version: Version of quality and its rule set.

    Returns:
        The results of the quality, legal and architecture lenses; rules the
        check left pending are a tool error of the quality lens, and every
        rule a not_covered note names is skipped with its reason.
    """
    pending = f"pending rules: {', '.join(outcome.incomplete)}" if outcome.incomplete else None
    scores = scores_of(outcome, [hit for hit, _item in pairs])
    grouped = {lens: [item for _hit, item in pairs if item["lens"] == lens] for lens in LENSES}
    return [
        Result(QUALITY, version, grouped[QUALITY], {}, None, pending),
        Result(LEGAL, version, grouped[LEGAL], {LEGAL: scores[LEGAL]}, None, None),
        Result(ARCHITECTURE, version, grouped[ARCHITECTURE], {ARCHITECTURE: scores[ARCHITECTURE]}, None, None),
        *uncovered_rules(outcome.notes),
    ]


def ux_results(request: Request, change: Change, outcome, pairs: list, version: str) -> list:
    """
    Args:
        request: The parsed command line.
        change: The reviewed change.
        outcome: The outcome of `quality check`.
        pairs: Its (hit, review finding) pairs left after --path and the ledger.
        version: Version of quality and its rule set.

    Returns:
        The result of the UX lens, skipped for a change outside the scope of
        the UX score that touches none of its guides() either. An answer to ux.md joins its findings and marks the
        value, past the ledger: a judged rule is a category, so an accepted
        row would hide another fault of the same line. An answer that is
        refused is a tool error of this lens, and a missing one is named.
    """
    found = [item for _hit, item in pairs if item["lens"] == UX]
    if outcome.interface is None:
        return [Result(UX, version, found, {UX: None}, None, None)]
    scope = frozenset(filter(request.covers, outcome.interface | guides(change)))
    try:
        judged = judgement.read(request.judgement, change, scope)
    except QualityError as error:
        return [replace(failed(UX, f"--ux-judgement: {error}"), findings=found)]
    if not scope:
        return [skipped(UX, OUTSIDE_UX)]
    measured = ux_of([hit for hit, _item in pairs], scope)
    unjudged = [skipped(UX_JUDGEMENT, NOT_JUDGED)] if request.judgement is None else []
    return [Result(UX, version, found + judged, {UX: judgement.value_of(measured, judged)}, None, None), *unjudged]


def uncovered_rules(notes: list) -> list:
    """
    Args:
        notes: The notes of `quality check`.

    Returns:
        One skipped result per rule a not_covered note names, such as one
        whose unbundled tool is not on PATH, named after the rule with the
        note's reason; a tool the repository switched off stays out.
    """
    found = [note.removeprefix(NOT_COVERED) for note in notes if note.startswith(NOT_COVERED) and not note.startswith(TOOL_OFF)]
    return [skipped(*note.partition(": ")[::2]) for note in dict.fromkeys(found)]
