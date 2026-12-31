import re

from quality.generic.documents.markup.addresses import tracked_path
from quality.generic.documents.markup.blocks import HEADING, visible
from quality.generic.documents.markup.links import Marks
from quality.generic.documents.markup.sentences import sentences
from quality.generic.documents.readme.diagram import LANGUAGE, boxes
from quality.generic.documents.readme.page import NAME, Page, with_page
from quality.generic.documents.update import Found

ENDS = ".!?"
WHOLE = [Found(NAME, None)]


@with_page
def pictureless(page: Page, setting, snapshot) -> list:
    badges = {image.source for image in page.badges(setting("badge"))}
    pictures = {image.source for image in page.marks.images if image.alt} - badges
    return [] if any(tracked_path(address, snapshot, setting("addresses")) in snapshot.tracked for address in pictures) else WHOLE


def buttons(marks: Marks, words: str, setting) -> bool:
    """
    Args:
        marks: The images and links of a text between the name and the first
            section.
        words: What it shows without them.
        setting: Reader of the rule's settings.

    Returns:
        Whether it is a row of pictures, badges and link buttons, such as a
        choice of languages whose present one is no link: no sentence, but
        a word or two between signs such as `|`.
    """
    if not any(char.isalnum() for char in words):
        return True
    parts = re.split(setting("separators"), words)
    short = all(len(part.split()) <= setting("button_words") for part in parts)
    return bool(marks.links) and len(parts) > 1 and short and not words.rstrip().endswith(tuple(ENDS))


def spoken(page: Page, setting) -> list:
    """
    Args:
        page: The README.
        setting: Reader of the rule's settings.

    Returns:
        (line, text) of each text between the name and the first section that
        holds more than buttons(). A small heading counts where no other text
        does.
    """
    found = []
    headings = []
    for block in page.blocks[slice(*page.greeting)]:
        marks = Marks(block.text, page.defined)
        if not buttons(marks, visible(marks.without(), page.labels), setting):
            (headings if block.kind == HEADING else found).append((block.row, page.shown(block)))
    return found or headings


@with_page
def sentenceless(page: Page, setting, _snapshot) -> list:
    told = spoken(page, setting)
    count = sum(sentences(text, setting("abbreviations")) for _, text in told)
    if count == 1:
        return []
    named = page.blocks[page.greeting[0] - 1].row if page.greeting[0] else None
    return [Found(NAME, told[0][0] if told else named)]


@with_page
def diagramless(page: Page, _setting, _snapshot) -> list:
    return [] if any(words.lower().startswith(LANGUAGE) for _, words, _ in page.code) else WHOLE


@with_page
def crowded_diagrams(page: Page, setting, _snapshot) -> list:
    drawn = [(row, boxes(lines)) for row, words, lines in page.code if words.lower().startswith(LANGUAGE)]
    return [Found(NAME, row, count) for row, count in drawn if count > setting("boxes")]
