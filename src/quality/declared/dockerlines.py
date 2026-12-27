import re
from bisect import bisect_right
from collections import deque
from itertools import accumulate, takewhile
from typing import NamedTuple

from quality.kinds import jinja_tags

BACKSLASH = "\\"
WORD = re.compile(r"""(?:[^\s"'\\]|\\.?|"(?:[^"\\]|\\.)*"|'[^']*')+|["']""", re.DOTALL)
QUOTES = ('"', "'")
QUOTED = re.compile(r"""'(?P<single>[^']*)'|"(?P<double>(?:[^"\\]|\\.)*)"|\\(?P<escaped>.?)""", re.DOTALL)
ESCAPED = re.compile(r"""\\(["$\\])""")
HEREDOC = re.compile(r"\d*<<(?!-\Z)(?P<dash>-?)(?P<delimiter>[^<]+)", re.DOTALL)
HEREDOC_INSTRUCTION = re.compile(r"^\s*(?:ONBUILD\s+)?(?:RUN|COPY|ADD)(?:\s|$)", re.IGNORECASE)
COMMENT = re.compile(r"^\s*#")
DIRECTIVE = re.compile(r"^[ \t]*#[ \t]*(?P<name>syntax|escape|check)[ \t]*=[ \t]*(?P<value>\S.*)$", re.IGNORECASE)
CONTINUED = {mark: re.compile(rf"(?<!{re.escape(mark)}){re.escape(mark)}[ \t]*\r?$") for mark in (BACKSLASH, "`")}
OUTPUT = "{{"


class Line(NamedTuple):
    """
    Attributes:
        row: Its number.
        text: The line, Jinja masked in a template.
        offset: Offset of its first character in the text.
        filled: Whether a template writes an output here.
    """

    row: int
    text: str
    offset: int
    filled: bool

    def empty(self) -> bool:
        """
        Returns:
            Whether the built file holds nothing here, which a line with the
            output of a template does not promise.
        """
        return not self.text.strip() and not self.filled


def continued(lines: list) -> re.Pattern:
    """
    Args:
        lines: The lines of a Dockerfile.

    Returns:
        What ends a line that goes on in the next one: a single escape
        character, the backslash or the one an `escape` directive names. A
        directive counts only above every other line.
    """
    directives = takewhile(bool, map(DIRECTIVE.match, lines))
    named = [found["value"].rstrip() for found in directives if found["name"].lower() == "escape"]
    return next(CONTINUED[mark] for mark in [*named[:1], BACKSLASH] if mark in CONTINUED)


def instructions(masked: str, original: str) -> list:
    """
    Args:
        masked: Text of a Dockerfile, a template's Jinja masked.
        original: The text before it was masked.

    Returns:
        (row of its first line, text, offset of its first character) per
        instruction. Lines an escape character continues form one text in
        which that character, the line break and the comment and empty lines
        inside the instruction are blanked, so every character keeps its
        offset. Comment lines outside an instruction and heredoc bodies are
        left out.
    """
    lines = masked.split("\n")
    offsets = list(accumulate((len(line) + 1 for line in lines[:-1]), initial=0))
    filled = set() if masked == original else output_rows(original, offsets)
    ends = continued(lines)
    found = []
    bodies = deque()
    pending = None
    for row, (text, offset) in enumerate(zip(lines, offsets, strict=True), start=1):
        bodies, pending, done = next_line(bodies, pending, Line(row, text, offset, row in filled), ends)
        found += done
    return found if pending is None else [*found, (pending[0], "".join(pending[1]), pending[2])]


def output_rows(original: str, offsets: list) -> set:
    """
    Args:
        original: Text of a template.
        offsets: Offset of each line's first character.

    Returns:
        The numbers of the lines an output tag stands on.
    """
    outputs = [span for span in jinja_tags(original) if original.startswith(OUTPUT, span[0])]
    return {row for start, end in outputs for row in range(bisect_right(offsets, start), bisect_right(offsets, end - 1) + 1)}


def next_line(bodies: deque, pending: tuple | None, line: Line, ends: re.Pattern) -> tuple:
    """
    Args:
        bodies: (delimiter, tab-stripping) of the heredocs still open, the
            next one first.
        pending: (row, parts of its text, offset) of an instruction that
            goes on, or None.
        line: The line to read.
        ends: See continued().

    Returns:
        (bodies, pending, finished instructions) after the line.
    """
    if bodies:
        if closes(line.text, *bodies[0]):
            bodies.popleft()
        return bodies, pending, []
    if COMMENT.match(line.text) or (pending is not None and line.empty()):
        if pending is not None:
            pending[1].append(" " * (len(line.text) + 1))
        return bodies, pending, []
    first, parts, start = (line.row, [], line.offset) if pending is None else pending
    tail = ends.search(line.text)
    if tail is not None:
        parts.append(line.text[: tail.start()] + " " * (len(tail.group()) + 1))
        return bodies, (first, parts, start), []
    text = "".join([*parts, line.text])
    return deque(heredocs(text)), None, [(first, text, start)]


def heredocs(text: str) -> list:
    """
    Args:
        text: One whole instruction.

    Returns:
        (delimiter, tab-stripping) of the heredocs it opens, in order,
        tab-stripping true for `<<-`. Only RUN, COPY and ADD take heredocs,
        also under ONBUILD, and only as a shell word of its own: `<<EOF` in
        a quoted text or in any other instruction is text, and an
        instruction with an open quote opens none, nor does an empty
        delimiter such as `<<''`.
    """
    if HEREDOC_INSTRUCTION.match(text) is None:
        return []
    words = WORD.findall(text)
    if any(quote in words for quote in QUOTES):
        return []
    opened = filter(None, map(HEREDOC.fullmatch, words))
    named = [(QUOTED.sub(unquoted, match["delimiter"]), match["dash"] == "-") for match in opened]
    return [(delimiter, tabs) for delimiter, tabs in named if delimiter]


def unquoted(found: re.Match) -> str:
    """
    Args:
        found: A quoted text or an escaped character of a shell word.

    Returns:
        What the word holds for it.
    """
    if found["double"] is not None:
        return ESCAPED.sub(r"\1", found["double"])
    return found["escaped"] if found["single"] is None else found["single"]


def closes(line: str, delimiter: str, strip_tabs: bool) -> bool:
    """
    Args:
        line: A line inside a heredoc body.
        delimiter: The heredoc's delimiter.
        strip_tabs: Whether the heredoc opened with `<<-`.

    Returns:
        Whether the line ends the body: the delimiter exactly, after leading
        tabs only for `<<-` and a CRLF line end's carriage return; an
        indented delimiter is body text.
    """
    text = line.removesuffix("\r")
    return (text.lstrip("\t") if strip_tabs else text) == delimiter
