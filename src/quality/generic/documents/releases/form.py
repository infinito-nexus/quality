import re

from quality.generic.documents.markup.blocks import visible
from quality.generic.documents.markup.links import SECURE, Marks
from quality.generic.documents.markup.sentences import sentences
from quality.generic.documents.releases.entries import (
    COLON,
    Entry,
    changelog_of,
    group_names,
    per_entry,
)
from quality.generic.documents.releases.start import NAME
from quality.generic.documents.update import Found

WORD = re.compile(r"[^\W\d_]")


@per_entry
def sentenceless(entry: Entry, setting, snapshot) -> list:
    if entry.opening is None:
        return [Found(NAME, entry.row, entry.version)]
    row, text = entry.opening
    count = sentences(visible(text, changelog_of(snapshot).labels), setting("abbreviations"))
    return [] if count == 1 else [Found(NAME, row, entry.version)]


@per_entry
def unknown_groups(entry: Entry, setting, _snapshot) -> list:
    names = group_names(setting)
    return [
        Found(NAME, group.row, group.label if group.name is None else f"{names[group.name]} {group.name}{COLON}")
        for group in entry.groups
        if not group.proper
    ]


@per_entry
def doubled_groups(entry: Entry, _setting, _snapshot) -> list:
    first = {group.name: group.row for group in reversed(entry.groups)}
    return [Found(NAME, group.row, group.name) for group in entry.groups if group.name is not None and group.row != first[group.name]]


@per_entry
def empty_groups(entry: Entry, _setting, _snapshot) -> list:
    return [Found(NAME, group.row, group.label) for group in entry.groups if not group.points and not group.rest]


@per_entry
def unordered_groups(entry: Entry, setting, _snapshot) -> list:
    order = {name: place for place, name in enumerate(group_names(setting))}
    found = []
    last = -1
    for group in entry.groups:
        place = order[group.name] if group.name is not None else last
        found += [Found(NAME, group.row, group.name)] if place < last else []
        last = max(last, place)
    return found


@per_entry
def crowded_entries(entry: Entry, setting, _snapshot) -> list:
    points = entry.loose + sum(len(group.points) for group in entry.groups if group.name not in setting("uncounted"))
    return [Found(NAME, entry.row, points)] if points > setting("points") else []


def content_of(entry: Entry, name: str) -> list:
    return [line for group in entry.groups if group.name == name for line in group.content()]


def named(words: list, wanted: re.Pattern) -> bool:
    return any(wanted.search(word) for word in words)


def jumped(old: list, sign: str, new: list, version: re.Pattern) -> bool:
    """
    Args:
        old: The words in front of an arrow.
        sign: The arrow.
        new: The words behind it.
        version: What makes a word a version.

    Returns:
        Whether they name an old and a new version. A sign such as `→` stands
        between nothing else, so one side with a version is enough there; a
        word such as `to` needs one on both.
    """
    known = [named(words, version) for words in (old, new)]
    return bool(old and new) and (all(known) if sign.isalpha() else any(known))


def jumps(text: str, arrow: re.Pattern, version: re.Pattern) -> bool:
    """
    Args:
        text: One point below the version jumps.
        arrow: What stands between an old and a new version.
        version: As for jumped().

    Returns:
        Whether it names a role, its old and its new version: a word, then a
        version on each side of an arrow.
    """
    parts = []
    end = 0
    for sign in arrow.finditer(text):
        parts += [text[end : sign.start()].split(), sign[0]]
        end = sign.end()
    parts.append(text[end:].split())
    front = next((place for place in range(0, len(parts), 2) if parts[place]), len(parts))
    for place in range(front, len(parts) - 2, 2):
        old, sign, new = parts[place : place + 3]
        if jumped(old if place > front else old[1:], sign, new, version) and (place > front or named(old[:-1], WORD)):
            return True
    return False


@per_entry
def vague_jumps(entry: Entry, setting, _snapshot) -> list:
    arrow, version = (re.compile(setting(key)) for key in ("arrow", "version"))
    return [Found(NAME, row) for row, text in content_of(entry, setting("jumps")) if not jumps(text, arrow, version)]


@per_entry
def peopleless(entry: Entry, setting, _snapshot) -> list:
    return [] if any(group.name == setting("people") for group in entry.groups) else [Found(NAME, entry.row, entry.version)]


@per_entry
def unlinked_people(entry: Entry, setting, snapshot) -> list:
    defined = changelog_of(snapshot).defined
    return [
        Found(NAME, row)
        for row, text in content_of(entry, setting("people"))
        if not any(link.target.startswith(SECURE) and link.text.strip() for link in Marks(text, defined).links)
    ]
