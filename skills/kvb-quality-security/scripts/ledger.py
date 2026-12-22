#!/usr/bin/env kvb-quality-python
from __future__ import annotations

import argparse
import datetime
import functools
import json
import re
from pathlib import Path

from staging import fail, git

from quality.agent import ledger as shared
from quality.agent import nofollow
from quality.agent.repository import Repository, shallow

SHA1 = re.compile(r"[0-9a-f]{40}")
FILE_MODE = 0o600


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


def flagged(tree: Path, path: str, line: int | None) -> str:
    """Returns:
        the text fingerprint() hashes: the LF line of the file at tree/path,
        or the whole file without a line; empty for an unreadable file or a
        line outside it.
    """
    try:
        text = text_at(tree / path)
    except OSError:
        return ""
    if line is None:
        return text
    lines = shared.split_lf(text)
    return lines[line - 1] if 1 <= line <= len(lines) else ""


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


def recorded(root: Path) -> tuple[list[shared.Entry], list[shared.Entry]]:
    """Args:
        root: The scanned repository's top level.

    Returns:
        the ledger's entries, shared.divided() into those that hold for root
        at HEAD, the history of the scanned working tree, and the others;
        none hold for a repository that cannot be identified. Exit 2 for an
        unreadable ledger or a row without rule, path and sha1.
    """
    try:
        entries = shared.recorded()
        here = shared.identity(str(root), "HEAD")
        return ([], entries) if here is None else shared.divided(entries, here)
    except (ValueError, OSError) as error:
        fail(f"accepted-findings ledger: {error}")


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


def reviewed_context(parser: argparse.ArgumentParser, root: Path, args: argparse.Namespace) -> dict:
    """Returns:
        the context sha1 of --line with the sha1 lists before and after it
        (shared.REACH each, nearest first), empty without --line; a parser
        error when --sha1 is not that line's, or, without --line, when the
        line's text recurs in the file or --sha1 names neither a line nor the
        whole file.
    """
    text = shared.readable(root / args.path)
    problem = shared.refusal(text, args.path, args.line, args.sha1)
    if problem is not None:
        parser.error(problem)
    if args.line is None:
        return {}
    before, after = shared.neighbours(text, args.line)
    return {"context": shared.fingerprint(text, args.line)[1], "before": list(before[: shared.REACH]), "after": list(after[: shared.REACH])}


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


def rows_of(args: argparse.Namespace, root: str, bound: dict, here: Repository) -> list[dict]:
    """Returns:
        one ledger row per --rule, binding bound: the context, before and
        after of reviewed_context(), and here, the one repository checked
        for all of them.
    """
    date = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
    return [
        {
            "id": shared.digest("\t".join([rule, args.path, args.sha1, *bound.get("context", "").split()])), "rule": rule,
            "path": args.path, "sha1": args.sha1, **bound,
            "reason": args.reason, "repo": root, "repo_id": here.roots, "origin": here.origin, "date": date,
        }
        for rule in args.rule
    ]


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


def accept(argv: list[str], listing: Path) -> int:
    """Args:
        argv: the arguments after `accept`.
        listing: the accepted-findings ledger the rows are appended to.

    Returns:
        0 once the rows are recorded; exit 2 for a usage error or a ledger
        record() refuses.
    """
    parser = argparse.ArgumentParser(prog="security.py accept", description="Record a reviewed false positive.")
    for flag in ("--repo", "--path", "--sha1", "--reason"):
        parser.add_argument(flag, required=True)
    parser.add_argument("--rule", action="append", required=True)
    parser.add_argument("--line", type=int)
    args = parser.parse_args(argv)
    if not SHA1.fullmatch(args.sha1):
        parser.error("--sha1 must be 40 lowercase hex digits")
    if not args.reason.strip() or "\n" in args.reason:
        parser.error("--reason must be one non-empty line")
    root = git(Path(args.repo), "rev-parse", "--show-toplevel").removesuffix("\n")
    bound = reviewed_context(parser, Path(root), args)
    here = governed(root)
    try:
        record(listing, rows_of(args, root, bound, here))
    except OSError as error:
        fail(f"accepted-findings ledger {listing}: {error}")
    print(f"accepted {', '.join(args.rule)} {args.path} ({args.sha1[:12]}) in {listing}")
    return 0
