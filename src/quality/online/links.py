import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from quality.online.address import public
from quality.online.client import Client, served
from quality.online.network import Call, NoEntry, literal
from quality.ruledata import require

HTTP = b"http"
URL = re.compile(r"https?://(?:(?<=[/=])https?://|(?!https?://)[^\s<>'\"`\]|])+")
ESCAPED_END = re.compile(r"\\[nrt\"'\\]")
PLACEHOLDER = re.compile("[{}$*^\\\\\N{HORIZONTAL ELLIPSIS}]|%(?![0-9A-Fa-f]{2})")
SENTENCE_END = ".,;:"
EMPHASIS = "*"
NAME = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+")
EXAMPLE = "example"
LONGEST = 2048


@dataclass(frozen=True)
class Place:
    """
    Args:
        path: File of the snapshot.
        line: Line of the target in it.
        host: The host that is asked.
        target: What it is asked for, equal for equal questions.
    """

    path: str
    line: int
    host: str
    target: object


def enclosed(text: str) -> str | None:
    """
    Args:
        text: A URL and whatever followed it without a blank.

    Returns:
        The text up to the first closing parenthesis it did not open, or
        None for one that leaves a parenthesis open, as a pattern does.
    """
    depth = 0
    for index, char in enumerate(text):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return text[:index]
    return None if depth else text


def public_name(host: str, reserved: list) -> bool:
    """
    Args:
        host: Host of a URL, in lower case.
        reserved: Names that stand for no public host, with every name
            below them.

    Returns:
        False for a name without a dot, an address that is not public, a
        reserved or example name and text no host name can hold.
    """
    if literal(host):
        return public(host)
    if host.isascii() and NAME.fullmatch(host) is None:
        return False
    labels = host.split(".")
    below = {".".join(labels[index:]) for index in range(len(labels))}
    return len(labels) > 1 and labels[0] != EXAMPLE and not labels[-1].isdigit() and below.isdisjoint(reserved)


def literal_url(text: str, before: str) -> str | None:
    """
    Args:
        text: One match of URL.
        before: The line in front of it. An asterisk in it makes one that
            ends the URL close an emphasis; without it the URL is a pattern.

    Returns:
        The URL without its fragment, the escaped line break or quote that
        ends it in source code and the punctuation and markup behind it, or
        None for a pattern or a placeholder.
    """
    escape = ESCAPED_END.search(text)
    whole = enclosed(text if escape is None else text[: escape.start()])
    if whole is None:
        return None
    url = whole.rstrip(SENTENCE_END + (EMPHASIS if EMPHASIS in before else "")).partition("#")[0]
    return None if PLACEHOLDER.search(url) or len(url) > LONGEST else url


def link_of(text: str, before: str, reserved: list) -> tuple | None:
    """
    Args:
        text: One match of URL.
        before: See literal_url().
        reserved: See public_name().

    Returns:
        (host, URL), or None for text that is no literal URL of a public
        host.
    """
    url = literal_url(text, before)
    try:
        host = "" if url is None else (urlsplit(url).hostname or "").rstrip(".")
    except ValueError:
        return None
    return (host, url) if public_name(host, reserved) else None


def link_places(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose files are the files of the run and whose
            `reserved` setting public_name() reads.
        snapshot: Snapshot holding them.

    Returns:
        One Place per URL and line of a text file.
    """
    reserved = require(item.binding.settings, "reserved", f"enforcer of {item.binding.rule.id}")
    found = []
    for path in item.files:
        data = None if path in snapshot.links else snapshot.text(path)
        if data is None or HTTP not in data:
            continue
        for row, line in enumerate(data.decode("utf-8", "replace").split("\n"), start=1):
            links = (link_of(match.group(), line[: match.start()], reserved) for match in URL.finditer(line))
            found += [Place(path, row, *link) for link in dict.fromkeys(links) if link is not None]
    return found


def link_judge(client: Client, _item):
    """
    Args:
        client: The client of the run.
        _item: Unused.

    Returns:
        A function from a URL to whether it leads anywhere.
    """

    def judge(url: str) -> bool:
        try:
            return served(lambda method: client.follow(Call(method, url, {}, 0)))
        except NoEntry:
            return False

    return judge
