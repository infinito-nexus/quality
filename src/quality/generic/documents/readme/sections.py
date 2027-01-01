import bisect
import re

from quality.declared import document, known_keys
from quality.generic.documents.markup.addresses import tracked_path
from quality.generic.documents.markup.emoji import leads_with_emoji
from quality.generic.documents.markup.links import SECURE, Marks
from quality.generic.documents.readme.commands import commands
from quality.generic.documents.readme.page import (
    NAME,
    Page,
    with_page,
)
from quality.generic.documents.update import Found, release_of

SETTINGS = ".quality/readme.yml"
QUICK_START = "quick_start"


def switched_off(snapshot) -> bool:
    """
    Args:
        snapshot: Snapshot of one side.

    Returns:
        Whether its `.quality/readme.yml` names `quick_start`.

    Raises:
        QualityError: The file holds another key.
    """
    declared = document(snapshot, SETTINGS)
    if declared is None:
        return False
    known_keys(declared, (QUICK_START,), SETTINGS)
    return QUICK_START in declared


def unreasoned(snapshot, _setting) -> list:
    if not switched_off(snapshot):
        return []
    reason = document(snapshot, SETTINGS)[QUICK_START]
    if isinstance(reason, str) and reason.strip():
        return []
    rows = (row for row, line in enumerate(snapshot.lines(SETTINGS), start=1) if QUICK_START in line)
    return [Found(SETTINGS, next(rows, None))]


@with_page
def plain_headings(page: Page, _setting, _snapshot) -> list:
    return [Found(NAME, row) for row, text in page.headings if not leads_with_emoji(text)]


def meanings(setting) -> dict:
    """
    Args:
        setting: Reader of the rule's settings.

    Returns:
        The emoji of each section a README has, in their order, to that emoji
        with what it stands for.
    """
    return {section.partition(" ")[0]: section for section in setting("sections")}


@with_page
def missing_sections(page: Page, setting, snapshot) -> list:
    wanted = meanings(setting)
    dropped = setting("optional") if switched_off(snapshot) else None
    return [Found(NAME, None, wanted[emoji], emoji) for emoji in wanted if emoji != dropped and not page.sections(emoji)]


@with_page
def doubled_sections(page: Page, setting, _snapshot) -> list:
    wanted = meanings(setting)
    return [Found(NAME, row, wanted[emoji]) for emoji in wanted for row, _ in page.sections(emoji)[1:]]


def misplaced(places: list) -> list:
    """
    Args:
        places: Per section in the order of the page, its place in the order
            it should have.

    Returns:
        The index of each one to move, as few as possible.
    """
    lowest = []
    chain = []
    before = []
    for index, place in enumerate(places):
        length = bisect.bisect_left(lowest, place)
        before.append(chain[length - 1] if length else None)
        lowest[length:] = [place, *lowest[length + 1 :]]
        chain[length:] = [index, *chain[length + 1 :]]
    kept = set()
    index = chain[-1] if chain else None
    while index is not None:
        kept.add(index)
        index = before[index]
    return [index for index in range(len(places)) if index not in kept]


@with_page
def unordered_sections(page: Page, setting, _snapshot) -> list:
    wanted = meanings(setting)
    held = sorted((page.sections(emoji)[0][0], place, emoji) for place, emoji in enumerate(wanted) if page.sections(emoji))
    return [Found(NAME, held[index][0], wanted[held[index][2]]) for index in misplaced([place for _, place, _ in held])]


@with_page
def long_quick_starts(page: Page, setting, _snapshot) -> list:
    found = []
    for first, last in page.sections(setting("section")):
        count = sum(commands(words, lines, setting("shells")) for words, lines in page.code_in(first, last))
        if count > setting("commands"):
            found.append(Found(NAME, first, count))
    return found


def licence_files(snapshot, pattern: str) -> list:
    return [path for path in snapshot.paths() if re.fullmatch(pattern, path)]


@with_page
def unlinked_licences(page: Page, setting, snapshot) -> list:
    files = licence_files(snapshot, setting("licence_file"))
    found = []
    for first, last in page.sections(setting("section")):
        targets = {link.target for link in page.links(first, last)}
        if not {tracked_path(target, snapshot, setting("addresses")) for target in targets}.intersection(files):
            found.append(Found(NAME, first))
    return found


def licences_in(text: str, known: dict) -> set:
    return {name for name, pattern in known.items() if re.search(pattern, text)}


def versions_in(text: str, pattern: str) -> set:
    return {release_of(version) for version in re.findall(pattern, text)}


def differ(told: set, held: set) -> bool:
    return bool(told and held) and not told & held


@with_page
def other_licences(page: Page, setting, snapshot) -> list:
    known, versioned = setting("licences"), setting("version")
    heads = (" ".join(snapshot.data(path).decode("utf-8", "replace").split())[: setting("head")] for path in licence_files(snapshot, setting("licence_file")))
    held = "\n".join(heads)
    found = []
    for first, last in page.sections(setting("section")):
        told = "\n".join(page.lines[first - 1 : last])
        if differ(licences_in(told, known), licences_in(held, known)) or differ(versions_in(told, versioned), versions_in(held, versioned)):
            found.append(Found(NAME, first))
    return found


@with_page
def nameless_authors(page: Page, setting, _snapshot) -> list:
    found = []
    for first, last in page.sections(setting("section")):
        links = [link for link in page.links(first, last) if link.target.startswith(SECURE)]
        if not any(char.isalpha() for link in links for char in Marks(link.text, page.defined).without()):
            found.append(Found(NAME, first))
    return found
