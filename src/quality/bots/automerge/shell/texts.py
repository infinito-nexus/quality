import re
from itertools import pairwise, takewhile

from quality.bots.automerge.conditions import Unreadable

ACTOR, UNSURE = "\0actor\0", "\0unsure\0"
ANY_OF, UNWRITTEN = "\0anyof\0", "\0unwritten\0"
ENV_FILE, OUTPUT_FILE = "GITHUB_ENV", "GITHUB_OUTPUT"
ANYTHING, REST, FOREIGN = "*", "\0rest\0", "\0foreign\0"
STATUS, SUCCESS, FAILURE = "?", "0", "\0failure\0"
ACTOR_TEXT = re.compile(r"\0actor\0|(?<!\w)\.sender\.login\b")
NUMBER = re.compile(r"[0-9]{1,9}")
OPEN, CLOSE = "${{", "}}"
BRACES = re.compile(r"(?<!\$)\{[\w+./*-]*(?:,|\.\.)[\w+,./*-]*\}")
TEXT_LIMIT = 20000
ECHO_OPTION = re.compile(r"-[neE]+")
SLOT = re.compile(r"%(%|[-+ #0-9.]*[A-Za-z])")
PLAIN_WORDS = re.compile(r"[\w .,:;!/-]*")
SIMPLE_SLOTS = frozenset({"%", "s", "d"})
LINE_BREAK = ("\\n", "\n")


def expressions(text: str) -> list:
    """
    Args:
        text: A value of a workflow.

    Returns:
        (text before it, expression) per `${{ }}` in it, then the rest of the
        text with an empty expression.
    """
    found = []
    pos = 0
    while (start := text.find(OPEN, pos)) >= 0 and (end := text.find(CLOSE, start)) >= 0:
        found.append((text[pos:start], text[start : end + len(CLOSE)]))
        pos = end + len(CLOSE)
    return [*found, (text[pos:], "")]


def number(text: str) -> int | None:
    """
    Returns:
        The number the text is, None for any other text and for one past
        every number a script counts to.
    """
    return int(text) if NUMBER.fullmatch(text) else None


def cased(sign: str, text: str) -> str:
    """
    Args:
        sign: What stands behind the name in a `${ }`.
        text: What the variable holds.

    Returns:
        The text with the letters that sign makes of it, as it is when
        nobody knows all of it.
    """
    if PLAIN_WORDS.fullmatch(text) is None or not sign:
        return text
    turned = text.upper() if sign[0] == "^" else text.lower()
    return turned if len(sign) > 1 else turned[:1] + text[1:]


def compact(text: str) -> str:
    """
    Args:
        text: Values a variable may hold, one behind the other.

    Returns:
        The text with every pair of neighbouring words in it once, so that a
        variable a script adds to again and again does not double each time.
    """
    words = text.split(" ")
    seen = set()
    found = words[:1]
    for pair in pairwise(words):
        if pair not in seen:
            seen.add(pair)
            found += pair[1:] if found[-1] == pair[0] else pair
    return " ".join(found)


def checked(texts):
    """
    Returns:
        The texts. Raises Unreadable when they are too long to follow.
    """
    if sum(map(len, texts)) > TEXT_LIMIT:
        raise Unreadable
    return texts


def alternatives(words: list) -> list:
    """
    Returns:
        The words, and in place of one with ANY_OF every word inside it.
    """
    return [piece for word in words for piece in (word.split() if ANY_OF in word else [word])]


def changes(words: list) -> bool:
    """
    Args:
        words: The words of an `echo` or a `printf`.

    Returns:
        Whether it may print another text than printed() tells: for a slot
        that cuts or turns a value, or an escape other than a line break.
    """
    text = " ".join(words)
    slots = {kind for word in words[1:2] for kind in SLOT.findall(word)} if words[:1] == ["printf"] else set()
    return "\\" in text.replace(LINE_BREAK[0], "") or not SIMPLE_SLOTS.issuperset(slots)


def formatted(form: str, values: list) -> str:
    """
    Args:
        form: The format of a `printf`.
        values: What it fills in, with the format again for those left over.

    Returns:
        The text it prints.
    """
    slots = sum(kind != "%" for kind in SLOT.findall(form))
    rounds = max(1, -(-len(values) // slots)) if slots else 1
    if rounds * len(form) > TEXT_LIMIT:
        raise Unreadable
    given = iter(values)
    return SLOT.sub(lambda hit: "%" if hit.group(1) == "%" else next(given, ""), form.replace(*LINE_BREAK) * rounds)


def printed(name: str, words: list, read: list) -> str | None:
    """
    Args:
        name: The program a command runs.
        words: The words behind it.
        read: The texts it reads from here-documents.

    Returns:
        The text it prints, None when nobody can tell.
    """
    if name == "echo":
        flags = list(takewhile(ECHO_OPTION.fullmatch, words))
        text = " ".join(words[len(flags) :])
        return text.replace(*LINE_BREAK) if "e" in "".join(flags) else text
    if name == "printf":
        given = words[1:] if words[:1] == ["--"] else words
        return formatted(given[0], given[1:]) if given and given[0][:1] != "-" else None
    return "\n".join(read) if name == "cat" and read and not words else None
