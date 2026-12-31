import bisect
import functools
import itertools
import operator
import re

from quality.generic.documents.markup.addresses import document_text
from quality.generic.documents.markup.blocks import (
    HEADING,
    ITEM,
    Block,
    blocks_of,
    table_rows,
    visible,
)
from quality.generic.documents.markup.emoji import bare
from quality.generic.documents.markup.links import Marks, definitions
from quality.generic.markdown import linked_lines, prose_and_code

NAME = "README.md"
FRONT = "---"
SETTING = re.compile(r"[\w-]+[ \t]*:")


def without_front(text: str) -> str:
    """
    Args:
        text: A Markdown document.

    Returns:
        It with the lines of its front matter empty, the settings between two
        lines of `---` at its start.
    """
    lines = text.split("\n")
    if lines[0].rstrip() != FRONT or SETTING.match(lines[1] if lines[1:] else "") is None:
        return text
    end = next((place for place, line in enumerate(lines[1:], start=1) if line.rstrip() == FRONT), 0)
    return "\n".join([""] * (end + 1) + lines[end + 1 :]) if end else text


class Page:
    """
    Args:
        text: The README of a repository, each line break as one character.

    Attributes:
        text: It.
        labels: The labels of its reference definitions.
        blocks: The headings, list items and paragraphs, see blocks_of().
        code: Its fenced code, see prose_and_code().
        marks: The images and links outside its code.
    """

    def __init__(self, text: str):
        self.text = text
        prose = without_front(text)
        self.code = prose_and_code(prose)[1]
        self.lines = [line for _, line in linked_lines(prose)]
        shown = "\n".join(self.lines)
        self.defined = definitions(shown)
        self.labels = frozenset(self.defined)
        self.marks = Marks(shown, self.defined)
        self.blocks = blocks_of(self.lines)
        self.starts = [0, *itertools.accumulate(len(line) + 1 for line in self.lines)]

    def row(self, offset: int) -> int:
        return bisect.bisect_right(self.starts, offset)

    def shown(self, block: Block) -> str:
        return visible(block.text, self.labels)

    @functools.cached_property
    def headings(self) -> list:
        """
        Returns:
            (line, text) of each heading of the second level.
        """
        return [(block.row, self.shown(block)) for block in self.blocks if block.kind == HEADING and block.level == 2]

    @functools.cached_property
    def greeting(self) -> tuple:
        """
        Returns:
            The place in blocks of the first text behind the name and of the
            first section, the number of blocks without one. A heading below
            the second level is a text of the greeting.
        """
        name = next((place for place, block in enumerate(self.blocks) if block.kind == HEADING and block.level == 1), -1)
        sections = (place for place in range(name + 1, len(self.blocks)) if self.blocks[place].kind == HEADING and self.blocks[place].level <= 2)
        return name + 1, next(sections, len(self.blocks))

    @functools.cached_property
    def top(self) -> int:
        """
        Returns:
            The line of the first section, one past the last line without any.
        """
        place = self.greeting[1]
        return self.blocks[place].row if place < len(self.blocks) else len(self.lines) + 1

    @functools.cached_property
    def ends(self) -> list:
        return [*(block.row for block in self.blocks if block.kind == HEADING and block.level <= 2), len(self.lines) + 1]

    @functools.cached_property
    def linked(self) -> list:
        return sorted(((self.row(link.start), link) for link in self.marks.links), key=lambda placed: placed[0])

    def badges(self, pattern: str) -> list:
        """
        Args:
            pattern: What the address of a badge matches.

        Returns:
            Each image that is a badge.
        """
        addresses = {address for address in {image.source for image in self.marks.images} if re.search(pattern, address)}
        return [image for image in self.marks.images if image.source in addresses]

    def sections(self, emoji: str) -> list:
        """
        Args:
            emoji: The emoji that names a section.

        Returns:
            (first line, last line) of each section whose heading starts with
            it.
        """
        found = [row for row, text in self.headings if bare(text).startswith(bare(emoji))]
        return [(row, self.ends[bisect.bisect_right(self.ends, row)] - 1) for row in found]

    def links(self, first: int, last: int) -> list:
        return [link for _, link in within(self.linked, first, last)]

    def code_in(self, first: int, last: int) -> list:
        return [(words, lines) for _, words, lines in within(self.code, first, last)]

    def listed(self) -> bool:
        return any(block.kind == ITEM for block in self.blocks) or bool(table_rows(self.lines))


def within(placed: list, first: int, last: int) -> list:
    """
    Args:
        placed: Tuples that start with a line, sorted by it.
        first: The first wanted line.
        last: The last wanted line.

    Returns:
        Those of them on the lines between.
    """
    line = operator.itemgetter(0)
    return placed[bisect.bisect_left(placed, first, key=line) : bisect.bisect_right(placed, last, key=line)]


def page_of(snapshot) -> Page | None:
    """
    Args:
        snapshot: Snapshot of one side.

    Returns:
        The Page of the README at its root, read once, or None without one.
    """
    if NAME not in snapshot.document_cache:
        text = document_text(NAME, snapshot)
        snapshot.document_cache[NAME] = None if text is None else Page(text)
    return snapshot.document_cache[NAME]


def with_page(judge):
    """
    Args:
        judge: Function from the Page of the README, a reader of the rule's
            settings and the snapshot to its Found.

    Returns:
        The judge from_release() takes, silent without a README.
    """

    def check(snapshot, setting) -> list:
        page = page_of(snapshot)
        return [] if page is None else judge(page, setting, snapshot)

    return check
