import html
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit

from quality.online.address import public
from quality.online.client import ALIVE, Client, served
from quality.online.network import Call, NoEntry, Unanswered, host_of, literal
from quality.ruledata import require

HTTP = b"http"
LONGEST = 2048
URL = re.compile(r"https?://(?:(?<=[/=])https?://|(?!https?://)[^\s<>'\"`\]|]){1,%d}" % LONGEST)
ESCAPED_END = re.compile(r"\\[nrt\"'\\]")
PLACEHOLDER = re.compile("[{}$*^[\\\\\N{HORIZONTAL ELLIPSIS}]|%(?![0-9A-Fa-f]{2})")
SENTENCE_END = ".,;:?!"
EMPHASIS = {"*": re.compile(r"\*(?=[^\s*])"), "_": re.compile(r"(?<!\w)_(?=[^\s_])"), "~": re.compile(r"~(?=[^\s~])")}
ENTITY = re.compile(r"&#?\w{1,32};")
WORD = re.compile(r"[a-z0-9]+")
FULL_WIDTH = ("W", "F")
NAMED_PART = re.compile(r"(?<=[/=._:-])<(?!(?:a|img)\s|(?:br|em|li|span|strong|td|wbr)\b)[A-Za-z]")
EXAMPLE = "example"


@dataclass(frozen=True)
class Place:
    """
    Args:
        path: File of the snapshot.
        line: Line of the target in it.
        host: The host that is asked, empty for one that cannot be.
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
        host: Host of a URL, see host_of().
        reserved: Names that stand for no public host, with every name
            below them.

    Returns:
        False for a name without a dot, an address that is not public and a
        reserved or example name.
    """
    if literal(host):
        return public(host)
    labels = host.split(".")
    below = {".".join(labels[index:]) for index in range(len(labels))}
    return len(labels) > 1 and labels[0] != EXAMPLE and not labels[-1].isdigit() and below.isdisjoint(reserved)


def decoded(text: str) -> str | None:
    """
    Args:
        text: One match of URL.

    Returns:
        The text with its HTML entities decoded, up to one that stands for a
        character no URL holds, such as a quote; None where that leaves no
        URL.
    """
    match = URL.match(ENTITY.sub(lambda entity: html.unescape(entity.group()), text))
    return None if match is None else match.group()


def unquoted(url: str) -> str:
    """
    Args:
        url: A URL and whatever followed it without a blank.

    Returns:
        The text up to the first typographic quote or stop that no letter
        follows, or the first full-width one, since text in Chinese or
        Japanese goes on without a blank.
    """
    for index, char in enumerate(url):
        punctuation = not char.isascii() and unicodedata.category(char).startswith("P")
        if punctuation and (unicodedata.east_asian_width(char) in FULL_WIDTH or not url[index + 1 : index + 2].isalnum()):
            return url[:index]
    return url


def literal_url(text: str, closing: str) -> str | None:
    """
    Args:
        text: One match of URL.
        closing: The emphasis marks that open in front of it, so one that
            ends the URL closes it; an asterisk that none opens makes the
            URL a pattern.

    Returns:
        The URL without its fragment, the escaped line break or quote that
        ends it in source code and the punctuation and markup behind it, or
        None for a pattern or a placeholder. One over LONGEST characters
        stays as it is, cut somewhere behind them.
    """
    escape = ESCAPED_END.search(text)
    read = text if escape is None else text[: escape.start()]
    if len(read) > LONGEST:
        return None if PLACEHOLDER.search(read) else read
    plain = decoded(read)
    whole = None if plain is None else enclosed(plain.partition("#")[0])
    if whole is None:
        return None
    url = whole.rstrip(SENTENCE_END + closing)
    return None if PLACEHOLDER.search(url) else unquoted(url).rstrip(SENTENCE_END + closing)


def link_of(text: str, closing: str, reserved: list) -> tuple | None:
    """
    Args:
        text: One match of URL.
        closing: See literal_url().
        reserved: See public_name().

    Returns:
        (host, URL), the host empty for a name the DNS cannot hold, or None
        for text that is no literal URL of a public host.
    """
    url = literal_url(text, closing)
    if url is None:
        return None
    try:
        parts = urlsplit(url)
        host = host_of(parts)
    except ValueError:
        return None
    except Unanswered:
        return ("", url) if parts.hostname is not None and "." in parts.hostname.strip(".") else None
    return (host, url) if public_name(host, reserved) else None


def links_of(line: str, reserved: list) -> list:
    """
    Args:
        line: One line of a file.
        reserved: See public_name().

    Returns:
        What link_of() makes of each of its URLs, but of none that goes on
        with a <name> to fill in.
    """
    opened = {mark: found.start() for mark, pattern in EMPHASIS.items() if (found := pattern.search(line)) is not None}
    whole = (match for match in URL.finditer(line) if NAMED_PART.match(line, match.end()) is None)
    return [link_of(match.group(), "".join(mark for mark, start in opened.items() if start < match.start()), reserved) for match in whole]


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
            found += [Place(path, row, *link) for link in dict.fromkeys(links_of(line, reserved)) if link is not None]
    return found


def holds_secret(url: str, words: list) -> bool:
    """
    Args:
        url: A URL.
        words: Words that name a secret.

    Returns:
        True where the name of a value in its query holds one of them, such
        as `X-Amz-Signature` and `api_key`.
    """
    names = [name.lower() for name, _ in parse_qsl(urlsplit(url).query)]
    return not set(words).isdisjoint(word for name in names for word in WORD.findall(name))


def link_judge(client: Client, item):
    """
    Args:
        client: The client of the run.
        item: Bound rule whose `secrets` setting holds_secret() reads.

    Returns:
        A function from a URL to whether it leads anywhere. One that holds a
        secret is never sent.
    """
    secrets = require(item.binding.settings, "secrets", f"enforcer of {item.binding.rule.id}")

    def judge(url: str) -> bool:
        if holds_secret(url, secrets):
            raise Unanswered("a secret in the query")
        if len(url) > LONGEST:
            raise Unanswered(f"an address over {LONGEST} characters")
        try:
            return served(lambda method: client.follow(Call(method, url, {}, 0)), ALIVE)
        except NoEntry:
            return False

    return judge
