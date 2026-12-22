#!/usr/bin/env kvb-quality-python
"""
Args:
    prepare --repo DIR --out DIR --budget N --medusa FILE [--range A..B] [--profile NAME]:
        verifies the vendored upstream against lock.json, resolves the range
        (newest vX.Y.Z tag on the first-parent line of HEAD whose signature
        `git verify-tag` accepts, to HEAD, by default), then prints the
        stored attestation of the same request once its run supports it,
        its `accepted` rows and run counters included, and writes
        <out>/accept-<tree>.txt again from that run, writes a
        `skipped: docs-only` attestation, or creates <out>/run-<tree> bound
        to the request and writes the audit plan <out>/plan-<tree>.json with
        the MEDUSA seeds of the changed files. FILE is the
        `security.py --json` report of the range, lies outside DIR and the
        work tree, and every seed's sha1 must name its line at the range
        end; DIR must be yours, writable by no one else, reached through no
        symbolic link and under directories no other user can change.
    attest --repo DIR --out DIR --budget N --medusa FILE [--range A..B] [--profile NAME] --invocations N --tokens N --minutes N:
        derives the plan again from the same options (the plan file in DIR is
        the agents' copy and never read back), reads <out>/run-<tree> only
        when it is no link and carries the binding prepare wrote, validates
        its findings.json and coverage-ledger.json with the upstream
        validators, refuses an audit that left a seed, a candidate
        or a unit unfinished or a seed whose sha1 `security.py accept`
        would refuse, lists every rejected MEDUSA seed of a non-blocked
        audit under `accepted`, records none itself, prints each seed's
        `security.py accept` command, its reason stripped of control and
        format characters, under this run's council root on stderr and in
        <out>/accept-<tree>.txt for the operator, which a refused run leaves
        empty, and writes <out>/attestation-<tree>.json.

Output:
    The plan or attestation as JSON on stdout.

Exit codes:
    0 plan written, pass or skipped; 1 blocked; 2 usage, lock, range,
    budget, ownership, binding, validation, unfinished-audit or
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

from docscope import docs_only
from rundir import SEVERITIES, VERDICTS, judged, started
from scope import (
    Usage,
    blob,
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

from quality import printable
from quality.agent import ledger as shared
from quality.agent.state import root as council_root

SKILL = Path(__file__).resolve().parents[1]
UPSTREAM = SKILL / "upstream"
LOCK = SKILL / "lock.json"
ACCEPT = SKILL.parent / "kvb-quality-security" / "scripts" / "security.py"
PROFILES = ("quick", "standard", "deep")
SKIPPED = "skipped: docs-only"
SEED = "medusa:{rule}:{place}"
REUSED = ("tree", "range", "upstream", "profile", "budget")
COUNTERS = ("invocations", "tokens", "minutes")
REASON_CHARS = 200
CONTROL = frozenset({"Cc", "Cf"})


def verified_upstream() -> dict:
    """
    Returns:
        lock.json, once every vendored file matches its sha256 and the
        upstream directory holds no other file.
    """
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    digests = {item["name"]: item["sha256"] for item in lock["files"]}
    present = sorted(path.name for path in UPSTREAM.iterdir())
    if present != sorted(digests):
        raise Usage(f"{UPSTREAM} holds {present}, lock.json names {sorted(digests)}")
    for name, digest in digests.items():
        if hashlib.sha256((UPSTREAM / name).read_bytes()).hexdigest() != digest:
            raise Usage(f"{UPSTREAM / name} differs from lock.json")
    return lock


def fingerprint(item: dict) -> str:
    place = hashlib.sha256(f"{item['path']}\0{item['line']}\0{item['sha1']}".encode()).hexdigest()
    return SEED.format(rule=item["rule"], place=place)


def seeds(report: Path, root: Path, end: str, files: list[str]) -> list[dict]:
    """
    Args:
        report: The `security.py --json` report of the range.
        root: The target's work tree.
        end: The range's end commit.
        files: The range's changed files.

    Returns:
        One candidate per MEDUSA finding in a changed file, with the
        fingerprint the audit must keep for it; the fingerprint binds rule,
        path, line and line digest, so identical lines never share one.
    """
    try:
        findings = json.loads(report.read_text(encoding="utf-8"))["findings"]
        kept = {
            fingerprint(item): {key: item[key] for key in ("rule", "path", "line", "sha1", "severity")}
            for item in findings
            if item["path"] in files
        }
        for seed in kept.values():
            taken(report, root, end, seed)
        return [{"fingerprint": name, **seed} for name, seed in sorted(kept.items())]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Usage(f"--medusa {report} is no security.py --json report ({type(error).__name__})") from None


def taken(report: Path, root: Path, end: str, seed: dict) -> None:
    """
    Raises:
        Usage when the seed's sha1 is not that of the line it names at the
        range end: the report carries no repository, base or commit, so its
        line digests are what binds it to the audited tree, and a report of
        another repository, range or checkout never seeds this audit.
    """
    try:
        data = blob(root, end, seed["path"])
    except Usage:
        data = b""
    text = data.decode("utf-8", errors="replace")
    problem = shared.refusal(text, seed["path"], seed["line"], seed["sha1"])
    if problem is not None:
        raise Usage(f"--medusa {report} was not taken at {end}: {problem}")


def planned(args: argparse.Namespace) -> tuple[Path, Path, dict]:
    """
    Args:
        args: The options prepare and attest share.

    Returns:
        The target's work tree, the output directory and the plan, derived
        from the repository and the options alone.
    """
    lock = verified_upstream()
    root = toplevel(args.repo)
    folder = output_dir(root, args.out)
    report = Path(args.medusa).resolve()
    start, end = resolved_range(root, args.range)
    first, last = pinned(root, start, end)
    plan = {
        "tree": git(root, "rev-parse", f"{last}^{{tree}}").strip(),
        "range": f"{start}..{end}",
        "upstream": lock["commit"],
        "profile": args.profile,
        "budget": args.budget,
        "out": str(folder),
        "skill": str(UPSTREAM / "SKILL.md"),
    }
    with refusing(folder, plan):
        for place, name in ((folder, "--out"), (root, "the work tree of --repo")):
            if report.is_relative_to(place):
                raise Usage(f"--medusa {report} lies in {name}, which the audit agents write")
        plan["files"] = changed(root, first, last)
        if not plan["files"]:
            raise Usage(f"{start}..{end} changes no file")
        plan["deleted"] = deleted(root, first, last)
        plan["seeds"] = seeds(report, root, last, plan["files"])
    return root, folder, plan


@contextlib.contextmanager
def refusing(folder: Path, plan: dict) -> Iterator[None]:
    """
    Args:
        folder: The output directory.
        plan: The derived plan, its tree known.

    Raises:
        The Usage of the block, once accept-<tree>.txt is emptied: a refused
        reuse or attest leaves no accept command of an earlier run behind.
    """
    try:
        yield
    except Usage:
        handed(folder, plan, [])
        raise


def attestation(plan: dict, verdict: str, run: dict) -> dict:
    return {
        "tree": plan["tree"],
        "range": plan["range"],
        "upstream": plan["upstream"],
        "profile": plan["profile"],
        "budget": plan["budget"],
        **run,
        "verdict": verdict,
    }


def empty_run() -> dict:
    return {
        "invocations": 0,
        "verdicts": dict.fromkeys(VERDICTS, 0),
        "severities": dict.fromkeys(SEVERITIES, 0),
        "coverage": {},
        "accepted": [],
        "tokens": 0,
        "minutes": 0,
    }


def emitted(document: dict) -> int:
    print(json.dumps(document, indent=2, sort_keys=True))
    return 1 if document["verdict"] == "blocked" else 0


def written(folder: Path, document: dict) -> int:
    put(folder, f"attestation-{document['tree']}.json", json.dumps(document, indent=2, sort_keys=True))
    return emitted(document)


def within(invocations: int, budget: int) -> None:
    if invocations > budget:
        raise Usage(f"{invocations} agent invocations exceed the budget of {budget}")


def supported(root: Path, folder: Path, plan: dict) -> tuple[str, dict, list[str]]:
    """
    Returns:
        The verdict, the counts and `accepted` rows, and the accept commands
        run-<tree> supports, through the gates attest and reuse share.
    """
    findings, judgement, blocked = judged(plan, folder)
    rows, commands = offered(root, plan, findings, blocked)
    return ("blocked" if blocked else "pass"), judgement | {"accepted": rows}, commands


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


def counters(stored: Path, document: dict, plan: dict) -> None:
    """
    Raises:
        Usage when the stored attestation holds another set of keys than
        attest writes, a run counter that is no whole number, or more agent
        invocations than the budget, which attest refuses as well.
    """
    if set(document) != set(attestation(plan, SKIPPED, empty_run())):
        raise Usage(f"{stored} disagrees with what its run supports: remove it and attest again")
    if not all(type(document[key]) is int and document[key] >= 0 for key in COUNTERS):
        raise Usage(f"{stored} holds no whole numbers for {', '.join(COUNTERS)}: remove it and attest again")
    within(document["invocations"], plan["budget"])


def reused(root: Path, folder: Path, plan: dict) -> dict | None:
    """
    Args:
        root: The target's work tree.
        folder: The output directory.
        plan: The derived plan.

    Returns:
        The stored attestation of the same request, None without one; a
        stored verdict, count, counter or `accepted` row its run, budget or
        range no longer supports is refused through the gates attest runs,
        since the audit agents can write the output directory.
        accept-<tree>.txt is emptied first and written again from the run
        only once the attestation holds, so no line added after attest
        survives, not even a refused reuse.
    """
    stored = folder / f"attestation-{plan['tree']}.json"
    document = stored_request(stored, plan)
    if document is None:
        return None
    handed(folder, plan, [])
    counters(stored, document, plan)
    if document["verdict"] == SKIPPED:
        if not docs_only(root, plan):
            raise Usage(f"{stored} exempts a range the classifier no longer exempts: remove it and prepare again to plan the full audit")
        expected, derived, commands = SKIPPED, {"accepted": []}, []
    else:
        expected, derived, commands = supported(root, folder, plan)
    if document["verdict"] != expected or any(document[key] != value for key, value in derived.items()):
        raise Usage(f"{stored} disagrees with what its run supports: remove it and attest again")
    handed(folder, plan, commands)
    return document


def prepare(args: argparse.Namespace) -> int:
    root, folder, plan = planned(args)
    with refusing(folder, plan):
        document = reused(root, folder, plan)
    if document is not None:
        return emitted(document)
    if docs_only(root, plan):
        return written(folder, attestation(plan, SKIPPED, empty_run()))
    started(folder, plan)
    put(folder, f"plan-{plan['tree']}.json", json.dumps(plan, indent=2, sort_keys=True))
    print(json.dumps(plan, indent=2, sort_keys=True))
    return 0


def traced(item: dict, seed: dict) -> bool:
    places = [*item.get("trace", []), *item.get("evidence", [])]
    return any(place.get("file") == seed["path"] and seed["line"] in (None, place.get("line")) for place in places)


def accepted(root: Path, plan: dict, findings: list) -> tuple[list[dict], list[str]]:
    """
    Args:
        root: The target's work tree.
        plan: The derived plan holding the MEDUSA seeds.
        findings: The validated findings.

    Returns:
        The seeds a rejected verdict refuted and, per seed, the
        `security.py accept` command that records it under this run's
        council root; nothing is recorded here. A rejection whose trace and
        evidence never name the seed's path and line, or a seed whose sha1
        `security.py accept` would refuse, is refused.
    """
    by_print = {seed["fingerprint"]: seed for seed in plan["seeds"]}
    council = f"AGENTS_COUNCIL_ROOT={council_root()}"
    rows, commands = [], []
    for item in findings:
        seed = by_print.get(item["fingerprint"])
        if item["verdict"] != "rejected" or seed is None:
            continue
        if not traced(item, seed):
            raise Usage(f"rejected {seed['fingerprint']} never names {seed['path']}:{seed['line']} in its trace or evidence")
        problem = shared.refusal(shared.readable(root / seed["path"]), seed["path"], seed["line"], seed["sha1"])
        if problem is not None:
            raise Usage(f"security.py accept would refuse {seed['fingerprint']}: {problem}")
        reason = plain(item["reason"])[:REASON_CHARS]
        flags = ["--rule", seed["rule"], "--path", seed["path"], "--sha1", seed["sha1"], "--reason", printable(f"audit: {reason}")]
        if seed["line"] is not None:
            flags += ["--line", str(seed["line"])]
        commands.append(" ".join(map(shell_word, ["env", council, str(ACCEPT), "accept", "--repo", str(root), *flags])))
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


def offered(root: Path, plan: dict, findings: list, blocked: bool) -> tuple[list[dict], list[str]]:
    return ([], []) if blocked else accepted(root, plan, findings)


def handed(folder: Path, plan: dict, commands: list[str]) -> None:
    put(folder, f"accept-{plan['tree']}.txt", "".join(f"{command}\n" for command in commands))


def attest(args: argparse.Namespace) -> int:
    root, folder, plan = planned(args)
    handed(folder, plan, [])
    with refusing(folder, plan):
        within(args.invocations, plan["budget"])
        verdict, derived, commands = supported(root, folder, plan)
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
        for flag in ("--repo", "--out", "--medusa"):
            command.add_argument(flag, required=True)
        command.add_argument("--budget", type=count, required=True)
        command.add_argument("--range")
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
