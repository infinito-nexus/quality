#!/usr/bin/env kvb-quality-python
from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

from quality import QualityError
from quality.ruledata import read_yaml

RULE_FOLDER = "rules"
RULE_FILES = "*.y*ml"
RULE_ID = re.compile(r"\bid['\"]?[ \t]*:[ \t]*['\"]?([^'\"\s#,}]+)")
SAID = ("message", "description", "name")
QUOTED = re.compile(r"""".*"|`.*`|(?<!\w)'.*'(?!\w)""")
LETTERS = re.compile(r"[^\W\d_]+(?:[-'][^\W\d_]+)*")
JOINT = re.compile(r"[-']")
RUN = re.compile(r"[^\W_]+")
PUNCTUATION = ".,;:!?()-\u2013\u2014"
FRAGMENT = 4
GAP = "…"


def entries(path: Path) -> Iterator[dict]:
    """
    Args:
        path: One of medusa's rule files: a list of rules, one rule, or a
            mapping whose values hold lists of rules.

    Yields:
        Every mapping with an id, none for a file that is no YAML.
    """
    try:
        loaded = read_yaml(path)
    except QualityError:
        return
    groups = [loaded, *loaded.values()] if isinstance(loaded, dict) else [loaded]
    for group in groups:
        for entry in group if isinstance(group, list) else [group]:
            if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                yield entry


def mentions(path: Path, wanted: set[str]) -> bool:
    try:
        return not wanted.isdisjoint(RULE_ID.findall(path.read_text(encoding="utf-8", errors="replace")))
    except OSError:
        return False


def texts(folder: Path, wanted: set[str]) -> dict[str, list[str]]:
    """
    Args:
        folder: medusa's package folder.
        wanted: Rule ids.

    Returns:
        Of each wanted rule medusa's rule files define, the text of every
        definition: its message, which a hit prints as it stands, else its
        description or its name.
    """
    found: dict[str, list[str]] = {}
    for path in sorted((folder / RULE_FOLDER).rglob(RULE_FILES)) if wanted else ():
        for entry in entries(path) if mentions(path, wanted) else ():
            said = next((entry[key] for key in SAID if isinstance(entry.get(key), str)), None)
            if entry["id"] in wanted and said is not None:
                found.setdefault(entry["id"], []).append(" ".join(said.split()))
    return found


def spoken(token: str, source: str, held: set[str]) -> bool:
    """
    Args:
        token: One word of a scanner's message with its punctuation.
        source: The flagged text in lower case.
        held: Every run of letters and digits in it.

    Returns:
        Whether the token is a word of letters that is neither one of held
        nor, from FRAGMENT letters on, a part of source.
    """
    word = token.strip(PUNCTUATION).casefold()
    if not word:
        return True
    return LETTERS.fullmatch(word) is not None and not any(
        part in held or len(part) >= FRAGMENT and part in source for part in JOINT.split(word)
    )


def plain(message: str, source: str) -> str | None:
    """
    Args:
        message: A scanner's message, which may quote what it matched.
        source: The flagged line, or the whole file of a file-level finding.

    Returns:
        The message with GAP in place of everything from its first quote to
        its last and of every run of words that are not spoken(), None when
        no word is left.
    """
    text = source.casefold()
    held = set(RUN.findall(text))
    kept: list[str] = []
    for token in QUOTED.sub(GAP, " ".join(message.split())).split():
        if spoken(token, text, held):
            kept.append(token)
        elif kept[-1:] != [GAP]:
            kept.append(GAP)
    return " ".join(kept) if LETTERS.search(" ".join(kept)) else None


def described(message: object, known: list[str], source: str) -> str | None:
    """
    Args:
        message: What the report says about one hit.
        known: The rule's texts() in medusa's rule files.
        source: The flagged line, or the whole file of a file-level finding.

    Returns:
        What the rule looks for in the scanner's own words, never text of
        source: the known text the message repeats, else the first known
        one, else plain() of the message; None without any.
    """
    said = " ".join(message.split()) if isinstance(message, str) else ""
    if known:
        return said if said in known else known[0]
    return plain(said, source)
