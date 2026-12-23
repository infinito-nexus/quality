import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit

from quality.online.address import public
from quality.online.client import ALIVE, Client, served
from quality.online.network import Call, NoEntry, Unanswered, host_of, literal
from quality.ruledata import require

HTTP = b"http"
LONGEST = 2048
ADDRESS = r"\[[0-9A-Fa-f:.]+\]"
PART = r"(?:(?<=[/=])https?://|(?!https?://)[^\s<>'\"`\]|])"
URL = re.compile(f"https?://(?:{ADDRESS}{PART}{{0,{LONGEST}}}|{PART}{{1,{LONGEST}}})")
BRACKETED = re.compile(f"https?://{ADDRESS}")
ESCAPED_END = re.compile(r"\\[nrt\"'\\]|&(?:quot|apos|lt|gt|#0*3[49]|#x2[27]);")
AMPERSAND = "&amp;"
WORD = re.compile(r"[a-z0-9]+")
PLACEHOLDER = re.compile("[{}$*^[\\\\\N{HORIZONTAL ELLIPSIS}]|%(?![0-9A-Fa-f]{2})")
SENTENCE_END = ".,;:?"
EMPHASIS = "*"
OPENED = re.compile(r"\*(?=[^\s*])")
TAGS = "a|abbr|b|br|code|del|div|em|h[1-6]|i|img|ins|kbd|li|mark|p|small|span|strong|sub|sup|td|tr|u|wbr"
NAMED_PART = re.compile(rf"(?<=[/=._:-])<(?!(?:{TAGS})\b)[A-Za-z]")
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


def literal_url(text: str, emphasised: bool) -> str | None:
    """
    Args:
        text: One match of URL.
        emphasised: Whether an asterisk in front of it opens an emphasis,
            so one that ends the URL closes it; else the URL is a pattern.

    Returns:
        The URL without its fragment, the escaped line break or quote that
        ends it in source code or markup and the punctuation behind it, each
        ampersand unescaped, or None for a pattern or a placeholder. One
        over LONGEST characters stays as it is, cut somewhere behind them.
    """
    escape = ESCAPED_END.search(text)
    url = (text if escape is None else text[: escape.start()]).replace(AMPERSAND, "&").partition("#")[0]
    if len(url) <= LONGEST:
        whole = enclosed(url)
        if whole is None:
            return None
        url = whole.rstrip(SENTENCE_END + (EMPHASIS if emphasised else ""))
    return None if PLACEHOLDER.search(BRACKETED.sub("", url, count=1)) else url


def link_of(text: str, emphasised: bool, reserved: list) -> tuple | None:
    """
    Args:
        text: One match of URL.
        emphasised: See literal_url().
        reserved: See public_name().

    Returns:
        (host, URL), the host empty for a name the DNS cannot hold, or None
        for text that is no literal URL of a public host.
    """
    url = literal_url(text, emphasised)
    if url is None:
        return None
    try:
        parts = urlsplit(url)
        host = host_of(parts)
    except ValueError:
        return None
    except Unanswered:
        return ("", url) if "." in (parts.hostname or "").strip(".") else None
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
    opened = OPENED.search(line)
    start = len(line) if opened is None else opened.start()
    whole = (match for match in URL.finditer(line) if NAMED_PART.match(line, match.end()) is None)
    return [link_of(match.group(), start < match.start(), reserved) for match in whole]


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
    names = [name.lower() for name, _value in parse_qsl(urlsplit(url).query)]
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
