import html
import re
from dataclasses import dataclass, replace

from quality.generic.documents.inline import DESTINATION
from quality.generic.markdown import destination

DEFINED = re.compile(r"(?m)^ {0,3}\[([^\[\]]+)\]:[ \t]*(\S+)")
MARK = re.compile(
    r"\\."
    r"|(?P<open>!?\[)"
    rf"|\](?P<target>{DESTINATION}|\[(?P<label>[^\[\]]*)\])?"
    r"|<(?P<end>/?)(?P<tag>a|img)\b(?P<attributes>[^<>]*)>",
    re.IGNORECASE,
)
LABEL = 999
SECURE = "https://"
ATTRIBUTE = re.compile(r"(?<![\w-])(src|alt|href)\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s\"'>]+))", re.IGNORECASE)


@dataclass(frozen=True)
class Image:
    """
    Args:
        start: Offset of the image in the text.
        end: Offset behind it.
        source: Address of the picture.
        alt: The text that stands in for it.
        link: Where a click leads, None for a picture without a link.
    """

    start: int
    end: int
    source: str
    alt: str
    link: str | None


@dataclass(frozen=True)
class Link:
    """
    Args:
        start: Offset of the link in the text.
        end: Offset behind it.
        text: What stands between its brackets, as written.
        target: Its address.
    """

    start: int
    end: int
    text: str
    target: str


def definitions(text: str) -> dict:
    """
    Args:
        text: Markdown without its code.

    Returns:
        Label in lower case to the address of each reference definition, the
        first one of a label.
    """
    return {label.strip().lower(): address.strip("<>") for label, address in reversed(DEFINED.findall(text))}


def attributes_of(raw: str) -> dict:
    return {name.lower(): html.unescape("".join(values)) for name, *values in ATTRIBUTE.findall(raw)}


class Marks:
    """
    Args:
        text: Markdown without its code and comments.
        defined: The definitions() of its document.

    Attributes:
        images: Each Image of the text.
        links: Each Link of the text, those in HTML included.
    """

    def __init__(self, text: str, defined: dict):
        self.text = text
        self.defined = defined
        self.images = []
        self.links = []
        self.opened = []
        self.anchor = None
        for found in MARK.finditer(text):
            if found["open"]:
                self.opened.append((found.start(), found["open"] == "![", len(self.images)))
            elif found["tag"]:
                self.element(found)
            elif found[0].startswith("]") and self.opened:
                self.closed(found)

    def element(self, found: re.Match) -> None:
        values = attributes_of(found["attributes"])
        if found["tag"].lower() == "img":
            if "src" in values:
                self.images.append(Image(found.start(), found.end(), values["src"], values["alt"].strip() if "alt" in values else "", None))
        elif not found["end"]:
            self.anchor = (found, values["href"], len(self.images)) if "href" in values else None
        elif self.anchor is not None:
            opening, target, images = self.anchor
            self.anchor = None
            self.link(Link(opening.start(), found.end(), self.text[opening.end() : found.start()], target), images)

    def closed(self, found: re.Match) -> None:
        start, image, images = self.opened.pop()
        inner = start + (2 if image else 1)
        label = self.text[inner : min(found.start(), inner + LABEL)]
        target = self.address(found, label)
        if target is None:
            return
        if image:
            self.images.append(Image(start, found.end(), target, label.strip(), None))
        else:
            self.link(Link(start, found.end(), self.text[inner : found.start()], target), images)
            self.opened.clear()

    def address(self, found: re.Match, shown: str) -> str | None:
        """
        Args:
            found: The closing bracket with what follows it.
            shown: What stands between the brackets, cut after LABEL
                characters, the most a label may have.

        Returns:
            The address behind the brackets or the one their label stands
            for, None for brackets that are no link.
        """
        if found["target"] and found["label"] is None:
            return html.unescape(destination(found["target"][1:-1]))
        return self.defined.get((found["label"] or shown).strip().lower())

    def link(self, link: Link, images: int) -> None:
        self.links.append(link)
        self.images[images:] = [replace(image, link=link.target) for image in self.images[images:]]

    def without(self) -> str:
        """
        Returns:
            The text without its images and links, their texts included.
        """
        kept = []
        position = 0
        for start, end in sorted((mark.start, mark.end) for mark in (*self.images, *self.links)):
            if start >= position:
                kept.append(self.text[position:start])
            position = max(position, end)
        return " ".join([*kept, self.text[position:]])
