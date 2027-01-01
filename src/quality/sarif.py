import gzip
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import quote

from quality import QualityError, __version__
from quality.adapters import REGISTRY
from quality.adapters.unbundled import reads_repository
from quality.report import related_of, sorted_hits
from quality.ruledata import BUILTIN, locate, read_yaml, require

VERSION = "2.1.0"
SCHEMA = "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"
INFORMATION_URI = "https://github.com/infinito-nexus/quality"
SOURCE_ROOT = "%SRCROOT%"
LEVELS = {"critical": "error", "high": "error", "medium": "warning", "low": "note", "informational": "note"}
FILE_LINE = 1
LINK = re.compile(r"\[([^\[\]]*)\]\(")
CLOSED = re.compile(r"(?<!\\)((?:\\\\)*)\]\(")
RUNS_KEY = "sarif_max_runs"
RESULTS_KEY = "sarif_max_results"
GZIP_BYTES_KEY = "sarif_max_gzip_bytes"
AUDIT_TOOL = "kvb-quality-audit"
AUDIT_PREFIX = "run-"
AUDIT_PROPERTIES = ("verdict", "range", "tree")
AUDIT_BINDING = "audit-binding.json"
AUDIT_FINDINGS = "findings.json"
AUDIT_RULES = {
    "confirmed": "A vulnerability the release audit confirmed",
    "needs_validation": "A suspected vulnerability the release audit has not validated yet",
}
UNVALIDATED_LEVEL = "warning"
SINK = "sink"
AUDIT_FAILURES = (OSError, ValueError, LookupError, TypeError)
WORK_TREE_RUN = {"input": "worktree"}


def category(tool: str) -> str:
    return f"quality/{tool}/"


def level_of(severity: str) -> str:
    """
    Args:
        severity: A catalogue or audit severity.

    Returns:
        Its SARIF level: critical and high `error`, medium `warning`, low and
        informational `note`.

    Raises:
        QualityError: The severity has no level.
    """
    if severity not in LEVELS:
        message = f"SARIF: severity {severity!r} maps to no SARIF level"
        raise QualityError(message)
    return LEVELS[severity]


def location(path: str, line: int) -> dict:
    artifact = {"uri": quote(path, safe="/", errors="surrogateescape"), "uriBaseId": SOURCE_ROOT}
    return {"physicalLocation": {"artifactLocation": artifact, "region": {"startLine": line}}}


def start_line(hit) -> int:
    return FILE_LINE if hit.line is None else hit.line


def worded(text: str) -> dict:
    """
    Args:
        text: What a reader sees.

    Returns:
        The SARIF message for it. A brace stands there twice, since a single
        one starts a placeholder (SARIF 2.1.0, 3.11.5), and the brackets of a
        `[text](address)` with a backslash, since that shows a link (3.11.6).
        A `](` alone gets one too, since the text of a link may hold
        brackets of its own.
    """
    unlinked = CLOSED.sub(r"\1\\](", LINK.sub(r"\\[\1\\](", text))
    return {"text": unlinked.replace("{", "{{").replace("}", "}}")}


def message_of(hit) -> str:
    return hit.rule.summary if hit.value is None else f"{hit.rule.summary} (value {hit.value})"


def result_of(hit) -> dict:
    """
    Args:
        hit: A finding.

    Returns:
        The SARIF result: rule id, level, the rule's summary and the
        finding's place.
    """
    result = {
        "ruleId": hit.rule.id,
        "level": level_of(hit.rule.severity),
        "message": worded(message_of(hit)),
        "locations": [location(hit.path, start_line(hit))],
    }
    if hit.group:
        result["relatedLocations"] = [related_location(index, side) for index, side in enumerate(related_of(hit))]
    return result


def related_location(index: int, side: dict) -> dict:
    """
    Args:
        index: Position of the side among the finding's related sides.
        side: Path, first and last line of one other side of its group.

    Returns:
        The SARIF related location of that side with its line range.
    """
    found = location(side["path"], side["start"])
    found["physicalLocation"]["region"]["endLine"] = side["end"]
    return {"id": index, **found}


def descriptor(rule_id: str, text: str) -> dict:
    return {"id": rule_id, "shortDescription": worded(text)}


def run_of(tool: str, results: list, rules: list) -> dict:
    driver = {"name": tool, "version": __version__, "informationUri": INFORMATION_URI, "rules": rules}
    run = {"tool": {"driver": driver}, "automationDetails": {"id": category(tool)}, "results": results}
    if reads_repository(REGISTRY.get(tool)):
        run["properties"] = dict(WORK_TREE_RUN)
    return run


def run_name(hit) -> str:
    return hit.tool if hit.tool else BUILTIN


def tool_runs(outcome) -> list:
    """
    Args:
        outcome: A finished --all check.

    Returns:
        One run per tool that ran and one for the runner's own checks, in
        name order, each holding its open findings. A waived finding is
        left out, since code scanning keeps a suppressed result open as an
        alert. The run of a tool that lints the work tree instead of the
        index carries WORK_TREE_RUN in `properties`, so it never claims the
        tree an audit run attests.
    """
    grouped = {tool: [] for tool in (*outcome.ran, BUILTIN)}
    for hit in sorted_hits(outcome.findings):
        grouped.setdefault(run_name(hit), []).append(hit)
    runs = []
    for tool, hits in sorted(grouped.items()):
        rules = {hit.rule.id: descriptor(hit.rule.id, hit.rule.summary) for hit in hits}
        runs.append(run_of(tool, [result_of(hit) for hit in hits], [rules[key] for key in sorted(rules)]))
    return runs


def audit_place(item: dict) -> dict:
    sinks = [place for place in item["trace"] if place["kind"] == SINK]
    return sinks[0] if sinks else item["evidence"][0]


def audit_level(item: dict) -> str:
    if item["verdict"] == "confirmed":
        return level_of(item["severity"]["overall_severity"])
    return UNVALIDATED_LEVEL


def audit_result(item: dict) -> dict:
    place = audit_place(item)
    return {
        "ruleId": f"audit.{item['verdict']}",
        "level": audit_level(item),
        "message": worded(item["title"]),
        "locations": [location(place["file"], place["line"])],
        "partialFingerprints": {"auditFingerprint": item["fingerprint"]},
    }


def attested_findings(folder: Path, digests: dict) -> list:
    """
    Args:
        folder: A run directory of an audit.
        digests: The sha256 an attestation names per file of it.

    Returns:
        Its findings.

    Raises:
        QualityError: One of the files is not the one the attestation names.
    """
    files = {name: (folder / name).read_bytes() for name in digests}
    if any(hashlib.sha256(files[name]).hexdigest() != digests[name] for name in digests):
        message = f"--audit: {folder} changed since it was attested or carried from"
        raise QualityError(message)
    findings = json.loads(files[AUDIT_FINDINGS])
    if not isinstance(findings, list):
        raise TypeError(findings)
    return findings


def carried_over(folder: Path, attestation: dict) -> list:
    """
    Args:
        folder: As audit_run() takes it.
        attestation: Its attestation.

    Returns:
        The findings the attestation took over from earlier runs beside
        folder.
    """
    found = []
    for tree, kept in attestation["carried"].items() if "carried" in attestation else ():
        earlier = attested_findings(folder.parent / f"{AUDIT_PREFIX}{tree}", attestation["sources"][tree])
        found += [item for item in earlier if item["fingerprint"] in kept["records"]]
    return found


def audit_run(folder: Path) -> dict:
    """
    Args:
        folder: A kvb-quality-audit run directory, `<out>/run-<tree>`, next
            to its `attestation-<tree>.json`.

    Returns:
        The run `kvb-quality-audit`: one result per confirmed or unvalidated
        finding, those taken over from earlier runs included, and the
        attestation's verdict, range and tree in `properties`. Rejected findings refute a suspicion and stay out.

    Raises:
        QualityError: The directory is no audit run, a file in it does not
            follow the audit's schema or is not the one its attestation
            names, or the range its `audit-binding.json`
            names differs from the attestation's: a run left by an earlier
            request under the same tree, beside a newer attestation such as a
            docs-only skip, never lends it findings.
    """
    tree = folder.name.removeprefix(AUDIT_PREFIX)
    if not folder.name.startswith(AUDIT_PREFIX) or not tree:
        message = f"--audit {folder} names no {AUDIT_PREFIX}<tree> directory"
        raise QualityError(message)
    try:
        attestation = json.loads((folder.parent / f"attestation-{tree}.json").read_text(encoding="utf-8"))
        bound = json.loads((folder / AUDIT_BINDING).read_text(encoding="utf-8"))
        if bound["range"] != attestation["range"]:
            message = f"--audit {folder} holds the run of another request than its attestation: {bound['range']}"
            raise QualityError(message)
        findings = attested_findings(folder, attestation["sha256"]) + carried_over(folder, attestation)
        results = [audit_result(item) for item in findings if item["verdict"] in AUDIT_RULES]
        properties = {key: attestation[key] for key in AUDIT_PROPERTIES}
    except AUDIT_FAILURES as error:
        message = f"--audit {folder} holds no attested audit run ({type(error).__name__})"
        raise QualityError(message) from None
    run = run_of(AUDIT_TOOL, results, [descriptor(f"audit.{name}", text) for name, text in AUDIT_RULES.items()])
    run["properties"] = properties
    return run


def document_of(runs: list) -> dict:
    return {"$schema": SCHEMA, "version": VERSION, "runs": runs}


def refuse_runs(runs: list, limits: dict) -> None:
    """
    Args:
        runs: The runs of one upload.
        limits: limits.yml.

    Raises:
        QualityError: The upload holds more runs than GitHub accepts, a run
            more results, or two runs share tool and category.
    """
    most = require(limits, RUNS_KEY, "limits.yml")
    if len(runs) > most:
        message = f"SARIF: {len(runs)} runs exceed GitHub's limit {RUNS_KEY} of {most} per file"
        raise QualityError(message)
    results = require(limits, RESULTS_KEY, "limits.yml")
    for run in runs:
        name = run["tool"]["driver"]["name"]
        if len(run["results"]) > results:
            message = f"SARIF: run {name} holds {len(run['results'])} results, over GitHub's limit {RESULTS_KEY} of {results}"
            raise QualityError(message)
    pairs = Counter((run["tool"]["driver"]["name"], run["automationDetails"]["id"]) for run in runs)
    repeated = sorted(pair for pair, count in pairs.items() if count > 1)
    if repeated:
        message = f"SARIF: two runs share tool {repeated[0][0]} and category {repeated[0][1]}, which GitHub refuses in one SARIF file"
        raise QualityError(message)


def refuse_size(encoded: bytes, limits: dict) -> None:
    most = require(limits, GZIP_BYTES_KEY, "limits.yml")
    size = len(gzip.compress(encoded))
    if size > most:
        message = f"SARIF: {size} bytes gzipped exceed GitHub's limit {GZIP_BYTES_KEY} of {most}"
        raise QualityError(message)


def encoded_document(runs: list, limits: dict) -> bytes:
    """
    Args:
        runs: The runs of one upload.
        limits: limits.yml.

    Returns:
        The SARIF file's bytes once every GitHub limit holds.

    Raises:
        QualityError: A limit is broken; the message names it.
    """
    refuse_runs(runs, limits)
    encoded = json.dumps(document_of(runs), indent=2, sort_keys=True).encode("utf-8")
    refuse_size(encoded, limits)
    return encoded


def upload(outcome, audit: str | None, rules: str | None) -> bytes:
    """
    Args:
        outcome: A finished --all check.
        audit: The --audit run directory, or None.
        rules: The --rules value, or None for the packaged rule data.

    Returns:
        The content of its --sarif file.

    Raises:
        QualityError: A GitHub limit is broken, or the audit run is unreadable
            or attests another tree than the one --all scanned.
    """
    runs = tool_runs(outcome)
    if audit is not None:
        run = audit_run(Path(audit))
        if outcome.tree is None or run["properties"]["tree"] != outcome.tree:
            message = f"--audit {audit} attests another tree than the one --all scanned, which must be HEAD's tree with an index equal to it"
            raise QualityError(message)
        runs.append(run)
    limits = read_yaml(locate(rules) / "limits.yml")
    return encoded_document(runs, limits)


def save(encoded: bytes, target: str) -> None:
    """
    Args:
        encoded: What upload() returned.
        target: The --sarif file.

    Raises:
        QualityError: The file cannot be written.
    """
    try:
        Path(target).write_bytes(encoded)
    except OSError as error:
        message = f"--sarif {target} could not be written ({error.strerror})"
        raise QualityError(message) from None
