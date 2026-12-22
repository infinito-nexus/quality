import re
from collections import Counter
from pathlib import PurePosixPath

from quality.repo import Entry
from quality.snapshot import GITLINK_MODE, LINK_MODE, REGULAR_MODES
from quality.ux.speech import skill_rows, speaking_rows

PAGE_KINDS = frozenset({"css", "html", "markup-template", "phtml", "svelte", "tsx", "vue", "xhtml"})
PAGE_SUFFIXES = frozenset(
    {".astro", ".cshtml", ".ejs", ".gohtml", ".haml", ".handlebars", ".hbs", ".heex", ".jsp", ".jsx", ".less", ".liquid"}
    | {".mustache", ".njk", ".pug", ".razor", ".sass", ".scss", ".twig"}
)
SCRIPT_KINDS = frozenset({"javascript", "typescript"})
PAGE_SCRIPT = re.compile(r"\b(?:document|window)\??\.\w|\b(?:addEventListener|customElements|jQuery)\b|(?<![\w$])\$\(")
SKILL = "SKILL.md"
TEST = re.compile(r"(?:^|/)(?:(?:tests?|specs?|__tests__)/|(?:test_[^/]*|conftest\.py|[^/]*[._-](?:test|spec)\.[^/]*)$)")
RETYPED = "type"


def interface_paths(session, head, changes: list) -> frozenset:
    """
    Args:
        session: The running check, whose snapshot() reads the old side.
        head: Snapshot of the change's new side.
        changes: Change records of the change.

    Returns:
        The changed files inside the scope of the UX score, tests left out:
        a template, a style sheet and a page script with any change, and a
        program or skill whose lines that speak to a person changed. A line
        that only moved did not change.
    """
    edited = [change for change in changes if edits_text(change)]
    pages = {change.path for change in edited if is_page(head, change.path)}
    return frozenset(pages | speaking_paths(session, head, [change for change in edited if change.path not in pages]))


def speaking_paths(session, head, edited: list) -> set:
    programs = [change for change in edited if may_speak(head, change.path)]
    if not programs:
        return set()
    before = session.snapshot([old_entry(change) for change in programs if has_old_text(change)], "interface")
    head.export([change.path for change in programs])
    return {change.path for change in programs if speaks_anew(change, before, head)}


def edits_text(change) -> bool:
    return change.old_oid != change.oid and change.mode not in (LINK_MODE, GITLINK_MODE) and not TEST.search(change.path)


def is_page(head, path: str) -> bool:
    suffixes = {layer.suffix.lower() for layer in head.kind_map.layers(path)}
    return bool(head.kind_map.kinds_of(path, b"") & PAGE_KINDS or suffixes & PAGE_SUFFIXES)


def may_speak(head, path: str) -> bool:
    return PurePosixPath(path).name == SKILL or head.kind_map.code_name(path)


def has_old_text(change) -> bool:
    return bool(change.old_path) and change.status != RETYPED


def old_entry(change) -> Entry:
    return Entry(REGULAR_MODES[0], change.old_oid, change.old_path)


def speaks_anew(change, before, head) -> bool:
    """
    Args:
        change: A changed program or skill.
        before: Snapshot of the old sides.
        head: Snapshot of the new side.

    Returns:
        True for a script that reaches the page on either side, and where
        the lines that speak to a person differ between both sides.
    """
    sides = [side_text(before, change.old_path), side_text(head, change.path)]
    kinds = next((kinds for kinds, _text in reversed(sides) if kinds), frozenset())
    if kinds & SCRIPT_KINDS and any(PAGE_SCRIPT.search(text) for _kinds, text in sides):
        return True
    old, new = (spoken(change.path, kinds, text) for _kinds, text in sides)
    return old != new


def side_text(snapshot, path: str) -> tuple:
    """
    Args:
        snapshot: One side of the change.
        path: Path of the file on that side.

    Returns:
        Its kinds and its text with LF line ends and without a byte order
        mark, so that every reader counts the same lines.
    """
    if path not in snapshot.files:
        return frozenset(), ""
    data = snapshot.text(path)
    return snapshot.kinds_of(path), "" if data is None else re.sub("\r\n?", "\n", data.decode("utf-8-sig", "replace"))


def spoken(path: str, kinds: frozenset, text: str) -> Counter:
    """
    Args:
        path: Path of a program or skill.
        kinds: Its kinds.
        text: Its text on one side of the change.

    Returns:
        How often it holds each line that speaks to a person, blanks left
        out, as the gate compares lines.
    """
    rows = skill_rows(text) if PurePosixPath(path).name == SKILL else speaking_rows(kinds, text)
    lines = text.split("\n")
    return Counter("".join(lines[row - 1].split()) for row in rows)
