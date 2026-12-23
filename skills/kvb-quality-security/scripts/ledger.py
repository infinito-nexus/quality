#!/usr/bin/env kvb-quality-python
from __future__ import annotations

import argparse
import datetime
import functools
import json
import re
from pathlib import Path
from typing import NamedTuple

from staging import fail, git

from quality import printable
from quality.agent import ledger as shared
from quality.agent import nofollow
from quality.agent.repository import Repository, shallow

SHA1 = re.compile(r"[0-9a-f]{40}")
FILE_MODE = 0o600
DATA = (".json", ".jsonl", ".csv", ".yaml", ".yml", ".toml")
KINDS = {"rule": str | None, "path": str, "line": int | None, "sha1": str | None, "description": str | None}


class Hit(NamedTuple):
    """
    Attributes:
        rule: the scanner's rule.
        path: the repository path it hit.
        line: the LF line, None for the whole file.
        sha1: the sha1 of that line's text or of the file.
        description: what the scan says the rule looks for, None when no
            scan is at hand.
    """

    rule: str | None
    path: str
    line: int | None
    sha1: str | None
    description: str | None


@functools.cache
def text_at(path: Path) -> str:
    """
    Args:
        path: A file of the scan tree.

    Returns:
        shared.text_of(path), read once per path and run.

    Raises:
        OSError: path cannot be read.
    """
    return shared.text_of(path)


def fingerprint(tree: Path, path: str, line: int | None) -> tuple[str | None, str | None]:
    """Returns:
        shared.fingerprint() of the LF lines of the file at tree/path, the
        lines MEDUSA numbers; (None, None) for an unreadable file.
    """
    try:
        text = text_at(tree / path)
    except OSError:
        return None, None
    return shared.fingerprint(text, line)


def line_at(tree: Path, path: str, line: int | None) -> str | None:
    """Returns:
        that LF line of the file at tree/path, None without a line, for one
        outside the file and for an unreadable file.
    """
    try:
        lines = shared.split_lf(text_at(tree / path))
    except OSError:
        return None
    return lines[line - 1] if line is not None and 1 <= line <= len(lines) else None


def flagged(tree: Path, path: str, line: int | None) -> str:
    """Returns:
        what a scanner may quote in its message for line of the file at
        tree/path: that LF line, or the whole file without a line, for one
        outside the file and for a DATA file, whose scanners name keys above
        the line; empty for an unreadable file.
    """
    alone = None if path.lower().endswith(DATA) else line_at(tree, path, line)
    if alone is not None:
        return alone
    try:
        return text_at(tree / path)
    except OSError:
        return ""


def neighbours(tree: Path, path: str, line: int | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Returns:
        shared.neighbours() of the LF lines of the file at tree/path, two
        empty tuples for an unreadable file.
    """
    try:
        text = text_at(tree / path)
    except OSError:
        return (), ()
    return shared.neighbours(text, line)


def listed() -> list[shared.Entry]:
    """Returns:
        shared.recorded(); exit 2 for an unreadable ledger or a row without
        rule, path and sha1.
    """
    try:
        return shared.recorded()
    except (ValueError, OSError) as error:
        fail(f"accepted-findings ledger: {error}")


def judgements(root: Path) -> tuple[str | None, list[shared.Entry], list[shared.Entry]]:
    """Args:
        root: The scanned repository's top level.

    Returns:
        shared.subject() of the repository at root at HEAD, the history of
        the scanned working tree, and the listed() entries, shared.divided()
        into those that hold for it and the others; None and no entry of its
        own for one that cannot be identified.
    """
    entries = listed()
    here = shared.identity(str(root), "HEAD")
    return (None, [], entries) if here is None else (shared.subject(here), *shared.divided(entries, here))


def separated(every: list[dict], reviewed: set[shared.Key]) -> tuple[list[dict], list[dict]]:
    """Returns:
        the findings that count and the ones shared.accepted() lets pass.
    """
    flags = shared.accepted(
        [(f["rule"], f["path"], f["sha1"], f["context"], tuple(f["before"]), tuple(f["after"])) for f in every], reviewed
    )
    return [f for f, flag in zip(every, flags, strict=True) if not flag], [
        f for f, flag in zip(every, flags, strict=True) if flag
    ]


def reviewed_context(parser: argparse.ArgumentParser, root: Path, hit: Hit) -> dict:
    """Returns:
        the context sha1 of the hit's line with the sha1 lists before and
        after it (shared.REACH each, nearest first), empty without a line; a
        parser error when its sha1 is not that line's, or, without a line,
        when the line's text recurs in the file or the sha1 names neither a
        line nor the whole file.
    """
    text = shared.readable(root / hit.path)
    problem = shared.refusal(text, hit.path, hit.line, hit.sha1)
    if problem is not None:
        parser.error(printable(problem))
    if hit.line is None:
        return {}
    before, after = shared.neighbours(text, hit.line)
    return {"context": shared.fingerprint(text, hit.line)[1], "before": list(before[: shared.REACH]), "after": list(after[: shared.REACH])}


def governed(root: str) -> Repository:
    """Args:
        root: The top level of a work tree.

    Returns:
        shared.identity() of its HEAD; exit 2 for a repository without a
        commit and for a shallow clone, whose root commits change once it is
        deepened.
    """
    here = shared.identity(root, "HEAD")
    if here is None:
        fail(f"cannot identify the repository at {root}: it has no commit or a malformed origin")
    if shallow(Path(root)):
        fail(f"{root} is a shallow clone, whose root commits change once it is deepened: run git fetch --unshallow first")
    return here


def scanned(path: Path) -> tuple[list[Hit], object]:
    """
    Returns:
        The open hits of the report at path and the subject() it names.

    Raises:
        OSError: path cannot be read.
        ValueError: path holds no JSON.
        KeyError: a field of the report or of a hit is missing.
        TypeError: one has another type than a scan gives it.
    """
    report = json.loads(path.read_text(encoding="utf-8"))
    hits = [Hit(*(f[field] for field in KINDS)) for f in report["findings"]]
    if not all(isinstance(value, kind) for hit in hits for value, kind in zip(hit, KINDS.values(), strict=True)):
        raise TypeError(path)
    return hits, report["repository"]


def picked(parser: argparse.ArgumentParser, args: argparse.Namespace, here: Repository) -> list[Hit]:
    """Returns:
        the open hits of the report --scan with one of --rule and one of
        --sha1, a path and line once per rule; a parser error for a file that
        is no report of this repository and for a rule or a sha1 without such
        a hit.
    """
    try:
        hits, repository = scanned(Path(args.scan))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(f"--scan {args.scan} is no JSON report of a scan ({type(error).__name__}): run the scan again with --open and save its output")
    if repository != shared.subject(here):
        parser.error(f"--scan {args.scan} was not taken in this repository: run the scan again here")
    chosen = list({hit[:3]: hit for hit in hits if hit.rule in args.rule and hit.sha1 in args.sha1}.values())
    idle = {*args.rule, *args.sha1} - {name for hit in chosen for name in (hit.rule, hit.sha1)}
    if idle:
        parser.error(f"--scan {args.scan} holds no open hit to accept for {', '.join(sorted(idle))}: use the rule and sha1 values of its findings")
    return chosen


def named(parser: argparse.ArgumentParser, args: argparse.Namespace) -> list[Hit]:
    """Returns:
        one hit per --rule at --path and --line; a parser error without a
        --path and for more than one --sha1.
    """
    if args.path is None:
        parser.error("--path is missing: use it with --sha1, or pass the scan's report with --scan")
    if len(args.sha1) > 1:
        parser.error("--path takes one --sha1: use --scan for several lines")
    return [Hit(rule, args.path, args.line, args.sha1[0], None) for rule in args.rule]


def row_of(hit: Hit, bound: dict, reason: str, root: str, here: Repository) -> dict:
    """Returns:
        the hit's ledger row, binding bound: the context, before and after of
        reviewed_context(), and here, the repository checked for it.
    """
    return {
        "id": shared.digest("\t".join([hit.rule, hit.path, hit.sha1, *bound.get("context", "").split()])), "rule": hit.rule,
        "path": hit.path, "sha1": hit.sha1, **bound, **({"description": hit.description} if hit.description else {}),
        "reason": reason, "repo": root, "repo_id": here.roots, "origin": here.origin,
        "date": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
    }


def record(listing: Path, rows: list[dict]) -> None:
    """
    Args:
        listing: the ledger in the council root, made with mode FILE_MODE; a
            linked root, a link, a dangling link or a non-regular file there
            raises OSError and nothing is written.
        rows: the rows to append, one JSON line each, in one write under an
            exclusive flock on the ledger, so concurrent accepts never
            interleave.
    """
    listing.parent.mkdir(mode=nofollow.DIRECTORY_MODE, parents=True, exist_ok=True)
    with nofollow.locked(listing.parent, listing, FILE_MODE, None):
        nofollow.append(listing.parent, listing, "".join(json.dumps(row) + "\n" for row in rows), FILE_MODE)


def options(argv: list[str]) -> tuple[argparse.ArgumentParser, argparse.Namespace]:
    parser = argparse.ArgumentParser(prog="security.py accept", description="Record reviewed false positives.")
    for flag in ("--repo", "--reason"):
        parser.add_argument(flag, required=True)
    for flag in ("--rule", "--sha1"):
        parser.add_argument(flag, action="append", required=True)
    parser.add_argument("--line", type=int)
    parser.add_argument("--path")
    parser.add_argument("--scan")
    args = parser.parse_args(argv)
    if not all(SHA1.fullmatch(sha1) for sha1 in args.sha1):
        parser.error("--sha1 must be 40 lowercase hex digits")
    if not args.reason.strip() or "\n" in args.reason:
        parser.error("--reason must be one non-empty line")
    if args.scan is not None and (args.path, args.line) != (None, None):
        parser.error("--scan names each path and line itself: remove --path and --line")
    return parser, args


def accept(argv: list[str], listing: Path) -> int:
    """Args:
        argv: the arguments after `accept`.
        listing: the accepted-findings ledger the rows are appended to.

    Returns:
        0 once every row is recorded; exit 2, and none is, for a usage error,
        a hit reviewed_context() refuses or a ledger record() refuses.
    """
    parser, args = options(argv)
    root = git(Path(args.repo), "rev-parse", "--show-toplevel").removesuffix("\n")
    here = governed(root)
    hits = named(parser, args) if args.scan is None else picked(parser, args, here)
    rows = [row_of(hit, reviewed_context(parser, Path(root), hit), args.reason, root, here) for hit in hits]
    try:
        record(listing, rows)
    except OSError as error:
        fail(f"accepted-findings ledger {listing}: {error}")
    if args.scan is None:
        print(printable(f"accepted {', '.join(args.rule)} {args.path} ({args.sha1[0][:12]}) in {listing}"))
    else:
        places = [printable(f"{hit.rule} {hit.path}:{'file' if hit.line is None else hit.line}") for hit in hits]
        print(f"accepted {len(hits)} in {listing}", *places, sep="\n- ")
    return 0
