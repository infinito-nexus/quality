from __future__ import annotations

from typing import NamedTuple

from backfill import LABEL, LINE, MARK, PARAGRAPH

FIELD = "\x00"
RECORD = "\x1e"
LOG_FORMAT = "--format=%h%x00%s%x00%B%x1e"
MISSING = "-"
COLUMNS = ("fix", "break", "security", "legal", "architecture", "branch", "history")


class Commit(NamedTuple):
    sha: str
    subject: str
    values: dict | None


def cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def table(head: list[str], rows: list[list[str]]) -> str:
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join(f"| {' | '.join(cell(item) for item in line)} |" for line in lines)


def names(*groups: dict) -> dict[str, str]:
    """Args:
        groups: the metrics and the extras of labels.json.

    Returns:
        The key of each current and former label.
    """
    return {name: key for group in groups for key, item in group.items() for name in (item["label"], *item["former"])}


def well_formed(item: dict) -> bool:
    """Args:
        item: one metric or extra of labels.json.

    Returns:
        Whether its emoji and meaning are strings and its label and every former
        label one word LABEL matches, the only labels LINE parses back.
    """
    words = [item["label"], *item["former"]] if isinstance(item["former"], list) else [None]
    texts = isinstance(item["emoji"], str) and isinstance(item["meaning"], str)
    return texts and all(isinstance(name, str) and LABEL.fullmatch(name) is not None for name in words)


def last_block(message: str, keys: dict[str, str]) -> dict | None:
    """Args:
        message: a commit message.
        keys: names() of the label file.

    Returns:
        Per key the value text of the last paragraph holding a score line,
        note markers dropped; None without one.
    """
    found = None
    for paragraph in PARAGRAPH.split(message):
        values = {}
        for line in paragraph.splitlines():
            match = LINE.fullmatch(line.strip())
            if match and match.group(2) in keys:
                values[keys[match.group(2)]] = match.group(3).rstrip(f"{MARK} ")
        if "score" in values:
            found = values
    return found


def commits(text: str, keys: dict[str, str]) -> list[Commit]:
    """Args:
        text: the output of `git log --reverse` with LOG_FORMAT over a range.
        keys: names() of the label file.

    Returns:
        Every commit of it, in its order.
    """
    found = []
    for record in text.split(RECORD):
        fields = record.strip("\n").split(FIELD, 2)
        if len(fields) == 3:
            found.append(Commit(fields[0], fields[1], last_block(fields[2], keys)))
    return found


def per_commit(rows: list[Commit], heads: list[str]) -> str:
    """Args:
        rows: commits() of the range.
        heads: the emoji and label of each of COLUMNS.

    Returns:
        One row per commit: sha, subject and its COLUMNS values, MISSING where
        its message holds no block or the block no such line.
    """
    body = [[row.sha, row.subject, *(shown(row.values, key) for key in COLUMNS)] for row in rows]
    return table(["Commit", "Subject", *heads], body)


def shown(values: dict | None, key: str) -> str:
    if values is None or key not in values:
        return MISSING
    return values[key]
