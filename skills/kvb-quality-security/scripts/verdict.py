#!/usr/bin/env kvb-quality-python
from __future__ import annotations

import functools
import json
import re
from pathlib import Path
from typing import NamedTuple

from bare import misread
from launch import TIMED
from ledger import fingerprint, flagged, line_at, neighbours, text_at
from memory import MARK, NEW, UNKNOWN, fresh, lines
from staging import located
from words import definitions, described, texts

from quality import printable
from quality.agent.ledger import digest

WEIGHTS = {"critical": 50, "high": 25, "medium": 10, "low": 2, "info": 0}
RANK = list(WEIGHTS)
SAFE = 100
AROUND = ("context", "before", "after")
MISREAD = "misread"
GRAVE = ("critical", "high")
SHOWN = 5
COUNTS = ("files_scanned", "lines_scanned")
FAULT = re.compile(rf"{TIMED.pattern}|could not be read and were skipped")
SKIP = re.compile(r"Skipped .+ exceeds .+ limit")
BLOCK_VALUED = {"MEDUSA-INFRA-SCAN-004": re.compile(r"^(?P<indent>[ \t]*(?:-[ \t]+)?)[^\s:#]*password:[ \t]*$", re.IGNORECASE)}
BLOCK_ENTRY = re.compile(r"""[ \t]*(?:-(?:[ \t]|$)|(?:"(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|(?:[^\s#'"\[\]{},&*!|>%@`?:-]|[?:-]\S)[^#]*?):(?:[ \t]|$))""")
UNFOLLOWED = "SC1091"
NAME = re.compile(r"[A-Za-z][\w./-]{0,63}", re.ASCII)
YAML_SUFFIXES = (".yml", ".yaml")
YAML_SPACE = " \t"
YAML11_BREAK = re.compile(r"[\r\x85\u2028\u2029]")


class Unreadable(Exception):
    pass


class Uncovered(Exception):
    pass


class Result(NamedTuple):
    """
    Attributes:
        scanned: the count of files medusa scanned.
        found: the findings that count.
        passed: the findings the accepted-findings ledger accepts.
        missed: the repository paths of the changed files that could not be
            read or that medusa never takes up.
        unfollowed: the changed links, submodules and nested repositories.
        subject: what accept knows the scanned repository by, None for one
            that cannot be identified.
        other_words: the misread() findings, which never count.
        linters: as sweep.Scanned has them.
    """

    scanned: int
    found: list
    passed: list
    missed: list
    unfollowed: list
    subject: str | None
    other_words: list
    linters: dict


def plural(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def shown(items: list[str]) -> str:
    return ", ".join(items[:SHOWN]) + (f", +{len(items) - SHOWN} more" if len(items) > SHOWN else "")


def report(reports: Path) -> tuple[str, list, dict]:
    """Returns:
        the name of medusa's newest report in reports, its `findings` list and
        its `scan_summary`; Unreadable when it lacks one of them.
    """
    files = sorted(reports.glob("medusa-scan-*.json")) if reports.is_dir() else []
    if not files:
        raise Unreadable(f"no medusa-scan-*.json in {reports}")
    name = files[-1].name
    try:
        loaded = json.loads(files[-1].read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Unreadable(f"{name}: {error}") from None
    entries = loaded.get("findings") if isinstance(loaded, dict) else None
    if not isinstance(entries, list):
        raise Unreadable(f"{name} holds no findings list")
    summary = loaded.get("scan_summary")
    if not isinstance(summary, dict) or any(type(summary.get(k)) is not int for k in COUNTS):
        raise Unreadable(f"{name} holds no files_scanned and lines_scanned counts")
    return name, entries, summary


def finding(entry: object, tree: Path, names: dict[str, str], known: dict[str, list[dict]]) -> dict | None:
    """Returns:
        one entry of medusa's findings at its repository path, described()
        by known, the definitions() of medusa's rule files, and marked
        MISREAD by them unless it is GRAVE; None for one without a known
        severity.
    """
    severity = str(entry.get("severity", "")).lower() if isinstance(entry, dict) else ""
    if severity not in WEIGHTS:
        return None
    named = entry.get("file")
    scratch = located(str(named) if named else UNKNOWN, tree)
    line = entry.get("line") if isinstance(entry.get("line"), int) and line_at(tree, scratch, entry["line"]) is not None else None
    quoted = flagged(tree, scratch, line)
    sha1, context = fingerprint(tree, scratch, line)
    before, after = neighbours(tree, scratch, line)
    defined = known.get(ruled(entry), [])
    return {
        "severity": severity,
        "rule": titled(entry, quoted, line, tree),
        "path": names.get(scratch, scratch),  # nocheck: clean.default-value -- a finding outside the copied files, as one without a file, keeps the path medusa named
        "line": line,
        "sha1": sha1,
        "context": context,
        "before": list(before),
        "after": list(after),
        "description": described(entry.get("issue"), texts(defined), quoted),
        MISREAD: severity not in GRAVE and misread(defined, line_at(tree, scratch, line)),
    }


def parted(every: list[dict]) -> tuple[list[dict], list[dict]]:
    """Returns:
        the findings that may count and those marked MISREAD, both without
        that mark.
    """
    bare = [({key: value for key, value in f.items() if key != MISREAD}, f[MISREAD]) for f in every]
    return [f for f, mark in bare if not mark], [f for f, mark in bare if mark]


def ruled(entry: object) -> str | None:
    rule = entry.get("rule_id") if isinstance(entry, dict) else None
    return rule if isinstance(rule, str) else None


def told_apart(entry: dict, line: int | None, tree: Path) -> str:
    """
    Args:
        entry: An entry of medusa's findings without a rule or on a line
            the file does not have.
        line: Its line, None for one the file does not have.
        tree: The scan tree.

    Returns:
        A digest of what tells it from the other hits on the same text:
        severity, code, message without the temporary folder of the scan,
        and the line it claims where the file does not have it.
    """
    said = str(entry.get("issue")).replace(str(entry.get("file")), "").replace(str(tree.parent), "").replace(tree.parent.name, "")
    return digest(json.dumps([entry.get("severity"), entry.get("code"), said, entry.get("line") if line is None else None]))


def titled(entry: dict, source: str, line: int | None, tree: Path) -> str | None:
    """
    Args:
        entry: An entry of medusa's findings.
        source: What it may have quoted, the text of flagged().
        line: As told_apart() has it.
        tree: The scan tree.

    Returns:
        The rule accept knows the finding by: ruled(), and after MARK
        told_apart() where the finding claims a line the file does not have,
        so that it never rides on an accepted finding of the whole file.
        Without a rule, for a linter medusa only runs, the scanner's name,
        after a colon the linter's own rule unless source holds it, and after
        MARK told_apart(), so that accepting one hit passes none that says
        something else; None without either.
    """
    rule = ruled(entry)
    if rule is not None:
        return rule if line is not None or entry.get("line") is None else f"{rule}{MARK}{told_apart(entry, line, tree)}"
    scanner, code = (name if isinstance(name, str) and NAME.fullmatch(name) else None for name in (entry.get("scanner"), entry.get("code")))
    if scanner is None:
        return None
    title = scanner if code is None or code in source else f"{scanner}:{code}"
    return f"{title}{MARK}{told_apart(entry, line, tree)}"


@functools.cache
def yaml_lines(name: str, tree: Path) -> tuple[str, ...]:
    """Returns:
        the LF lines of the copied YAML file name without the CR that ends a
        CRLF line, none for another or an unreadable file and for one outside
        tree.
    """
    scratch = located(name, tree)
    if not name.lower().endswith(YAML_SUFFIXES) or Path(scratch).is_absolute():
        return ()
    try:
        return tuple(line.removesuffix("\r") for line in text_at(tree / scratch).split("\n"))
    except OSError:
        return ()


def opens_block(lines: tuple[str, ...], line: int, key: re.Pattern) -> bool:
    """Returns:
        True when line, counted from 1, is a key matching key whose value is
        the more indented mapping or list below it. A plain or quoted scalar
        on the next line is no block, and neither is anything when a YAML 1.1
        line break (CR inside a line, NEL, LS, PS) stands between the key and that entry: a
        YAML 1.1 loader ends a comment there and may read another key.
    """
    head = key.match(lines[line - 1]) if 0 < line <= len(lines) else None
    if head is None:
        return False
    below = next((index for index in range(line, len(lines)) if lines[index].strip(YAML_SPACE) and not lines[index].lstrip(YAML_SPACE).startswith("#")), None)
    if below is None or BLOCK_ENTRY.match(lines[below]) is None:
        return False
    if any(YAML11_BREAK.search(text) for text in lines[line : below + 1]):
        return False
    first = lines[below]
    return len(first) - len(first.lstrip(YAML_SPACE)) > len(head["indent"])


def block_valued(entry: object, tree: Path) -> bool:
    """Returns:
        True for a finding of a BLOCK_VALUED rule on a YAML key that opens a
        block: medusa's empty-password pattern ends at the line end, so it
        also hits such a key.
    """
    key = BLOCK_VALUED.get(ruled(entry))
    line = entry.get("line") if key else None
    return isinstance(line, int) and opens_block(yaml_lines(str(entry.get("file") or ""), tree), line, key)


def order(entry: dict) -> tuple[int, str, int]:
    return RANK.index(entry["severity"]), entry["path"], entry["line"] if entry["line"] is not None else 0


def findings(reports: Path, tree: Path, names: dict[str, str], folder: Path) -> tuple[list[dict], dict]:
    """Returns:
        the findings of medusa's report at their repository paths, by
        severity, path and line, described by the rule files in medusa's
        package folder, without the block_valued ones and those of
        UNFOLLOWED, which shellcheck prints for every sourced file unless it
        runs with -x, as medusa never does, and its `scan_summary`.
    """
    name, entries, summary = report(reports)
    counted = [entry for entry in entries if ruled(entry) != UNFOLLOWED and not block_valued(entry, tree)]
    known = definitions(folder, {ruled(entry) for entry in counted} - {None})
    found = [finding(entry, tree, names, known) for entry in counted]
    if None in found:
        raise Unreadable(f"{name}: a finding without a known severity")
    return sorted(found, key=order), summary


def uncovered(said: list[str], summary: dict, sizes: dict[str, tuple[int, int, int]]) -> str | None:
    """Returns:
        why medusa never covers the scanned files: its SKIP line, or the count
        it took up when it is not every scanned one, else None.
    """
    for line in said:
        if SKIP.search(line):
            return line
    if summary["files_scanned"] != len(sizes):
        return f"medusa took up {summary['files_scanned']} of {plural(len(sizes), 'file')} its rules take up"
    return None


def cut(code: int, said: list[str], summary: dict, sizes: dict[str, tuple[int, int, int]]) -> str | None:
    """Returns:
        why this run fell short: a non-zero exit, its FAULT line or fewer
        `lines_scanned` than the scanned files hold, else None.
    """
    if code:
        return f"medusa exit {code}"
    for line in said:
        if FAULT.search(line):
            return line
    expected = sum(counted for _, counted, _ in sizes.values())
    if summary["lines_scanned"] != expected:
        return f"medusa counted {summary['lines_scanned']} of {expected} lines"
    return None


def tally(found: list[dict]) -> tuple[dict[str, int], int]:
    """Returns:
        the count of found per severity and the security value: SAFE less
        each finding's weight, at least 0.
    """
    counts = {severity: sum(f["severity"] == severity for f in found) for severity in WEIGHTS}
    return counts, max(0, SAFE - sum(WEIGHTS[s] * n for s, n in counts.items()))


def document(result: Result) -> dict:
    counts, value = tally(result.found)
    return {
        "security": value, "files": result.scanned, **counts, "findings": result.found, "accepted": result.passed,
        "not_covered": result.missed, "not_followed": result.unfollowed, "repository": result.subject, "other_words": result.other_words,
        "linters": result.linters,
    }


def opened(result: Result) -> dict:
    """Returns:
        document() with the number of accepted findings, of files not
        covered, of paths not followed and of other_words in place of their
        lists, without the linters, and each finding without the hashes around its line, which
        accept takes from the file itself.
    """
    full = document(result)
    del full["linters"]
    numbers = {f"{name}_count": len(full.pop(name)) for name in ("accepted", "not_covered", "not_followed", "other_words")}
    hits = [{key: value for key, value in f.items() if key not in AROUND} for f in result.found]
    return {**full, **numbers, "findings": hits}


def place(f: dict) -> str:
    return f"{f['severity']} {f['path']}:{f['line'] if f['line'] is not None else UNKNOWN}"


def summary_line(result: Result) -> str:
    counts, value = tally(result.found)
    places = [place(f) for f in result.found]
    detail = f": {shown(places)}" if places else ""
    waived = f", {len(result.passed)} accepted" if result.passed else ""
    others = f", {len(result.other_words)} on other words" if result.other_words else ""
    rest = f"; not covered: {shown(result.missed)}" if result.missed else ""
    rest += f"; not followed: {shown(result.unfollowed)}" if result.unfollowed else ""
    return (
        f"🛡️ security {value} % critical {counts['critical']} (medusa: {plural(len(result.found), 'finding')}{waived}{others} "
        f"in {plural(result.scanned, 'file')}{detail}{rest})"
    )


def hit_lines(f: dict) -> list[str]:
    said = f": {f['description']}" if f["description"] else ""
    return [f"- {NEW if fresh(f) else ''}{place(f)} {f['rule'] or UNKNOWN}{said}", *lines(f)]


def text(result: Result) -> str:
    """Returns:
        summary_line() and below it, per finding that counts, one line with
        its rule and what that rule looks for and memory.lines().
    """
    return "\n".join(map(printable, [summary_line(result), *(line for f in result.found for line in hit_lines(f))]))


def exit_code(found: list[dict]) -> int:
    """Returns:
        1 for a critical finding, 3 under SAFE without one, else 0.
    """
    counts, value = tally(found)
    if counts["critical"]:
        return 1
    return 3 if value < SAFE else 0
