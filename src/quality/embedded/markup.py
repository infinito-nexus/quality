import bisect
import re
from dataclasses import dataclass

from quality.kinds import mask_jinja

TAG = re.compile(r"""<!--(?:-?>|.*?(?:--!?>|\Z))|<(?P<name>[A-Za-z][\w:.-]*)(?P<attributes>(?:"[^"]*"|'[^']*'|[^'">])*)>""", re.S)
ATTRIBUTE = re.compile(
    r"""(?P<name>[^\s"'<>/=]+)(?:\s*=\s*(?:"(?P<double>[^"]*)"|'(?P<single>[^']*)'|(?P<bare>[^\s"'<>`]+)))?"""
)
VALUE_GROUPS = ("double", "single", "bare")
SERVER_CODE = re.compile(r"<\?.*?(?:\?>|\Z)|<%.*?(?:%>|\Z)", re.S)
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)(?:[^\n]|\n(?![ \t]*\n))+?(?<!`)\1(?!`)")
LINE_CONTENT = re.compile(r"[^\r\n]")
LINE_BREAK = re.compile(r"\n")
SCRIPT = "script"
STYLE = "style"
CLOSERS = {name: re.compile(rf"</{name}(?=[\s/>]|\Z)", re.I) for name in (SCRIPT, STYLE)}
COMMENTS = re.compile(r"^[ \t]*//[^\n]*|/\*.*?(?:\*/|\Z)|<!--[^\n]*|^[ \t]*--!?>[^\n]*", re.S | re.M)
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
    return blanked(CODE_SPAN, blank_fences(masked)) if prose else masked


def blanked(pattern: re.Pattern, text: str) -> str:
    return pattern.sub(lambda found: LINE_CONTENT.sub(" ", found.group()), text)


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
    found = []
    position = 0
    while (tag := TAG.search(parsed, position)) is not None:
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
        leading and trailing blanks.
    """
    code = COMMENTS.sub(lambda found: "\n" * found.group().count("\n"), element.body)
    lines = [line.strip() for line in code.split("\n") if line.strip()]
    return len(lines), sum(len(line) for line in lines)


def declarations(value: str) -> int:
    return sum(1 for piece in value.split(SEMICOLON) if piece.strip())


def handler(attribute: Attribute) -> bool:
    return attribute.value is not None and HANDLER.fullmatch(attribute.name) is not None
