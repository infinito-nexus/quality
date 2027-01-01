import re
from dataclasses import dataclass

from quality.generic.documents.anchors import HTML_HEADING, UNDERLINE, atx_text
from quality.generic.documents.inline import Reader
from quality.generic.documents.markup.links import DEFINED
from quality.kinds import blank_spans

HEADING = "heading"
ITEM = "item"
PARAGRAPH = "paragraph"
QUOTED = re.compile(r"[ \t]*(?:>[ \t]?)+")
LISTED = re.compile(r"([ \t]*)(?:[-*+]|\d{1,9}[.)])(?:[ \t]+|$)")
RULER = re.compile(r"[ \t]*(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})")
ALERT = re.compile(r"[ \t]*\[![A-Za-z]+\][ \t]*")
WORDLESS = (RULER, ALERT)
BOUNDARY = re.compile(r"</?(?:p|div|center|details|summary|picture|blockquote|section)\b[^<>]*>", re.IGNORECASE)
ELEMENT_ITEM = re.compile(r"</?(?:li|ul|ol)\b[^<>]*>", re.IGNORECASE)
TABLE_EDGE = re.compile(r"<(/?)table\b[^<>]*>", re.IGNORECASE)
STARTED = re.compile(r" {0,3}(?:#{1,6}(?:[ \t]|$)|(?:[-*+]|\d{1,9}[.)])[ \t])")
PIPE = "|"
DASH = "-"
RULE_MARKS = frozenset("|-: \t")
CODE_INDENT = ("    ", "\t")
ADDRESS = re.compile(r"<?\bhttps?://[^\s<>]+>?")
EMPHASIS = re.compile(r"\*+|~~")


@dataclass(frozen=True)
class Block:
    """
    Args:
        kind: HEADING, ITEM or PARAGRAPH.
        row: Its first line.
        text: Its Markdown.
        level: Level of a heading, columns before the mark of an item, else 0.
    """

    kind: str
    row: int
    text: str
    level: int


def visible(text: str, labels: frozenset) -> str:
    """
    Args:
        text: Markdown of one block, its code blanked.
        labels: Lower-case labels of the document's reference definitions.

    Returns:
        What a page shows of it, each run of blanks as one: no picture, no
        tag, no mark of an emphasis and no address.
    """
    return " ".join(EMPHASIS.sub("", ADDRESS.sub(" ", Reader(labels).read(text))).split())


def table_rule(line: str) -> bool:
    return PIPE in line and DASH in line and RULE_MARKS.issuperset(line)


def table_rows(lines: list) -> set:
    """
    Args:
        lines: The lines of a document, those of its code empty.

    Returns:
        The number of every line of its tables, written with `|` or as HTML.
        A heading or a list item ends the first kind.
    """
    rows = element_rows(lines)
    inside = False
    for number, line in enumerate(lines, start=1):
        if number > 1 and PIPE in lines[number - 2] and table_rule(line):
            rows |= {number - 1, number}
            inside = True
        elif inside and line.strip() and not STARTED.match(line):
            rows.add(number)
        else:
            inside = False
    return rows


def element_rows(lines: list) -> set:
    """
    Args:
        lines: As for table_rows().

    Returns:
        The number of every line of its HTML tables.
    """
    rows = set()
    depth = 0
    for number, line in enumerate(lines, start=1):
        edges = TABLE_EDGE.findall(line)
        if edges or depth:
            rows.add(number)
            depth = max(depth + sum(-1 if edge else 1 for edge in edges), 0)
    return rows


def element_headings(lines: list) -> tuple:
    """
    Args:
        lines: The lines of a document, those of its code empty.

    Returns:
        The Block of each `<h1>` to `<h6>` and the lines with those elements
        blanked.
    """
    text = "\n".join(lines)
    if "<" not in text:
        return [], lines
    found = []
    spans = []
    opening = None
    row = 1
    position = 0
    for tag in HTML_HEADING.finditer(text):
        if not tag[1]:
            opening = tag
        elif opening is not None:
            row += text.count("\n", position, opening.start())
            position = opening.start()
            found.append(Block(HEADING, row, text[opening.end() : tag.start()], int(opening[0][2])))
            spans.append((opening.start(), tag.end()))
            opening = None
    return found, blank_spans(text, spans).split("\n")


def wordless(line: str) -> bool:
    return not line.strip() or DEFINED.match(line) is not None or any(form.fullmatch(line) for form in WORDLESS)


class Builder:
    """
    Attributes:
        blocks: Every Block closed so far.
    """

    def __init__(self):
        self.blocks = []
        self.close()

    def close(self) -> None:
        if getattr(self, "parts", None):
            self.blocks.append(Block(self.kind, self.row, "\n".join(self.parts), self.level))
        self.kind, self.row, self.level, self.parts = PARAGRAPH, None, 0, []

    def heading(self, row: int, text: str, level: int) -> None:
        self.close()
        self.blocks.append(Block(HEADING, row, text, level))

    def item(self, row: int, text: str, level: int) -> None:
        self.close()
        self.kind, self.row, self.level, self.parts = ITEM, row, level, [text]

    def underlined(self, line: str) -> bool:
        """
        Args:
            line: A line of `=` or `-`.

        Returns:
            Whether it makes a heading of the paragraph above it, which is
            then closed.
        """
        if self.kind != PARAGRAPH or not self.parts:
            return False
        row, text = self.row, "\n".join(self.parts)
        self.parts = []
        self.heading(row, text, 1 if line.lstrip().startswith("=") else 2)
        return True

    def indented_code(self, line: str) -> bool:
        listed = bool(self.blocks) and self.blocks[-1].kind == ITEM
        return not self.parts and not listed and line.startswith(CODE_INDENT)

    def add(self, row: int, line: str) -> None:
        if self.indented_code(line):
            return
        text = atx_text(line.strip(" \t"))
        listed = LISTED.match(line)
        if text is not None:
            self.heading(row, text, len(line.strip(" \t")) - len(line.strip(" \t").lstrip("#")))
        elif UNDERLINE.fullmatch(line.strip(" \t")) and self.underlined(line):
            return
        elif wordless(line):
            self.close()
        elif listed:
            self.item(row, line[listed.end() :], len(listed[1].expandtabs(4)))
        else:
            self.row = row if self.row is None else self.row
            self.parts.append(line.strip(" \t"))


def blocks_of(lines: list) -> list:
    """
    Args:
        lines: The lines of a document, code and comments blanked.

    Returns:
        Its headings, list items and paragraphs in document order, tables
        left out.
    """
    bare = [line[QUOTED.match(line).end() :] if QUOTED.match(line) else line for line in lines]
    tables = table_rows(bare)
    headings, rest = element_headings(bare)
    builder = Builder()
    for row, line in enumerate(rest, start=1):
        if row in tables:
            builder.close()
        else:
            add_line(builder, row, line)
    builder.close()
    return sorted([*headings, *builder.blocks], key=lambda block: block.row)


def add_line(builder: Builder, row: int, line: str) -> None:
    """
    Args:
        builder: Gains the line.
        row: Its number.
        line: A line, whose HTML may end one paragraph and start the next.
    """
    if "<" not in line:
        builder.add(row, line)
        return
    for place, piece in enumerate(BOUNDARY.split(line)):
        if place:
            builder.close()
        for depth, part in enumerate(ELEMENT_ITEM.split(piece)):
            if depth and part.strip():
                builder.item(row, part, 0)
            elif depth:
                builder.close()
            elif part.strip() or not place:
                builder.add(row, part)
