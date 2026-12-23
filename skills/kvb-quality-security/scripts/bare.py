#!/usr/bin/env kvb-quality-python
from __future__ import annotations

import re

STATED = ("patterns", "pattern")
BARE = re.compile(r"(?:\(\?i\))?([^\W_]+)")
LETTER = r"[^\W\d_]"


def searched(entry: dict) -> list:
    """
    Args:
        entry: One definition of a rule in medusa's rule files.

    Returns:
        Everything it states as a pattern, None in place of a missing one.
    """
    stated = [entry[key] for key in STATED if entry.get(key)]
    if not stated:
        return [None]
    return [pattern for value in stated for pattern in (value if isinstance(value, list) else [value])]


def names(defined: list[dict]) -> frozenset[str]:
    """
    Args:
        defined: Every definition of one rule in medusa's rule files.

    Returns:
        The names the rule looks for when each of its patterns is nothing but
        letters and digits, none for any other rule and for an unknown one.
    """
    found = [BARE.fullmatch(pattern) if isinstance(pattern, str) else None for entry in defined for pattern in searched(entry)]
    return frozenset(hit[1] for hit in found) if all(found) else frozenset()


def stands(name: str, line: str) -> bool:
    """
    Args:
        name: Letters and digits.
        line: The text to look in.

    Returns:
        Whether line holds name with no letter right before or behind it, in
        its own spelling, or in any when name has no capital letter and so
        tells none.
    """
    flags = re.IGNORECASE if name.islower() else re.NOFLAG
    return re.search(rf"(?<!{LETTER}){name}(?!{LETTER})", line, flags) is not None


def misread(defined: list[dict], line: str | None) -> bool:
    """
    Args:
        defined: Every definition of the rule that hit.
        line: The line it hit, None when that cannot be told.

    Returns:
        True when the rule looks for bare names only and line holds one just
        inside or as another word: medusa ignores case and word ends, so its
        BiLD also hits the German Bild and its LADE the word laden.
    """
    sought = names(defined)
    held = line is not None and any(name.casefold() in line.casefold() for name in sought)
    return held and not any(stands(name, line) for name in sought)
