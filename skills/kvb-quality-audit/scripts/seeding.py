import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

from scope import OBJECTS, STORE, UNSCANNED, Usage, blob, moved, pointers

from quality import printable
from quality.agent import ledger as shared
from quality.agent.diff import DiffError, isolated_git
from quality.agent.repository import shared_folder
from quality.environment import enclosing_roots, outside, validated_path

SECURITY = Path(__file__).resolve().parents[2] / "kvb-quality-security" / "scripts" / "security.py"
SEED = "medusa:{rule}:{place}"
SEED_KEYS = ("rule", "path", "line", "sha1", "severity")
LISTS = ("findings", "accepted", "not_covered")
LINTERS = "linters"
SCANNER = "medusa"
SCORED = frozenset({0, 1, 3})
UNSCANNED_SEVERITY = "info"
RAW = "* !text !eol !ident !filter !working-tree-encoding\n"
AUTHOR = ("-c", "user.name=audit", "-c", "user.email=audit@localhost")
REASON_CHARS = 200
DEADLINE = "21600"
ESCAPED = re.compile(rb'["\\]|[^ -~]')


def quoted(folder: str) -> str:
    """
    Args:
        folder: The path of an object store.

    Returns:
        Its line of objects/info/alternates, in the C quotes git reads
        there, so a line break in the path starts no second entry.
    """
    escaped = ESCAPED.sub(lambda found: b"\\%03o" % found[0][0], os.fsencode(folder)).decode("ascii")
    return f'"{escaped}"\n'


@contextlib.contextmanager
def range_end(root: Path, start: str, end: str) -> Iterator[tuple[Path, str]]:
    """
    Args:
        root: The target's work tree.
        start: The tree id the range starts from.
        end: The commit id the range ends at.

    Returns:
        A private repository over the store genuine() filled and with root as its origin,
        so what the ledger accepts in root holds in it, checked out at end,
        and a commit in it that holds the tree start, both gone after the
        block: neither an uncommitted edit of root, hidden from git status or
        not, nor a conversion its .gitattributes ask for decides what MEDUSA
        reads.
    """
    with tempfile.TemporaryDirectory(prefix="kvb-audit-") as folder:
        copy = Path(folder) / "range"
        try:
            isolated_git(root, "init", "--quiet", "--template=", f"--object-format={isolated_git(root, 'rev-parse', '--show-object-format').strip()}", str(copy))
            for name, text in (("info/attributes", RAW), ("objects/info/alternates", quoted(OBJECTS[STORE]))):
                (copy / ".git" / name).parent.mkdir(exist_ok=True)
                (copy / ".git" / name).write_text(text, encoding="utf-8")
            isolated_git(copy, "remote", "add", "origin", str(root))
            isolated_git(copy, "checkout", "--quiet", "--detach", end)
            base = isolated_git(copy, *AUTHOR, "commit-tree", "-m", "range start", start).strip()
        except DiffError as error:
            raise Usage(f"the range cannot be checked out for MEDUSA: {error}") from None
        yield copy, base


def searched(root: Path) -> str:
    """
    Returns:
        PATH without the folders inside the repository at root: security.py
        gets the copy range_end() makes and leaves out only those inside it.
    """
    roots = [*enclosing_roots(str(root)), shared_folder(root)]
    return os.pathsep.join(outside(validated_path(os.environ), roots))


def scanned(root: Path, start: str, end: str, pin: dict) -> dict:
    """
    Args:
        root: The target's work tree.
        start: The tree id the range starts from.
        end: The commit id the range ends at.
        pin: The package, version and sha256 of the one medusa that counts,
            as lock.json names it.

    Returns:
        The LISTS of the `security.py --json` report this process takes of
        the range itself, each sorted, and its LINTERS: no report is handed
        in, and the scan cache, which the audit agents can write, is neither
        read nor filled. It takes no program from root, as searched() says.
        MEDUSA has DEADLINE seconds, since a release reads
        every file anew. What security.py says about the medusa and the
        linters it found goes to stderr.

    Raises:
        Usage when the scan gave no complete report or went without one of
        the LINTERS: a clean scan proves nothing about what the missing one
        looks for.
    """
    with range_end(root, start, end) as (copy, base):
        command = [sys.executable, str(SECURITY), "--repo", str(copy), "--base", base, "--json", "--no-cache", "--deadline", DEADLINE, "--package-sha256", pin["sha256"]]
        result = subprocess.run(command, env=os.environ | {"PATH": searched(root)}, capture_output=True, text=True, check=False)
    try:
        report = json.loads(result.stdout)
        if result.returncode not in SCORED:
            raise Usage(f"MEDUSA gave no complete report of the range: {report['problem']} (lock.json names {pin['package']}=={pin['version']})")
        sys.stderr.write("".join(f"{printable(line)}\n" for line in result.stderr.splitlines()))
        missing = [name for name, there in sorted(report[LINTERS].items()) if there is not True]
        if missing:
            raise Usage(f"MEDUSA scanned the range without {', '.join(missing)}: put each on PATH, outside the repository, then run this again")
        return {name: sorted(report[name], key=canonical) for name in LISTS} | {LINTERS: report[LINTERS]}
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Usage(f"security.py exited {result.returncode} without a report: {result.stderr.strip()[-REASON_CHARS:]}") from None


def canonical(document: object) -> str:
    return json.dumps(document, indent=2, sort_keys=True)


def fingerprint(item: dict) -> str:
    place = hashlib.sha256(f"{item['path']}\0{item['line']}\0{item['sha1']}".encode()).hexdigest()
    return SEED.format(rule=item["rule"], place=place)


def seeds(report: dict, root: Path, start: str, end: str, files: list[str]) -> list[dict]:
    """
    Args:
        report: The LISTS of scanned().
        root: The target's work tree.
        start: The tree id the range starts from.
        end: The range's end commit.
        files: The range's changed files.

    Returns:
        One candidate per MEDUSA finding in a changed file and one of the
        rule UNSCANNED per changed file MEDUSA never reads and the range did
        not only move and per changed symbolic link or submodule, with the fingerprint the audit must keep for it; the
        fingerprint binds rule, path, line and line digest, so identical
        lines never share one.
    """
    try:
        kept = {fingerprint(item): {key: item[key] for key in SEED_KEYS} for item in report["findings"] if item["path"] in files}
        for seed in kept.values():
            taken(root, end, seed)
        kept.update((fingerprint(seed), seed) for seed in unread(report["not_covered"], root, start, end, files))
    except (KeyError, TypeError) as error:
        raise Usage(f"the MEDUSA report holds a malformed finding ({type(error).__name__})") from None
    return [{"fingerprint": name, **seed} for name, seed in sorted(kept.items())]


def unread(missed: list[str], root: Path, start: str, end: str, files: list[str]) -> list[dict]:
    """
    Args:
        missed: The files MEDUSA's report names as not covered.
        root: The target's work tree.
        start: The tree id the range starts from.
        end: The range's end commit.
        files: The range's changed files.

    Returns:
        The seed of every file of missed the range changed and did not only
        move, and of every pointers() entry, which MEDUSA names nowhere.
    """
    rewritten = set(files) - moved(root, start, end)
    texts = {name: blob(root, end, name).decode("utf-8", errors="replace") for name in missed if name in rewritten}
    return [unscanned(name, text) for name, text in (texts | pointers(root, start, end)).items()]


def unscanned(name: str, text: str) -> dict:
    return {"rule": UNSCANNED, "path": name, "line": None, "sha1": shared.digest(text), "severity": UNSCANNED_SEVERITY}


def taken(root: Path, end: str, seed: dict) -> None:
    """
    Raises:
        Usage when the seed's sha1 is not that of the line it names at the
        range end, so a finding of another text never seeds this audit.
    """
    try:
        data = blob(root, end, seed["path"])
    except Usage:
        data = b""
    text = data.decode("utf-8", errors="replace")
    problem = shared.refusal(text, seed["path"], seed["line"], seed["sha1"])
    if problem is not None:
        raise Usage(f"the MEDUSA report was not taken at {end}: {problem}")


def bound(report: dict, planned: list[dict]) -> dict:
    """
    Args:
        report: What scanned() returned.
        planned: The plan's seeds.

    Returns:
        What the attestation binds of the report: the sha256 of its
        canonical() text, the seeds it gave, how many of them are files
        MEDUSA never reads, the findings the accepted ledger waived, and the
        scanners that took part, none where the range held no file for them.
    """
    return {
        "sha256": hashlib.sha256(canonical(report).encode()).hexdigest(),
        "seeds": len(planned),
        "not_covered": sum(seed["rule"] == UNSCANNED for seed in planned),
        "accepted": len(report["accepted"]),
        "scanners": sorted([SCANNER, *report[LINTERS]]) if report[LINTERS] else [],
    }
