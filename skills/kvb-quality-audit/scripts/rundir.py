import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from scope import PRIVATE, Usage, held, owned, put_at
from seeding import searched

UPSTREAM = Path(__file__).resolve().parents[1] / "upstream"
VERDICTS = ("confirmed", "needs_validation", "rejected")
SEVERITIES = ("critical", "high", "medium", "low", "informational")
BLOCKING = frozenset({"critical", "high"})
UNFINISHED = frozenset({"planned", "in_progress"})
UNREAD = frozenset({"not_applicable", "out_of_scope"})
BOUND = ("tree", "range", "upstream", "profile", "budget")
MARKER = "audit-binding.json"
FINDINGS = "findings.json"
LEDGER = "coverage-ledger.json"
METADATA = "run-metadata.json"
EVIDENCE = (FINDINGS, LEDGER, METADATA)
AGENTS = "agents"
COMPLETE = "complete"
VALIDATORS = {FINDINGS: "validate-findings.cjs", LEDGER: "validate-coverage-ledger.cjs"}
HUNT_WAVE = 1
COVERAGE_WAVE = 2
REASON_CHARS = 200
LISTED = 5
INPUT_BYTES = 5 * 1024 * 1024


class Run(NamedTuple):
    """
    Attributes:
        findings: The validated findings and those carried over.
        own: The validated findings this run wrote itself.
        ledger: The validated coverage ledger this run wrote itself.
        judgement: The verdict and severity counts, the unit statuses, the
            sha256 of every EVIDENCE file as read and, for a run that
            carries, how many units and which records came from which tree.
        blocked: Whether the audit blocks the release.
        rooted: The agents that own a directory of the run.
    """

    findings: list
    own: list
    ledger: list
    judgement: dict
    blocked: bool
    rooted: set


def listed(names: list) -> str:
    return ", ".join(str(name) for name in names[:LISTED]) + (" ..." if len(names) > LISTED else "")


def binding(plan: dict) -> dict:
    """
    Returns:
        What binds a run to the request of the plan. The tree it carries
        from, and the sha256 of the files of every audit that hands something
        over, join only when there is one, so the runs of an audit that
        carries nothing keep the binding they had and none rests on an
        earlier audit replaced since prepare.
    """
    return {key: plan[key] for key in BOUND} | carrying(plan)


def carrying(plan: dict) -> dict:
    return {} if plan["carry"] is None else {"carry": plan["carry"], "sources": plan["sources"]}


def run_dir(folder: Path, plan: dict) -> Path:
    return folder / f"run-{plan['tree']}"


def contents(run: Path, names: tuple[str, ...]) -> dict[str, bytes]:
    """
    Args:
        run: A run-<tree> directory.
        names: The files to read in it.

    Returns:
        The bytes of each file, read through a descriptor of run, which must
        be a directory of the caller's, writable by no one else and no
        symbolic link, each file a regular file opened without following a
        link: an earlier run linked in as run-<tree> never stands in for this
        one.
    """
    try:
        directory = os.open(run, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as error:
        raise Usage(f"{run} is no directory of its own ({error.strerror}): prepare creates it") from None
    try:
        owned(run, os.fstat(directory))
        return {name: read_at(directory, run, name) for name in names}
    finally:
        os.close(directory)


def read_at(directory: int, run: Path, name: str) -> bytes:
    """
    Returns:
        The bytes of name, read without following a link and only once its
        descriptor shows a regular file of at most INPUT_BYTES, the limit
        the upstream validators apply; a file that grows or shrinks while
        read is refused, so nothing past the limit is ever allocated.
    """
    try:
        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except OSError as error:
        raise Usage(f"{run / name} cannot be read as a file of its own, no link followed ({error.strerror})") from None
    with os.fdopen(handle, "rb") as stream:
        status = os.fstat(handle)
        if not stat.S_ISREG(status.st_mode):
            raise Usage(f"{run / name} is no regular file")
        if status.st_size > INPUT_BYTES:
            raise Usage(f"{run / name} holds {status.st_size} bytes, more than the {INPUT_BYTES} the validators accept")
        data = stream.read(status.st_size + 1)
    if len(data) != status.st_size:
        raise Usage(f"{run / name} changed size while read: remove it and audit again")
    return data


def bound(run: Path) -> object:
    try:
        return json.loads(contents(run, (MARKER,))[MARKER])
    except (Usage, ValueError):
        return None


def started(folder: Path, plan: dict) -> None:
    """
    Args:
        folder: The output directory.
        plan: The derived plan.

    Raises:
        Usage when run-<tree> already exists without this request's binding:
        a run copied from another tree or range, or left by a prepare that
        bound none, never becomes this request's run; also when folder turned
        into a symbolic link, since both the directory and its binding are
        made through a descriptor of folder.
    """
    run = run_dir(folder, plan)
    with held(folder, None) as above:
        try:
            os.mkdir(run.name, PRIVATE, dir_fd=above)
        except FileExistsError:
            if bound(run) != binding(plan):
                raise Usage(f"{run} holds no binding of {plan['range']} at tree {plan['tree']}: remove it and prepare again") from None
            return
        with held(run, above) as directory:
            put_at(directory, run, MARKER, json.dumps(binding(plan), indent=2, sort_keys=True))


def validated(root: Path, run: Path, files: dict[str, bytes], plan: dict) -> tuple[list, list]:
    """
    Args:
        root: The audited repository, from which node never comes.
        run: The audit's output directory.
        files: The bytes of its findings and coverage ledger.
        plan: The derived plan.

    Returns:
        The findings and the coverage ledger, once both upstream validators
        pass on exactly the bytes parsed here, the ledger and the units
        carried over reviewed every changed file, the ledger has a unit of
        its own and keeps the profile's waves: the validators accept an
        empty ledger, which would attest an audit that read nothing.
    """
    node = shutil.which("node", path=searched(root))
    if node is None:
        raise Usage("missing tool: node, which runs the upstream validators")
    with tempfile.TemporaryDirectory() as scratch:
        for name, validator in VALIDATORS.items():
            copy = Path(scratch) / name
            copy.write_bytes(files[name])
            result = subprocess.run([node, str(UPSTREAM / validator), str(copy)], env=os.environ | {"PATH": searched(root)}, capture_output=True, text=True, check=False)
            if result.returncode != 0:
                raise Usage(f"{validator} refused {run / name}: {result.stderr.strip()[:REASON_CHARS]}")
    ledger = json.loads(files[LEDGER])
    covering(plan, ledger)
    waves(ledger, plan["profile"])
    return json.loads(files[FINDINGS]), ledger


def covering(plan: dict, ledger: list) -> None:
    """
    Args:
        plan: The derived plan.
        ledger: The coverage ledger this run wrote itself.

    Raises:
        Usage when neither it nor a unit carried over reviewed a changed
        file, or when it holds no unit that read one.
    """
    reviewed = {path for unit in [*ledger, *inherited(plan, "units", "coverage_id", ledger)] for path in unit["reviewed_paths"]}
    unread = [name for name in plan["files"] if name not in reviewed]
    if unread:
        raise Usage(f"the coverage ledger reviewed none of {listed(unread)}")
    if not any(unit["reviewed_paths"] for unit in ledger):
        raise Usage("the coverage ledger holds no unit that read a file, and an audit never rests on carried ones alone")


def inherited(plan: dict, kind: str, key: str, own: list) -> list:
    """
    Args:
        plan: The derived plan.
        kind: `units` or `records`.
        key: The field that identifies one.
        own: What this run wrote itself of that kind.

    Returns:
        What the earlier runs hand over and this run did not judge anew.
    """
    judged_here = {entry[key] for entry in own}
    return [entry for run in plan["carried"] for entry in run[kind] if entry[key] not in judged_here]


def due(plan: dict, kind: str) -> set[str]:
    return {name for run in plan["carried"] for name in run["due"][kind]}


def origins(plan: dict, own: list, ledger: list) -> dict:
    """
    Args:
        plan: The derived plan.
        own: The findings this run wrote itself.
        ledger: The coverage ledger this run wrote itself.

    Returns:
        For a run that carries, how many units and the fingerprint of every
        record that came from the audit of which tree; nothing for any other.
    """
    if plan["carry"] is None:
        return {}
    units, records = {unit["coverage_id"] for unit in ledger}, {item["fingerprint"] for item in own}
    counts = {
        run["tree"]: {
            "units": sum(unit["coverage_id"] not in units for unit in run["units"]),
            "records": [item["fingerprint"] for item in run["records"] if item["fingerprint"] not in records],
        }
        for run in plan["carried"]
    }
    return {"carried": counts}


def waves(ledger: list, profile: str) -> None:
    """
    Args:
        ledger: The validated coverage ledger.
        profile: The plan's profile.

    Raises:
        Usage when a quick audit reviewed paths in a wave past the coverage
        wave, or its coverage wave read a file a hunt-wave unit had already
        reviewed: quick runs one hunt wave plus one coverage wave for the
        files nobody owned, never a second hunt.
    """
    if profile != "quick":
        return
    reviewed = [(unit["coverage_id"], state) for unit in ledger for state in (unit, *unit["attempts"]) if state["reviewed_paths"]]
    hunted = {path for _name, state in reviewed if state["wave"] == HUNT_WAVE for path in state["reviewed_paths"]}
    for name, state in reviewed:
        kept_wave(name, state, hunted)


def kept_wave(name: str, state: dict, hunted: set) -> None:
    if state["wave"] > COVERAGE_WAVE:
        raise Usage(f"the quick profile runs one coverage wave at most: {name} reviewed paths in wave {state['wave']}")
    owned_paths = sorted(hunted & set(state["reviewed_paths"]))
    if state["wave"] == COVERAGE_WAVE and owned_paths:
        raise Usage(f"the coverage wave reads only files no hunt-wave unit reviewed: {name} read {listed(owned_paths)}")


def states(ledger: list) -> list:
    return [*ledger, *(attempt for unit in ledger for attempt in unit["attempts"])]


def finished(plan: dict, own: list, records: list, ledger: list) -> None:
    """
    Args:
        plan: The derived plan holding the MEDUSA seeds.
        own: The validated findings this run wrote itself.
        records: The findings carried over.
        ledger: The validated coverage ledger this run wrote itself.

    Raises:
        Usage when a seed has no findings record, a candidate of a unit or of
        an archived attempt has none of this run, or a unit is still planned
        or in progress: an audit that stopped early must not attest from the
        records it happened to write, nor from those of another one.
    """
    judged_here = {item["fingerprint"] for item in own}
    seeded = {seed["fingerprint"] for seed in plan["seeds"]} - {item["fingerprint"] for item in records}
    found = {name for state in states(ledger) for name in state["result_fingerprints"]}
    missing = sorted((seeded | found) - judged_here)
    if missing:
        raise Usage(f"the audit is unfinished: no findings record for {listed(missing)}")
    open_units = sorted(unit["coverage_id"] for unit in ledger if unit["status"] in UNFINISHED)
    if open_units:
        raise Usage(f"the audit is unfinished: units still open: {listed(open_units)}")


def renewed(plan: dict, own: list, ledger: list) -> None:
    """
    Args:
        plan: The derived plan.
        own: The validated findings this run wrote itself.
        ledger: The validated coverage ledger this run wrote itself.

    Raises:
        Usage when a record or unit an earlier audit left due has no new one
        of the same id here, or a unit that only says nobody has to read it:
        what fell or stayed open never just vanishes.
    """
    records = due(plan, "records") - {item["fingerprint"] for item in own}
    units = due(plan, "units") - {unit["coverage_id"] for unit in ledger if unit["status"] not in UNREAD}
    if records or units:
        again = listed([*sorted(records), *sorted(units)])
        raise Usage(f"the audit is unfinished: no new judgement of what the audit it carries from left open or a change undid: {again}")


def counted(findings: list) -> tuple[dict, dict]:
    verdicts = dict.fromkeys(VERDICTS, 0)
    severities = dict.fromkeys(SEVERITIES, 0)
    for item in findings:
        verdicts[item["verdict"]] += 1
        if item["verdict"] == "confirmed":
            severities[item["severity"]["overall_severity"]] += 1
    return verdicts, severities


def completed(plan: dict, data: bytes) -> None:
    """
    Args:
        plan: The derived plan.
        data: The bytes of run-metadata.json.

    Raises:
        Usage unless the run's own metadata calls it complete for the plan's
        tree and profile, with full coverage and no reason it stopped: the
        files of another tree's run never attest this one, and units that read
        covered never outvote a coordinator that recorded a skipped critic.
    """
    try:
        metadata = json.loads(data)
    except (ValueError, RecursionError):
        metadata = None
    if not isinstance(metadata, dict):
        raise Usage(f"{METADATA} holds no JSON object")
    wanted = {"source_ref": (plan["tree"],), "run_status": (COMPLETE,), "profile": (plan["profile"],), "coverage_complete": (None, True), "incomplete_reason": (None,)}
    for key, allowed in wanted.items():
        value = metadata.get(key)
        if not any(value is item or type(value) is str and value == item for item in allowed):
            raise Usage(f"the audit is unfinished or of another tree than {plan['tree']}: {METADATA} records {key} {json.dumps(value)[:REASON_CHARS]}")


def roots(run: Path) -> set[str]:
    """
    Args:
        run: The run-<tree> directory.

    Returns:
        The name of every directory below its AGENTS folder, where each
        hunter and verifier gets one, no link followed; none without it.
    """
    try:
        directory = os.open(run / AGENTS, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return set()
    except OSError as error:
        raise Usage(f"{run / AGENTS} is no directory of its own ({error.strerror})") from None
    try:
        with os.scandir(directory) as entries:
            return {entry.name for entry in entries if entry.is_dir(follow_symlinks=False)}
    finally:
        os.close(directory)


def judged(root: Path, plan: dict, folder: Path) -> Run:
    """
    Args:
        root: The audited repository.
        plan: The derived plan.
        folder: The output directory holding run-<tree>.

    Returns:
        The run, once run-<tree> carries the binding prepare wrote for this
        tree, range, upstream, profile and budget. An unvalidated record, a
        confirmed critical or high finding, or a blocked unit or archived
        attempt blocks it.
    """
    run = run_dir(folder, plan)
    files = contents(run, (MARKER, *EVIDENCE))
    try:
        marker = json.loads(files[MARKER])
    except ValueError:
        marker = None
    if marker != binding(plan):
        raise Usage(f"{run} holds no binding of {plan['range']} at tree {plan['tree']}: only the run prepare started for this request attests")
    own, ledger = validated(root, run, files, plan)
    units, records = inherited(plan, "units", "coverage_id", ledger), inherited(plan, "records", "fingerprint", own)
    findings = [*own, *records]
    finished(plan, own, records, ledger)
    renewed(plan, own, ledger)
    completed(plan, files[METADATA])
    verdicts, severities = counted(findings)
    blocked = verdicts["needs_validation"] or any(severities[name] for name in BLOCKING) or any(state["status"] == "blocked" for state in states(ledger))
    coverage = dict(sorted(Counter(unit["status"] for unit in [*ledger, *units]).items()))
    digests = {name: hashlib.sha256(files[name]).hexdigest() for name in EVIDENCE}
    judgement = {"verdicts": verdicts, "severities": severities, "coverage": coverage, "sha256": digests} | origins(plan, own, ledger)
    return Run(findings, own, ledger, judgement, bool(blocked), roots(run))
