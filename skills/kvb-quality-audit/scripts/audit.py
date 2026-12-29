#!/usr/bin/env kvb-quality-python
"""
Args:
    prepare --repo DIR --out DIR --budget N [--range A..B] [--profile NAME] [--carry TREE]:
        verifies the vendored upstream, here and in ~/.agents/skills,
        against lock.json and the installed security.py against the one
        beside it, resolves the range (newest vX.Y.Z tag on the first-parent
        line of HEAD whose signature `git verify-tag` accepts, to HEAD, by
        default), takes the MEDUSA report of the range itself, on a private
        checkout of the range end and without the scan cache, keeps it as
        <out>/medusa-<tree>.json, then prints the stored attestation of the
        same request once its run and the report support it and writes
        <out>/accept-<tree>.txt again from that run, writes a
        `skipped: docs-only` attestation, or refuses a budget that funds no
        verifier per line with MEDUSA findings and per record --carry
        leaves due, creates <out>/run-<tree> bound to the request and writes the audit plan <out>/plan-<tree>.json. Its seeds
        are the MEDUSA findings of the changed files and the changed files,
        symbolic links and submodules MEDUSA never reads; only the medusa
        lock.json names counts. DIR must be yours, writable by no one else,
        reached through no symbolic link and under directories no other
        user can change. --carry names the tree of an earlier audit in
        DIR whose units and records stay valid where every file they name
        is an unchanged regular file; the plan lists them under `carried`,
        with those due a new judgement.
    attest --repo DIR --out DIR --budget N [--range A..B] [--profile NAME] [--carry TREE] --invocations N --tokens N --minutes N:
        derives the plan and the report again from the same options (the
        files in DIR are the agents' copies and never read back), reads
        <out>/run-<tree> only when it is no link and carries the binding
        prepare wrote, validates its findings.json and coverage-ledger.json
        with the upstream validators, refuses a run its run-metadata.json
        does not call complete, an audit that left a seed, a candidate, a
        unit or a judgement --carry leaves due unfinished, fewer invocations than its agents and records take
        or a seed whose sha1 `security.py accept` would refuse, lists every
        MEDUSA finding a non-blocked audit rejected or rated below MEDUSA
        under `accepted`, records none itself, prints each one's
        `security.py accept` command of the installed script, its reason stripped of control and format
        characters, under this run's council root on stderr and in
        <out>/accept-<tree>.txt for the operator, which a refused run leaves
        empty, and writes <out>/attestation-<tree>.json with the sha256 of
        the report and of every file of the run it read.

Output:
    The plan or attestation as JSON on stdout.

Exit codes:
    0 plan written, pass or skipped; 1 blocked, or partial while a unit is
    deferred or an accept row is pending; 2 usage, lock, install, range,
    MEDUSA, budget, ownership, binding, validation, unfinished-audit or
    stored-attestation error.
"""

import argparse
import contextlib
import hashlib
import json
import sys
import unicodedata
from collections.abc import Iterator
from pathlib import Path

from carrying import carried, outline, unsettled
from docscope import docs_only
from exclusive import aimed_at, alone
from objects import dropped, filling, genuine
from rundir import SEVERITIES, VERDICTS, carrying, judged, started
from scope import (
    UNSCANNED,
    Usage,
    agent_git,
    changed,
    deleted,
    git,
    output_dir,
    pinned,
    put,
    resolved_range,
    shell_word,
    toplevel,
)
from seeding import SECURITY, bound, canonical, scanned, seeds
from staffing import funded, staffed

from quality import printable
from quality.agent import ledger as shared
from quality.agent.state import root as council_root

SKILL = Path(__file__).resolve().parents[1]
UPSTREAM = SKILL / "upstream"
LOCK = SKILL / "lock.json"
INSTALL = Path(".agents") / "skills"
PROFILES = ("quick", "standard", "deep")
SKIPPED = "skipped: docs-only"
STOPS = frozenset({"blocked", "partial"})
REINSTALL = "run `make install` of this quality version, then prepare again"
REUSED = ("tree", "range", "upstream", "profile", "budget", "carry")
COUNTERS = ("invocations", "tokens", "minutes")
REASON_CHARS = 200
CONTROL = frozenset({"Cc", "Cf"})
LOWEST = {"info": "informational"}


def verified_upstream(folder: Path) -> dict:
    """
    Args:
        folder: The upstream directory of the running copy or of the install.

    Returns:
        The running copy's lock.json, once every vendored file in folder
        matches its sha256 and folder holds no other file.
    """
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    digests = {item["name"]: item["sha256"] for item in lock["files"]}
    try:
        present = sorted(path.name for path in folder.iterdir())
        if present != sorted(digests):
            raise Usage(f"{folder} holds {present}, lock.json names {sorted(digests)}")
        for name, digest in digests.items():
            if hashlib.sha256((folder / name).read_bytes()).hexdigest() != digest:
                raise Usage(f"{folder / name} differs from lock.json")
    except OSError as error:
        raise Usage(f"{folder} cannot be read ({error.strerror}): {REINSTALL}") from None
    return lock


def installed(source: Path) -> Path:
    """
    Args:
        source: A file or folder of the running copy's skills directory.

    Returns:
        Its path in ~/.agents/skills, where scripts/install.sh keeps the
        skills. The running copy may be the private one kvb-release-cut
        deletes as soon as audit.py ends, so no path of it is ever handed to
        an agent or the operator.
    """
    return Path.home() / INSTALL / source.relative_to(SKILL.parent)


def acceptor() -> Path:
    """
    Returns:
        The installed security.py, once its folder holds the scripts of the
        running copy byte for byte; Usage when it is missing or differs.
    """
    path = installed(SECURITY)
    try:
        same = scripts(path.parent) == scripts(SECURITY.parent)
    except OSError:
        same = False
    if not same:
        raise Usage(f"{path} is missing or differs from the running copy: {REINSTALL}")
    return path


def scripts(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.glob("*.py")}


@contextlib.contextmanager
def planned(args: argparse.Namespace) -> Iterator[tuple[Path, Path, dict]]:
    """
    Args:
        args: The options prepare and attest share.

    Returns:
        The target's work tree, the output directory, which no other run
        writes to during the block, and the plan, derived from both alone.
    """
    lock = verified_upstream(UPSTREAM)
    verified_upstream(installed(UPSTREAM))
    acceptor()
    root = toplevel(args.repo)
    folder = output_dir(root, args.out)
    with alone(folder):
        with refusing(folder, {"tree": aimed_at(root, args.range)}):
            start, end = resolved_range(root, args.range)
            first, last = pinned(root, start, end)
            plan = {
                "tree": git(root, "rev-parse", f"{last}^{{tree}}").strip(),
                "range": f"{start}..{end}",
                "pinned": [first, last],
                "upstream": lock["commit"],
                "profile": args.profile,
                "budget": args.budget,
                "carry": args.carry,
                "out": str(folder),
                "skill": str(installed(UPSTREAM) / "SKILL.md"),
            }
        with refusing(folder, plan), filling(folder, plan["tree"]) as kept:
            genuine(root, [first, last], kept)
            plan["git"] = agent_git(root)
            plan["files"] = changed(root, first, last)
            if not plan["files"]:
                raise Usage(f"{start}..{end} changes no file")
            plan["deleted"] = deleted(root, first, last)
            plan["carried"] = carried(root, folder, plan)
            plan["sources"] = {run["tree"]: run["sha256"] for run in plan["carried"]}
            report = scanned(root, first, last, lock["medusa"])
            plan["seeds"] = seeds(report, root, first, last, plan["files"])
            plan["medusa"] = bound(report, plan["seeds"])
            put(folder, f"medusa-{plan['tree']}.json", canonical(report))
        yield root, folder, plan


@contextlib.contextmanager
def refusing(folder: Path, plan: dict) -> Iterator[None]:
    """
    Args:
        folder: The output directory.
        plan: The derived plan, or its tree alone, empty when a refused
            range names none.

    Raises:
        The Usage of the block, once accept-<tree>.txt is emptied: a refused
        run leaves no accept command of an earlier one behind.
    """
    try:
        yield
    except Usage:
        if plan["tree"]:
            handed(folder, plan, [])
        raise


def attestation(plan: dict, verdict: str, run: dict) -> dict:
    return {
        "tree": plan["tree"],
        "range": plan["range"],
        "upstream": plan["upstream"],
        "profile": plan["profile"],
        "budget": plan["budget"],
        **carrying(plan),
        "medusa": plan["medusa"],
        **run,
        "verdict": verdict,
    }


def empty_run() -> dict:
    return {
        "invocations": 0,
        "verdicts": dict.fromkeys(VERDICTS, 0),
        "severities": dict.fromkeys(SEVERITIES, 0),
        "coverage": {},
        "sha256": {},
        "accepted": [],
        "tokens": 0,
        "minutes": 0,
    }


def emitted(folder: Path, document: dict) -> int:
    dropped(folder, document["tree"])
    print(json.dumps(document, indent=2, sort_keys=True))
    return 1 if document["verdict"] in STOPS else 0


def written(folder: Path, document: dict) -> int:
    put(folder, f"attestation-{document['tree']}.json", json.dumps(document, indent=2, sort_keys=True))
    return emitted(folder, document)


def supported(root: Path, folder: Path, plan: dict, invocations: int) -> tuple[str, dict, list[str]]:
    """
    Returns:
        The verdict, the counts, digests and `accepted` rows, and the accept
        commands run-<tree> supports, through the gates attest and reuse
        share. A run that does not block stays partial while a unit is
        deferred or a MEDUSA seed it rejected or rated lower waits for the operator: only a
        report that no longer lists the seed, since its row is recorded,
        turns it into a pass.
    """
    funded(plan)
    run = judged(plan, folder)
    staffed(plan, invocations, run.own, run.ledger, run.rooted)
    rows, commands = ([], []) if run.blocked else accepted(root, plan, run.findings)
    unfinished = rows or "deferred" in run.judgement["coverage"]
    verdict = "blocked" if run.blocked else "partial" if unfinished else "pass"
    return verdict, run.judgement | {"accepted": rows}, commands


def stored_request(stored: Path, plan: dict) -> dict | None:
    """
    Returns:
        The attestation at stored when it answers the plan's request, None
        when there is none or it answers another one.
    """
    if not stored.is_file():
        return None
    try:
        document = json.loads(stored.read_text(encoding="utf-8"))
    except ValueError:
        raise Usage(f"{stored} is no attestation: remove it and attest again") from None
    if not isinstance(document, dict) or any(document.get(key) != plan[key] for key in REUSED):
        return None
    return document


def counters(stored: Path, document: dict) -> dict:
    """
    Returns:
        The run counters of the stored attestation; Usage when one is
        missing or no whole number.
    """
    if not all(type(document.get(key)) is int and document[key] >= 0 for key in COUNTERS):
        raise Usage(f"{stored} holds no whole numbers for {', '.join(COUNTERS)}: remove it and attest again")
    return {key: document[key] for key in COUNTERS}


def reused(root: Path, folder: Path, plan: dict) -> dict | None:
    """
    Args:
        root: The target's work tree.
        folder: The output directory.
        plan: The derived plan.

    Returns:
        The stored attestation of the same request, None without one; one
        that is not what attest would write from its counters, run, budget,
        range and MEDUSA report now is refused through the gates attest
        runs, since the audit agents can write the output directory.
        accept-<tree>.txt is emptied first and written again from the run
        only once the attestation holds, so no line added after attest
        survives, not even a refused reuse.
    """
    stored = folder / f"attestation-{plan['tree']}.json"
    document = stored_request(stored, plan)
    if document is None:
        return None
    handed(folder, plan, [])
    run = counters(stored, document)
    if document.get("verdict") == SKIPPED:
        if not exempt(root, plan):
            raise Usage(f"{stored} exempts a range the classifier no longer exempts: remove it and prepare again to plan the full audit")
        expected, commands = attestation(plan, SKIPPED, empty_run()), []
    else:
        verdict, derived, commands = supported(root, folder, plan, run["invocations"])
        expected = attestation(plan, verdict, run | derived)
    if document != expected:
        raise Usage(f"{stored} disagrees with what its run supports: remove it and prepare again")
    handed(folder, plan, commands)
    return document


def exempt(root: Path, plan: dict) -> bool:
    return not unsettled(plan["carried"]) and docs_only(root, plan)


def prepare(args: argparse.Namespace) -> int:
    with planned(args) as (root, folder, plan):
        with refusing(folder, plan):
            document = reused(root, folder, plan)
            if document is not None:
                return emitted(folder, document)
            if exempt(root, plan):
                return written(folder, attestation(plan, SKIPPED, empty_run()))
            funded(plan)
            started(folder, plan)
        text = json.dumps(plan | {"carried": outline(plan["carried"])}, indent=2, sort_keys=True)
        put(folder, f"plan-{plan['tree']}.json", text)
        print(text)
        return 0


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


def accepted(root: Path, plan: dict, findings: list) -> tuple[list[dict], list[str]]:
    """
    Args:
        root: The target's work tree.
        plan: The derived plan holding the MEDUSA seeds.
        findings: The validated findings.

    Returns:
        The seeds a record rejects or rates below MEDUSA, as waived() tells,
        and, per seed, the `security.py accept` command that records it under this run's
        council root; nothing is recorded here. A record of a seed whose trace
        and evidence never name its path and line, or a seed whose sha1
        `security.py accept` would refuse, is refused. The seed of a file
        MEDUSA never reads names no finding to accept, so it gets no row.
    """
    by_print = {seed["fingerprint"]: seed for seed in plan["seeds"]}
    accept = ["env", f"AGENTS_COUNCIL_ROOT={council_root()}", str(acceptor()), "accept", "--repo", str(root)]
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


def handed(folder: Path, plan: dict, commands: list[str]) -> None:
    put(folder, f"accept-{plan['tree']}.txt", "".join(f"{command}\n" for command in commands))


def attest(args: argparse.Namespace) -> int:
    with planned(args) as (root, folder, plan):
        handed(folder, plan, [])
        with refusing(folder, plan):
            verdict, derived, commands = supported(root, folder, plan, args.invocations)
            handed(folder, plan, commands)
            run = {
                "invocations": args.invocations,
                **derived,
                "tokens": args.tokens,
                "minutes": args.minutes,
            }
            code = written(folder, attestation(plan, verdict, run))
        print("".join(f"{command}\n" for command in commands), end="", file=sys.stderr)
        return code


def count(text: str) -> int:
    if not text.isdecimal():
        raise argparse.ArgumentTypeError(f"want a whole number, got {text!r}")
    return int(text)


def options(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="audit.py")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "attest"):
        command = commands.add_parser(name)
        for flag in ("--repo", "--out"):
            command.add_argument(flag, required=True)
        command.add_argument("--budget", type=count, required=True)
        for flag in ("--range", "--carry"):
            command.add_argument(flag)
        command.add_argument("--profile", choices=PROFILES, default="quick")  # nocheck: clean.default-value -- requirement 011 decision 7 makes quick the profile unless --profile names another
        if name == "attest":
            for flag in ("--invocations", "--tokens", "--minutes"):
                command.add_argument(flag, type=count, required=True)
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = options(argv)
    try:
        return prepare(args) if args.command == "prepare" else attest(args)
    except Usage as error:
        print(f"audit.py: {printable(str(error))}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
