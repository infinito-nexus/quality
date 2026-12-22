import bisect
import re
from dataclasses import dataclass

from quality.kinds import QUOTES, Reach, blank_spans, mask_jinja

TAG = re.compile(
    r"""<!--(?:-?>|.*?(?:--!?>|\Z))|<(?P<name>[A-Za-z][\w:.-]*+)(?P<attributes>(?:"[^"]*+"|'[^']*+'|[^'">]++)*+)>""",
    re.S,
)
OPENING = re.compile(r"<(?:(?P<comment>!--)|[A-Za-z])")
TAG_END = re.compile(">")
ATTRIBUTE = re.compile(
    r"""(?P<name>[^\s"'<>/=]+)(?:\s*=\s*(?:"(?P<double>[^"]*)"|'(?P<single>[^']*)'|(?P<bare>[^\s"'<>`]+)))?"""
)
VALUE_GROUPS = ("double", "single", "bare")
SERVER_CODE = re.compile(r"<\?.*?(?:\?>|\Z)|<%.*?(?:%>|\Z)", re.S)
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
BACKTICKS = re.compile(r"`+")
PARAGRAPH_BREAK = re.compile(r"\n(?=[ \t]*+\n)")
LINE_CONTENT = re.compile(r"[^\r\n]")
LINE_BREAK = re.compile(r"\n")
SCRIPT = "script"
STYLE = "style"
CLOSERS = {name: re.compile(rf"</{name}(?=[\s/>]|\Z)", re.I) for name in (SCRIPT, STYLE)}
STRING = r""""(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?|`(?:\\.|[^`\\])*`?|\burl\([ \t]*(?![\s"'])[^)\n]*"""
REGEX = r"(?:^(?![ \t]*/[ \t])|(?<=[(,=:\[!&|?{};>])|(?<=\breturn)|(?<=\bcase))[ \t]*/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]?|[^/\\\[\n])+/?"
COMMENTS = re.compile(rf"^[ \t]*//[^\n]*|/\*.*?(?:\*/|\Z)|<!--[^\n]*|^[ \t]*--!?>[^\n]*|(?P<code>//[^\n]*|{STRING}|{REGEX})", re.S | re.M)
SELF_CLOSING = "/"
SOURCE = "src"
TYPE = "type"
SEMICOLON = ";"
HANDLER = re.compile(r"on[a-z]+")
JAVASCRIPT_TYPES = frozenset(
    {
        "",
        "module",
        "application/ecmascript",
        "application/javascript",
        "application/x-ecmascript",
        "application/x-javascript",
        "text/ecmascript",
        "text/javascript",
        "text/javascript1.0",
        "text/javascript1.1",
        "text/javascript1.2",
        "text/javascript1.3",
        "text/javascript1.4",
        "text/javascript1.5",
        "text/jscript",
        "text/livescript",
        "text/x-ecmascript",
        "text/x-javascript",
    }
)


@dataclass(frozen=True)
class Attribute:
    """
    Args:
        name: Its name in lowercase.
        line: Line its name stands on, counted from 1.
        value: Its value as the file spells it, quotes dropped, or None
            where it has none.
    """

    name: str
    line: int
    value: str | None


@dataclass(frozen=True)
class Element:
    """
    Args:
        name: Its tag name in lowercase.
        line: Line of its opening `<`, counted from 1.
        attributes: Its Attribute entries in file order.
        body: For a script or style element, its text up to the closing
            tag or the end of the file; else None.
    """

    name: str
    line: int
    attributes: tuple
    body: str | None

    def attribute(self, name: str) -> Attribute | None:
        return next((item for item in self.attributes if item.name == name), None)


def structure(text: str, template: bool, prose: bool) -> str:
    """
    Args:
        text: Content of a markup file.
        template: Whether the file is a template whose `{{ }}`, `{% %}`
            and `{# #}` tags a parser must not read.
        prose: Whether the file is Markdown, whose fenced code blocks and
            code spans show markup instead of holding it.

    Returns:
        The text with every span no markup parser reads blanked to spaces
        at the same offsets: those tags, `<? ?>` and `<% %>` server code
        and, in prose, code blocks and spans.
    """
    masked = blanked(SERVER_CODE, mask_jinja(text) if template else text)
    if not prose:
        return masked
    fenced = blank_fences(masked)
    return blank_spans(fenced, code_spans(fenced))


def blanked(pattern: re.Pattern, text: str) -> str:
    return pattern.sub(lambda found: LINE_CONTENT.sub(" ", found.group()), text)


def code_spans(text: str) -> list:
    """
    Args:
        text: Markdown text.

    Returns:
        (start, end) of every code span in file order: a run of backticks,
        at least one character, and the next run of the same length in
        the same paragraph. A run without one opens nothing.
    """
    breaks = [found.start() for found in PARAGRAPH_BREAK.finditer(text)]
    runs = [(found.span(), bisect.bisect_left(breaks, found.start())) for found in BACKTICKS.finditer(text)]
    closers = [None] * len(runs)
    later = {}
    for index in range(len(runs) - 1, -1, -1):
        (start, end), paragraph = runs[index]
        closers[index] = later.get((paragraph, end - start))
        later[(paragraph, end - start)] = index
    found = []
    index = 0
    while index < len(runs):
        if closers[index] is None:
            index += 1
            continue
        found.append((runs[index][0][0], runs[closers[index]][0][1]))
        index = closers[index] + 1
    return found


def blank_fences(text: str) -> str:
    kept = []
    fence = None
    for line in text.split("\n"):
        mark = FENCE.match(line)
        inside = fence
        if fence is None:
            fence = mark[1] if mark else None
        elif mark and mark[1].startswith(fence) and not line[mark.end() :].strip():
            fence = None
        kept.append(LINE_CONTENT.sub(" ", line) if inside or fence else line)
    return "\n".join(kept)


class Tags:
    """
    Args:
        parsed: Text as structure() returns it.
    """

    def __init__(self, parsed: str):
        self.parsed = parsed
        self.reach = None

    def search(self, position: int) -> re.Match | None:
        """
        Args:
            position: Offset to search from.

        Returns:
            The match TAG.search finds there. Once a tag fails to close, a
            Reach tells which later openings close, so no text costs a scan
            per opening.
        """
        while (opening := OPENING.search(self.parsed, position)) is not None:
            start = opening.start()
            if self.reach is None or opening["comment"] or self.reach.end(start) is not None:
                tag = TAG.match(self.parsed, start)
                if tag is not None:
                    return tag
                self.reach = self.reach or Reach(self.parsed, TAG_END, QUOTES, escapes=False)
            position = start + 1
        return None


def elements(text: str, parsed: str) -> list:
    """
    Args:
        text: Content of a markup file.
        parsed: The same content as structure() returns it.

    Returns:
        One Element per opening tag outside a comment, in file order. Tags
        are found in the parsed text; names, values and bodies are read
        from the text itself, so a template tag inside them counts as text.
    """
    starts = [0, *(found.end() for found in LINE_BREAK.finditer(parsed))]
    tags = Tags(parsed)
    found = []
    position = 0
    while (tag := tags.search(position)) is not None:
        position = tag.end()
        if tag["name"] is None:
            continue
        name = tag["name"].lower()
        body = None
        if name in CLOSERS and not tag["attributes"].rstrip().endswith(SELF_CLOSING):
            closer = CLOSERS[name].search(parsed, position)
            end = len(parsed) if closer is None else closer.start()
            body, position = text[position:end], end
        found.append(Element(name, bisect.bisect_right(starts, tag.start()), attributes(text, tag, starts), body))
    return found


def attributes(text: str, tag: re.Match, starts: list) -> tuple:
    base = tag.start("attributes")
    found = []
    for item in ATTRIBUTE.finditer(tag["attributes"]):
        group = next((key for key in VALUE_GROUPS if item[key] is not None), None)
        value = None if group is None else text[base + item.start(group) : base + item.end(group)]
        found.append(Attribute(item["name"].lower(), bisect.bisect_right(starts, base + item.start()), value))
    return tuple(found)


def measured(element: Element) -> bool:
    """
    Args:
        element: One element of a markup file.

    Returns:
        True for a style element and for a script element the browser
        runs: no `src`, and a `type` that is absent, empty, `module` or a
        JavaScript MIME type of the HTML standard. A data island such as
        `application/json` or `importmap` is never measured.
    """
    if element.body is None:
        return False
    if element.name == STYLE:
        return True
    if element.attribute(SOURCE) is not None:
        return False
    kind = element.attribute(TYPE)
    essence = "" if kind is None or kind.value is None else kind.value.split(SEMICOLON)[0].strip().lower()
    return essence in JAVASCRIPT_TYPES


def block_size(element: Element) -> tuple:
    """
    Args:
        element: A script or style element with a body.

    Returns:
        (lines, characters) of its body: the lines left once blank lines,
        comment-only lines (`//`), `/* */` comments and `<!--` up to the
        line end are dropped, and the characters of those lines without their
        leading and trailing blanks. A comment mark inside a string, a
        `url()` or a regex literal opens no comment; a `/` opens a regex
        literal after `return`, `case`, an opening bracket, a brace or an
        operator other than `+`, `-`, `*` and `%`, and at the start of a
        line where no blank follows it.
    """
    code = COMMENTS.sub(lambda found: found["code"] or "\n" * found.group().count("\n"), element.body)
    lines = [line.strip() for line in code.split("\n") if line.strip()]
    return len(lines), sum(len(line) for line in lines)


def declarations(value: str) -> int:
    return sum(1 for piece in value.split(SEMICOLON) if piece.strip())


def handler(attribute: Attribute) -> bool:
    return attribute.value is not None and HANDLER.fullmatch(attribute.name) is not None
