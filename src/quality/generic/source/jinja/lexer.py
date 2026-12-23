import re
from dataclasses import dataclass

DATA, NAME, TEXT, INTEGER, FLOAT, END = "data", "name", "string", "integer", "float", "end of template"
VARIABLE_BEGIN, VARIABLE_END, BLOCK_BEGIN, BLOCK_END = "{{", "}}", "{%", "%}"
COMMENT_BEGIN = "{#"
CLOSING = {VARIABLE_BEGIN: VARIABLE_END, BLOCK_BEGIN: BLOCK_END}
NEWLINE = re.compile(r"\r\n|\r")
OPENING = re.compile(r"(\{\{|\{%|\{#)[-+]?")
COMMENT_END = re.compile(r"#\}")
RAW = re.compile(r"\{%[-+]?\s*raw\s*-?%\}")
RAW_END = re.compile(r"\{%[-+]?\s*endraw\s*[-+]?%\}")
TAG_END = {VARIABLE_BEGIN: re.compile(r"-?\}\}"), BLOCK_BEGIN: re.compile(r"[-+]?%\}")}
TOKEN = re.compile(
    r"""
    (?P<blank>\s+)
    |(?P<float>(?<!\.)(?:\d+_)*\d+(?:(?:\.(?:\d+_)*\d+)?e[+-]?(?:\d+_)*\d+|\.(?:\d+_)*\d+))
    |(?P<integer>0b(?:_?[01])+|0o(?:_?[0-7])+|0x(?:_?[\da-f])+|[1-9](?:_?\d)*|0(?:_?0)*)
    |(?P<name>(?:\w|[^\x00-\x7f\s])+)
    |(?P<string>'[^'\\]*(?:\\.[^'\\]*)*'|"[^"\\]*(?:\\.[^"\\]*)*")
    |(?P<operator>//|\*\*|[=!<>]=|[-+/*%~\[\](){}<>=.:|,;])
    """,
    re.X | re.S | re.I,
)
ESCAPE = re.compile(r"\\[xuUN]")
OPERATOR = "operator"
PAIRS = {"(": ")", "[": "]", "{": "}"}
CLOSED = frozenset(PAIRS.values())


class JinjaError(Exception):
    """
    Args:
        line: Line of the template, counted from 1, the syntax breaks on.
    """

    def __init__(self, line: int):
        super().__init__(f"line {line}")
        self.line = line


@dataclass(frozen=True)
class Token:
    """
    Args:
        kind: DATA, NAME, TEXT, INTEGER, FLOAT, END, a tag delimiter or an
            operator as it is spelled.
        value: The text of it.
        line: Its line, counted from 1.
    """

    kind: str
    value: str
    line: int


def tokens(source: str):
    """
    Args:
        source: Source of a template, its line breaks as `\\n`.

    Yields:
        Its tokens in order, blanks inside tags left out; a comment and a
        raw block are DATA.

    Raises:
        JinjaError: At a comment, raw block or text without its end, and at
            a character or bracket that belongs to no expression.
    """
    place, line = 0, 1
    for _ in range(len(source) + 1):
        opening = OPENING.search(source, place)
        end = len(source) if opening is None else opening.start()
        if end > place:
            yield Token(DATA, source[place:end], line)
            line += source.count("\n", place, end)
        if opening is None:
            return
        place = skipped(source, opening, line)
        if place is not None:
            yield Token(DATA, source[end:place], line)
            line += source.count("\n", end, place)
            continue
        yield Token(opening[1], opening[0], line)
        for place, found in inside(source, opening, line):
            yield found
            line = found.line


def skipped(source: str, opening: re.Match, line: int) -> int | None:
    """
    Args:
        source: Source of a template.
        opening: Match of what opens a tag.
        line: Its line.

    Returns:
        The place after the comment or raw block it starts, None where it
        starts neither.

    Raises:
        JinjaError: Where that has no end.
    """
    comment = opening[1] == COMMENT_BEGIN
    start = opening if comment else RAW.match(source, opening.start())
    if start is None:
        return None
    end = (COMMENT_END if comment else RAW_END).search(source, start.end())
    if end is None:
        raise JinjaError(line + start[0].count("\n"))
    return end.end()


def inside(source: str, opening: re.Match, line: int):
    """
    Args:
        source: Source of a template.
        opening: Match of the `{{` or `{%` that opens a tag.
        line: Its line.

    Yields:
        (place behind it, token) per token of the tag up to its end, the
        last one again with the place where the text goes on.

    Raises:
        JinjaError: As for tokens().
    """
    place, closing, brackets, last = opening.end(), TAG_END[opening[1]], [], line
    while place < len(source):
        end = closing.match(source, place) if not brackets else None
        if end is not None:
            yield end.end(), Token(CLOSING[opening[1]], end[0], line)
            return
        found = TOKEN.match(source, place)
        if found is None:
            raise JinjaError(line)
        place = found.end()
        if found.lastgroup != "blank":
            yield place, checked(found, line, brackets)
            last = line
        line += found[0].count("\n")
    yield place, Token(END, "", last)


def checked(found: re.Match, line: int, brackets: list) -> Token:
    """
    Args:
        found: Match of TOKEN.
        line: Its line.
        brackets: The closing brackets still expected, brought up to date.

    Returns:
        The token.

    Raises:
        JinjaError: Where a bracket closes no other, a name is no
            identifier, or a text holds a broken escape.
    """
    kind, text = found.lastgroup, found[0]
    if text in PAIRS:
        brackets.append(PAIRS[text])
    elif text in CLOSED and (not brackets or brackets.pop() != text):
        raise JinjaError(line)
    if (kind == NAME and not text.isidentifier()) or (kind == TEXT and not decodes(text)):
        raise JinjaError(line)
    return Token(text if kind == OPERATOR else kind, text, line)


def decodes(text: str) -> bool:
    if ESCAPE.search(text) is None:
        return True
    try:
        text.encode("ascii", "backslashreplace").decode("unicode-escape")
    except UnicodeDecodeError:
        return False
    return True
