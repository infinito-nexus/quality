#!/usr/bin/env kvb-quality-python
from __future__ import annotations

from collections import defaultdict
from typing import NamedTuple

from words import GAP

from quality.agent.ledger import Entry
from quality.agent.repository import named_folders

SAME_LINE = "same_line"
SAME_FILE = "same_file"
NEW = "NEW "
UNKNOWN = "?"
MARK = "+"
DAY = 10


class Index(NamedTuple):
    """
    Attributes:
        lines: the ledger rows by rule and sha1 of the line text.
        files: the ledger rows by rule and path.
    """

    lines: defaultdict[tuple, list[dict]]
    files: defaultdict[tuple, list[dict]]


def indexed(entries: list[Entry]) -> Index:
    index = Index(defaultdict(list), defaultdict(list))
    for key, row in entries:
        rule, path, sha1 = key[:3]
        index.lines[rule, sha1].append(row)
        index.files[rule, path].append(row)
    return index


def judged(index: Index, f: dict) -> dict[str, list[dict]]:
    """Returns:
        the rows for the finding's rule and line text, in any file, and those
        for its rule in its file on another line text.
    """
    return {
        SAME_LINE: index.lines[f["rule"], f["sha1"]],
        SAME_FILE: [row for row in index.files[f["rule"], f["path"]] if row["sha1"] != f["sha1"]],
    }


def said(row: dict, field: str) -> str | None:
    return row[field] if isinstance(row.get(field), str) else None


def summed(own: list[dict], others: list[dict]) -> dict:
    """
    Args:
        own: Rows of the scanned repository, oldest first.
        others: Rows of every other one.

    Returns:
        How many own there are with the reason and the date of the last one,
        both None without one, and of the others the number alone: a report
        may be pasted where nobody may read about another repository.
    """
    last = max(reversed(own), key=lambda row: said(row, "date") or "", default=None)
    return {
        "count": len(own),
        "reason": said(last, "reason") if last else None,
        "date": said(last, "date") if last else None,
        "elsewhere": len(others),
    }


def annotated(found: list[dict], own: list[Entry], others: list[Entry]) -> list[dict]:
    """
    Args:
        found: The findings that count.
        own: The ledger entries of the scanned repository, oldest first.
        others: Those of every other one.

    Returns:
        Each finding with `earlier`: its judged() rows, summed(). It only
        informs, nothing here accepts a finding.
    """
    here, elsewhere = indexed(own), indexed(others)
    return [
        {**f, "earlier": {kind: summed(rows, judged(elsewhere, f)[kind]) for kind, rows in judged(here, f).items()}}
        for f in found
    ]


def fresh(f: dict) -> bool:
    return not any(kind["count"] or kind["elsewhere"] for kind in f["earlier"].values())


def told(past: dict) -> str:
    parts = []
    if past["count"]:
        date = past["date"] or UNKNOWN
        parts.append(f"accepted {past['count']}x, last {date[:DAY]}: {past['reason'] or UNKNOWN}")
    if past["elsewhere"]:
        parts.append(f"accepted {past['elsewhere']}x in other or unknown repositories")
    return "; ".join(parts)


def lines(f: dict) -> list[str]:
    """Returns:
        one line per kind of earlier judgement the finding has.
    """
    return [f"  {kind.replace('_', ' ')}: {told(past)}" for kind, past in f["earlier"].items() if told(past)]


def totals(rule: str, rows: list[dict], folders: dict[str, str]) -> dict:
    """
    Args:
        rule: The scanner's rule.
        rows: Its rows, oldest first.
        folders: named_folders() of the ledger.

    Returns:
        How many rows there are (count), in how many files they lie, a path
        once per repository (files), the last date and the last of the
        descriptions with the fewest gaps, each None when no row has one.
    """
    texts = [text for row in reversed(rows) if (text := said(row, "description"))]
    return {
        "rule": rule,
        "count": len(rows),
        "files": len({(row.get("repo_id") or folders.get(row.get("repo")) or row.get("repo"), row["path"]) for row in rows}),
        "date": max(said(row, "date") or "" for row in rows) or None,
        "description": min(texts, key=lambda text: text.count(GAP), default=None),
    }


def ranked(entries: list[Entry]) -> list[dict]:
    """Returns:
        the totals() of every rule of the ledger without the MARK of a single
        hit, the most accepted first.
    """
    folders = named_folders([row for _key, row in entries])
    grouped: defaultdict[str, list[dict]] = defaultdict(list)
    for key, row in entries:
        grouped[str(key[0]).partition(MARK)[0]].append(row)
    return sorted((totals(rule, rows, folders) for rule, rows in grouped.items()), key=lambda total: (-total["count"], str(total["rule"])))
