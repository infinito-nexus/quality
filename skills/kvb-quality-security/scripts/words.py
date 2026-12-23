#!/usr/bin/env kvb-quality-python
from __future__ import annotations

import functools
import re
from collections.abc import Iterator
from pathlib import Path

from quality import QualityError
from quality.ruledata import read_yaml

RULE_FOLDER = "rules"
RULE_FILES = "*.y*ml"
RULE_ID = re.compile(r"\bid['\"]?[ \t]*:[ \t]*['\"]?([^'\"\s#,}]+)")
SAID = ("message", "description", "name")
QUOTED = re.compile(r""""(?:.*"|.*)|`(?:.*`|.*)|(?<!\w)'(?:.*'(?!\w)|.*)""")
WHITE = " \t\r\n"
REPLACED = "\ufffd"
ESCAPE = re.compile(r"\\(?:u(?P<code>[0-9a-f]{4})|.)")
LETTERS = re.compile(r"[^\W\d_]+(?:[-'][^\W\d_]+)*")
JOINT = re.compile(r"[-']")
RUN = re.compile(r"[^\W_]+")
PUNCTUATION = ".,;:!?()-\u2013\u2014"
FRAGMENT = 4
LONGEST = 500
GAP = "…"
CUT = ("...", GAP)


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


def definitions(folder: Path, wanted: set[str]) -> dict[str, list[dict]]:
    """
    Args:
        folder: medusa's package folder.
        wanted: Rule ids.

    Returns:
        Of each wanted rule medusa's rule files define, every definition.
    """
    found: dict[str, list[dict]] = {}
    for path in sorted((folder / RULE_FOLDER).rglob(RULE_FILES)) if wanted else ():
        for entry in entries(path) if mentions(path, wanted) else ():
            if entry["id"] in wanted:
                found.setdefault(entry["id"], []).append(entry)
    return found


def texts(defined: list[dict]) -> list[str]:
    """
    Args:
        defined: Every definition of one rule.

    Returns:
        The text of each: its message, which a hit prints as it stands, else
        its description or its name; none for one without any.
    """
    said = [next((entry[key] for key in SAID if isinstance(entry.get(key), str)), None) for entry in defined]
    return [" ".join(text.split()) for text in said if text is not None]


def unescaped(escape: re.Match) -> str:
    return chr(int(escape["code"], 16)) if escape["code"] else " "


@functools.lru_cache(maxsize=4)
def compared(source: str) -> tuple[str, frozenset[str]]:
    """Returns:
        source in lower case, as it stands, without REPLACED and the
        characters nobody sees, which a scanner may drop on reading, and
        with its escapes read, and every run of letters and digits in that;
        worked out once for the hits of a file.
    """
    text = source.casefold()
    seen = "".join(char for char in text if char != REPLACED and (char in WHITE or char.isprintable()))
    text = "\n".join([text, seen, ESCAPE.sub(unescaped, text).casefold()])
    return text, frozenset(RUN.findall(text))


@functools.lru_cache(maxsize=4096)
def spoken(token: str, source: str, shortest: int) -> bool:
    """
    Args:
        token: One word of a scanner's message with its punctuation.
        source: What the scanner may have quoted.
        shortest: From how many letters on a part of a word in source counts
            as taken from there.

    Returns:
        Whether the token is a word of letters that source does not hold.
    """
    word = token.strip(PUNCTUATION).casefold()
    if not word:
        return True
    text, held = compared(source)
    return LETTERS.fullmatch(word) is not None and not any(
        part in held or len(part) >= shortest and part in text for part in JOINT.split(word)
    )


def plain(message: str, source: str) -> str | None:
    """
    Args:
        message: A scanner's message, which may quote what it matched.
        source: What it may have quoted, the text of flagged().

    Returns:
        The first LONGEST characters of the message with GAP in place of
        everything from its first quote to its last, or to its end without a
        closing one, and of every run of words that are not spoken(); at its
        end and before an ellipsis a word may be cut, so there any part of a
        word of source counts. None when no word is left.
    """
    kept: list[str] = []
    tokens = QUOTED.sub(GAP, " ".join(message.split())[:LONGEST]).split()
    for index, token in enumerate(tokens, 1):
        cut = index == len(tokens) or token.endswith(CUT)
        if spoken(token, source, 1 if cut else FRAGMENT):
            kept.append(token)
        elif kept[-1:] != [GAP]:
            kept.append(GAP)
    return " ".join(kept) if LETTERS.search(" ".join(kept)) else None


def described(message: object, known: list[str], source: str) -> str | None:
    """
    Args:
        message: What the report says about one hit.
        known: The rule's texts() in medusa's rule files.
        source: What it may have quoted, the text of flagged().

    Returns:
        What the rule looks for in the scanner's own words, never text of
        source: the known text the message repeats, else the first known
        one, else plain() of the message; None without any.
    """
    said = " ".join(message.split()) if isinstance(message, str) else ""
    if known:
        return said if said in known else known[0]
    return plain(said, source)
