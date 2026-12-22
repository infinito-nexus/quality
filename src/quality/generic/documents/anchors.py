import posixpath
import re
import unicodedata
from urllib.parse import unquote

from quality.generic.documents.inline import Reader
from quality.generic.markdown import SKIPPED, link_targets, prose_lines, resolved, standing

SUFFIX = ".md"
CONTAINER = re.compile(r"(?:[ \t]*(?:>|[-*+][ \t]|\d{1,9}[.)][ \t]))*[ \t]*")
HEADING = re.compile(r"#{1,6}(?:[ \t]+|$)")
UNDERLINE = re.compile(r"(?:=+|-+)[ \t]*$")
DEFINITION = re.compile(r"\[([^\[\]]+)\]:")
HTML_HEADING = re.compile(r"<(/?)[hH][1-6](?:\s[^<>]*)?>")
TAG = re.compile(r"<[A-Za-z][^<>]*>")
NAMED = re.compile(r"(?<![\w-])(?:id|name)\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s\"'>]+))", re.IGNORECASE)
LINE_ANCHOR = re.compile(r"L\d+(?:C\d+)?(?:-L?\d+(?:C\d+)?)?")
PREFIX = "user-content-"
PAGE = frozenset({"", "top", "readme"})
FILLED = re.compile(r"[{}<>$*]|^:~:")
JOINERS = "\u200c\u200d"
LETTER_SYMBOLS = ((0x24B6, 0x24E9), (0x1F130, 0x1F149), (0x1F150, 0x1F169), (0x1F170, 0x1F189))


def lowered(text: str) -> str:
    return "".join(char.lower() for char in text)


def in_word(char: str) -> bool:
    category = unicodedata.category(char)
    return category[0] in "LM" or category in ("Nd", "Nl", "Pc") or char in JOINERS or any(low <= ord(char) <= high for low, high in LETTER_SYMBOLS)


def slug(shown: str) -> str:
    """
    Args:
        shown: Text of a heading as GitHub shows it.

    Returns:
        The anchor GitHub makes from it before it counts repetitions.
    """
    return "".join("-" if char == " " else char for char in lowered(shown) if char in " -" or in_word(char))


def atx_text(line: str) -> str | None:
    """
    Args:
        line: One line without the marks of its quote or list.

    Returns:
        The inline text of a `#` heading without its closing marks, or None
        for any other line.
    """
    opening = HEADING.match(line)
    if opening is None:
        return None
    text = line[opening.end() :].strip(" \t")
    bare = text.rstrip("#")
    return bare.rstrip(" \t") if not bare or bare[-1] in " \t" else text


def marked_headings(lines: list) -> list:
    """
    Args:
        lines: The lines of a document outside its code blocks.

    Returns:
        The inline text of each `#` heading and of each paragraph a line of
        `=` or `-` underlines, in document order.
    """
    found = []
    paragraph = []
    for raw in lines:
        line = raw[CONTAINER.match(raw).end() :]
        text = atx_text(line)
        if text is not None:
            found.append(text)
        elif paragraph and UNDERLINE.match(line):
            found.append("".join(paragraph))
        if text is None and line and not UNDERLINE.match(line):
            paragraph.append(line)
        else:
            paragraph = []
    return found


def html_headings(prose: str) -> list:
    """
    Args:
        prose: A document without its code blocks.

    Returns:
        The content of each `<h1>` to `<h6>` element.
    """
    found = []
    start = None
    for tag in HTML_HEADING.finditer(prose):
        if tag[1] and start is not None:
            found.append(prose[start : tag.start()].replace("_", "\\_"))
        start = None if tag[1] else tag.end()
    return found


class Numbered:
    """
    Attributes:
        names: Every anchor given so far.
    """

    def __init__(self):
        self.names = set()
        self.counts = {}

    def add(self, name: str) -> None:
        """
        Args:
            name: Anchor of a heading; one given before gets the next free
                number.
        """
        unique = name
        while unique in self.names:
            self.counts[name] = self.counts.get(name, 0) + 1  # nocheck: clean.default-value -- a name not counted yet starts at 0
            unique = f"{name}-{self.counts[name]}"
        self.names.add(unique)


def anchors(text: str) -> frozenset | None:
    """
    Args:
        text: A Markdown document.

    Returns:
        Every anchor a link may name in it, in lower case: those GitHub makes
        from its headings and the `id` and `name` of its tags. None where a
        template fills in a heading, so nobody knows its anchor.
    """
    lines = [line for _, line in prose_lines(text)]
    prose = "\n".join(lines)
    labels = frozenset(found[1].strip().lower() for found in map(DEFINITION.match, map(str.lstrip, lines)) if found)
    given = Numbered()
    for heading in marked_headings(lines) + html_headings(prose):
        reader = Reader(labels)
        given.add(slug(reader.read(heading)))
        if reader.templated:
            return None
    named = {value for tag in TAG.finditer(prose) for groups in NAMED.findall(tag[0]) for value in groups if value}
    return frozenset(given.names | {lowered(value) for value in named})


def fragment_of(target: str) -> str | None:
    """
    Args:
        target: Destination of a link.

    Returns:
        The anchor it names, decoded and in lower case, or None where it
        names none to look up: no fragment, the page itself, a line, or a
        placeholder.
    """
    fragment = unquote(target.partition("#")[2])
    if LINE_ANCHOR.fullmatch(fragment) or FILLED.search(fragment):
        return None
    name = lowered(fragment).removeprefix(PREFIX)
    return None if name in PAGE else name


def page_of(path: str, tree: tuple, index_pages: list) -> str:
    """
    Args:
        path: A repository path that stands, see markdown.standing().
        tree: The files and the folders of the repository.
        index_pages: File names that stand in for a folder.

    Returns:
        The file a link to it opens: the path, or the index page of a folder.
    """
    if path in tree[0]:
        return path
    return next(page for page in (posixpath.join(path, name) for name in index_pages) if page in tree[0])


def named_anchors(text: str, path: str, tree: tuple, index_pages: list) -> list:
    """
    Args:
        text: A Markdown document.
        path: Its path in the repository.
        tree: The files and the folders of the repository.
        index_pages: File names that stand in for a folder.

    Returns:
        (line, file, anchor) of each link that names an anchor in this or
        another Markdown file of the repository.
    """
    found = []
    for number, target in link_targets(text):
        name = fragment_of(target)
        file = target.partition("#")[0]
        if name is None or file.startswith(SKIPPED):
            continue
        place = resolved(posixpath.dirname(path), file) if file else path
        if standing(place, *tree, index_pages):
            page = page_of(place, tree, index_pages)
            if page.endswith(SUFFIX):
                found.append((number, page, name))
    return found


def lost_anchors(item, snapshot, tree: tuple, index_pages: list) -> list:
    """
    Args:
        item: Bound rule with the documents to check.
        snapshot: Snapshot of the whole tree or index.
        tree: The files and the folders of the repository.
        index_pages: File names that stand in for a folder.

    Returns:
        (document, line) of each link to an anchor its Markdown file does not
        hold. A document outside the item counts too where it links into one
        of the item's files, whose heading the change may have reworded.
    """
    checked = set(item.files)
    known = {}
    rows = []
    documents = [path for path in snapshot.paths() if path.endswith(SUFFIX)]
    snapshot.export(documents)
    for path in documents:
        for number, page, name in named_anchors(snapshot.data(path).decode("utf-8", "replace"), path, tree, index_pages):
            if page not in snapshot.files or not {path, page} & checked:
                continue
            if page not in known:
                known[page] = anchors(snapshot.data(page).decode("utf-8", "replace"))
            if known[page] is not None and name not in known[page]:
                rows.append((path, number))
    return rows
