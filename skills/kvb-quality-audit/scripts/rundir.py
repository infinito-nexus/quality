import json
import os
import shutil
import stat
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from scope import PRIVATE, Usage, held, owned, put_at

UPSTREAM = Path(__file__).resolve().parents[1] / "upstream"
VERDICTS = ("confirmed", "needs_validation", "rejected")
SEVERITIES = ("critical", "high", "medium", "low", "informational")
BLOCKING = frozenset({"critical", "high"})
UNFINISHED = frozenset({"planned", "in_progress"})
BOUND = ("tree", "range", "upstream", "profile", "budget")
MARKER = "audit-binding.json"
FINDINGS = "findings.json"
LEDGER = "coverage-ledger.json"
VALIDATORS = {FINDINGS: "validate-findings.cjs", LEDGER: "validate-coverage-ledger.cjs"}
HUNT_WAVE = 1
COVERAGE_WAVE = 2
REASON_CHARS = 200
LISTED = 5
INPUT_BYTES = 5 * 1024 * 1024


def listed(names: list) -> str:
    return ", ".join(str(name) for name in names[:LISTED]) + (" ..." if len(names) > LISTED else "")


def binding(plan: dict) -> dict:
    return {key: plan[key] for key in BOUND}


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


def validated(run: Path, files: dict[str, bytes], plan: dict) -> tuple[list, list]:
    """
    Args:
        run: The audit's output directory.
        files: The bytes of its findings and coverage ledger.
        plan: The derived plan.

    Returns:
        The findings and the coverage ledger, once both upstream validators
        pass on exactly the bytes parsed here, the ledger reviewed every
        changed file and keeps the profile's waves: the validators accept an
        empty ledger, which would attest an audit that read nothing.
    """
    node = shutil.which("node")
    if node is None:
        raise Usage("missing tool: node, which runs the upstream validators")
    with tempfile.TemporaryDirectory() as scratch:
        for name, validator in VALIDATORS.items():
            copy = Path(scratch) / name
            copy.write_bytes(files[name])
            result = subprocess.run([node, str(UPSTREAM / validator), str(copy)], capture_output=True, text=True, check=False)
            if result.returncode != 0:
                raise Usage(f"{validator} refused {run / name}: {result.stderr.strip()[:REASON_CHARS]}")
    ledger = json.loads(files[LEDGER])
    reviewed = {path for unit in ledger for path in unit["reviewed_paths"]}
    unread = [name for name in plan["files"] if name not in reviewed]
    if unread:
        raise Usage(f"the coverage ledger reviewed none of {listed(unread)}")
    waves(ledger, plan["profile"])
    return json.loads(files[FINDINGS]), ledger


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


def finished(plan: dict, findings: list, ledger: list) -> None:
    """
    Args:
        plan: The derived plan holding the MEDUSA seeds.
        findings: The validated findings.
        ledger: The validated coverage ledger.

    Raises:
        Usage when a seed or a candidate of a unit or of an archived attempt
        has no findings record, or a unit is still planned or in progress:
        an audit that stopped early must not attest from the records it
        happened to write.
    """
    recorded = {item["fingerprint"] for item in findings}
    owed = {seed["fingerprint"] for seed in plan["seeds"]} | {name for state in states(ledger) for name in state["result_fingerprints"]}
    missing = sorted(owed - recorded)
    if missing:
        raise Usage(f"the audit is unfinished: no findings record for {listed(missing)}")
    open_units = sorted(unit["coverage_id"] for unit in ledger if unit["status"] in UNFINISHED)
    if open_units:
        raise Usage(f"the audit is unfinished: units still open: {listed(open_units)}")


def counted(findings: list) -> tuple[dict, dict]:
    verdicts = dict.fromkeys(VERDICTS, 0)
    severities = dict.fromkeys(SEVERITIES, 0)
    for item in findings:
        verdicts[item["verdict"]] += 1
        if item["verdict"] == "confirmed":
            severities[item["severity"]["overall_severity"]] += 1
    return verdicts, severities


def judged(plan: dict, folder: Path) -> tuple[list, dict, bool]:
    """
    Args:
        plan: The derived plan.
        folder: The output directory holding run-<tree>.

    Returns:
        The validated findings, the verdict and severity counts with the
        ledger's unit statuses, and whether the audit blocks: an unvalidated
        record, a confirmed critical or high finding, or a blocked unit or
        archived attempt. Refused unless run-<tree> carries the binding
        prepare wrote for this tree, range, upstream, profile and budget.
    """
    run = run_dir(folder, plan)
    files = contents(run, (MARKER, FINDINGS, LEDGER))
    try:
        marker = json.loads(files[MARKER])
    except ValueError:
        marker = None
    if marker != binding(plan):
        raise Usage(f"{run} holds no binding of {plan['range']} at tree {plan['tree']}: only the run prepare started for this request attests")
    findings, ledger = validated(run, files, plan)
    finished(plan, findings, ledger)
    verdicts, severities = counted(findings)
    blocked = verdicts["needs_validation"] or any(severities[name] for name in BLOCKING) or any(state["status"] == "blocked" for state in states(ledger))
    coverage = dict(sorted(Counter(unit["status"] for unit in ledger).items()))
    return findings, {"verdicts": verdicts, "severities": severities, "coverage": coverage}, bool(blocked)
