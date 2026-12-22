import bisect
import html
import re
import unicodedata

RUN = re.compile(r"`+")
OPENER = re.compile(r"\\[\\`]|(?P<ticks>`+)")
LITERAL = "\0"
EDGE = "\1"
MASKS = (LITERAL, EDGE)
UNDERSCORE = "_"
DESTINATION = r"\([ \t]*(?:<[^<>]*>|[^\s()<]*(?:\([^\s()]*\)[^\s()]*)*)(?:\s+(?:\"[^\"]*\"|'[^']*'))?[ \t]*\)"
TAG = r"(?P<tag></?[A-Za-z][A-Za-z0-9-]*(?:[\s/][^<>]*)?>|<!--[^<>]*-->)"
ENTITY = r"(?P<entity>&(?:\#\d{1,7}|\#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});)"
TOKEN = re.compile(
    r"\\(?P<escaped>[!-/:-@\[-`{-~])"
    r"|(?P<ticks>`+)"
    rf"|{TAG}|{ENTITY}"
    r"|(?P<opening>!?\[)"
    rf"|\](?P<target>{DESTINATION}|\[(?P<label>[^\[\]]*)\])?"
)
DELIMITERS = re.compile("_+")
MARKUP = re.compile(rf"{TAG}|{ENTITY}")
TEMPLATE = re.compile(r"\{\{|\{%|<%")


class Spans:
    """
    Args:
        text: One paragraph.
    """

    def __init__(self, text: str):
        self.starts = {}
        for found in RUN.finditer(text):
            self.starts.setdefault(len(found[0]), []).append(found.start())

    def closing(self, start: int, length: int) -> int | None:
        """
        Args:
            start: Offset behind an opening run of backticks.
            length: Backticks in that run.

        Returns:
            Offset of the next run of the same length, or None without one.
        """
        known = self.starts.get(length, [])
        index = bisect.bisect_left(known, start)
        return known[index] if index < len(known) else None


def code_ranges(text: str) -> list:
    """
    Args:
        text: One paragraph.

    Returns:
        (start, end) of every code span, its backticks included. A backtick
        behind a backslash opens none.
    """
    spans = Spans(text)
    found = []
    position = 0
    while mark := OPENER.search(text, position):
        ticks = mark["ticks"]
        end = spans.closing(mark.end(), len(ticks)) if ticks else None
        position = mark.end() if end is None else end + len(ticks)
        found += [] if end is None else [(mark.start(), position)]
    return found


class Reader:
    """
    Args:
        labels: Lower-case labels of the document's reference definitions.

    Attributes:
        templated: Whether a template fills in a part of a text read so far.
    """

    def __init__(self, labels: frozenset):
        self.labels = labels
        self.templated = False

    def read(self, text: str) -> str:
        """
        Args:
            text: Inline Markdown of one heading.

        Returns:
            The text GitHub shows for it: links and code spans reduced to
            their text, images and tags left out, entities decoded and the
            underscores of an emphasis dropped.
        """
        self.parts = []
        self.opened = []
        self.bracket = 0
        spans = Spans(text)
        position = 0
        while found := TOKEN.search(text, position):
            self.plain(text[position : found.start()])
            position = found.end()
            if found["ticks"]:
                position = self.code(text, found, spans)
            else:
                self.token(found)
        self.plain(text[position:])
        return emphasis_free("".join(self.parts)).replace(LITERAL, UNDERSCORE).replace(EDGE, "")

    def plain(self, piece: str) -> None:
        self.templated = self.templated or TEMPLATE.search(piece) is not None
        self.parts.append(piece)

    def literal(self, piece: str) -> None:
        self.parts.append(piece.replace(UNDERSCORE, LITERAL))

    def code(self, text: str, found: re.Match, spans: Spans) -> int:
        end = spans.closing(found.end(), len(found["ticks"]))
        if end is None:
            return found.end()
        shown = text[found.end() : end]
        padded = shown[:1] == shown[-1:] == " " and not shown.isspace()
        self.literal(f"{EDGE}{shown[1:-1] if padded else shown}{EDGE}")
        return end + len(found["ticks"])

    def token(self, found: re.Match) -> None:
        self.parts.append(EDGE)
        if found["escaped"]:
            self.literal(found["escaped"])
        elif found["entity"]:
            self.literal(html.unescape(found["entity"]))
        elif found["opening"]:
            self.opened.append((len(self.parts), found["opening"] == "!["))
            self.bracket = len(self.parts)
        elif not found["tag"]:
            self.closed(found["target"], found["label"])

    def closed(self, target: str | None, label: str | None) -> None:
        if not self.opened:
            self.plain(target or "")
            return
        start, image = self.opened.pop()
        inline = target is not None and label is None
        shown = "".join(self.parts[start:-1]) if self.bracket == start else ""
        if not inline and (label or shown).strip().lower() not in self.labels:
            self.plain(target or "")
        elif image:
            del self.parts[start:]
        self.parts.append(EDGE)
        self.bracket = len(self.parts)


def html_text(content: str) -> str:
    """
    Args:
        content: Content of an HTML element, in which Markdown means nothing.

    Returns:
        The text a browser shows for it.
    """
    return MARKUP.sub(lambda found: html.unescape(found["entity"] or ""), content)


def part_of_word(char: str) -> bool:
    """
    Args:
        char: A single character.

    Returns:
        Whether it is neither a space nor a mark such as a comma.
    """
    return not (char.isspace() or char in MASKS or unicodedata.category(char)[0] in "PS")


def flanks(before: str, after: str) -> tuple:
    """
    Args:
        before: Character in front of a run of underscores, a space at the
            start.
        after: Character behind it, a space at the end.

    Returns:
        Whether the run may open and whether it may close an emphasis, by the
        rules of CommonMark.
    """
    return not (part_of_word(before) or after.isspace()), not (part_of_word(after) or before.isspace())


def unpaired(runs: list) -> list:
    """
    Args:
        runs: Per run of underscores its length and what flanks() says of it.

    Returns:
        Per run how many of its underscores neither open nor close an
        emphasis.
    """
    left = [length for length, _, _ in runs]
    openers = []
    for index, (_, opens, closes) in enumerate(runs):
        while closes and left[index] and openers:
            used = min(left[index], left[openers[-1]])
            left[index] -= used
            left[openers[-1]] -= used
            if not left[openers[-1]]:
                openers.pop()
        if opens and left[index]:
            openers.append(index)
    return left


def emphasis_free(text: str) -> str:
    """
    Args:
        text: Text whose literal underscores are masked.

    Returns:
        The text without the underscores that open and close an emphasis.
    """
    padded = f" {text} "
    runs = list(DELIMITERS.finditer(padded))
    left = iter(unpaired([(len(found[0]), *flanks(padded[found.start() - 1], padded[found.end()])) for found in runs]))
    return DELIMITERS.sub(lambda _: UNDERSCORE * next(left), padded)[1:-1]
