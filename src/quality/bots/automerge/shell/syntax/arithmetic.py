import re

from quality.bots.automerge.shell.syntax.parts import (
    TEXT,
    VARIABLE,
    WORDS,
    plain,
)

LET, TESTING = "let", "[["
DEPTH = 8
OPENED, OLD = "((", "$["
ORDERS = frozenset({"-eq", "-ne", "-gt", "-ge", "-lt", "-le"})
NAMED = re.compile(r"[A-Za-z_]\w*")
SIDE = r"\0?(?:\$?(\w+))\0?"
NOT_NULL = re.compile(rf"\(\({SIDE}\)\)")
COMPARING = re.compile(rf"\(\({SIDE}([<>=!]=|[<>]){SIDE}\)\)")
NUMBER = r"\0?(0[0-7]{0,8}|[1-9][0-9]{0,8})\0?;"
COUNTING = re.compile(rf"\(\(\0?(\w+)\0?={NUMBER}\0?\1\0?<(=?){NUMBER}")
OFFSET = re.compile(r":(?![-=+?])(.*)", re.DOTALL)
SIGN = r"(?:\+\+|--|(?:<<|>>|[-+*/%&|^])?=(?!=))"
SET = re.compile(rf"(?<!\w)([A-Za-z_]\w*+)[\s\0]*{SIGN}|(?:\+\+|--)[\s\0]*([A-Za-z_]\w*)")
SETTING = re.compile(r"\+\+|--|(?:<<|>>|(?<![<>=!]))=(?!=)")
BEFORE_INDEX = re.compile(r"(?<!\w)([A-Za-z_]\w*+)\[")
BRACKET = re.compile(r"[\[\]]")
SET_BY_NAME = re.compile(rf"\$\{{?\w++\}}?[\s\0]*{SIGN}|(?:\+\+|--)[\s\0]*\$")
SET_BY_SHELL = frozenset({"BASH_REMATCH", "FUNCNAME", "REPLY", "PIPESTATUS", "DIRSTACK", "BASH_COMMAND", "COPROC", "MAPFILE", "OPTARG"})
MOVING = SET_BY_SHELL | frozenset({"SECONDS", "RANDOM", "SRANDOM", "LINENO", "EPOCHSECONDS", "EPOCHREALTIME", "BASHPID", "OPTIND", "PWD", "OLDPWD", "_"})


def reckoned(words: list) -> list:
    """
    Args:
        words: The words of a command, those of its redirections included.

    Returns:
        The texts in them that the shell takes for numbers.
    """
    whole = ["".join(map(shown, word)) for word in words] if counts(words) else []
    joined = [text for text in map(written, words) if OLD in text]
    return [*whole, *joined, *(text for word in words for part in word for text in sums(part))]


def counts(words: list) -> bool:
    """
    Returns:
        Whether the command takes each of its words for a number.
    """
    name = plain(words[0]) if words else ""
    return name == LET or (name == TESTING and not ORDERS.isdisjoint(map(plain, words)))


def shown(part) -> str:
    return f"${{{part.text}}}" if part.kind == VARIABLE else part.text


def written(word: tuple) -> str:
    return "".join(part.text for part in word if part.kind == TEXT)


def changed_by(texts: list, held: dict) -> set:
    """
    Args:
        texts: What reckoned() found.
        held: Variable to every text it may hold.

    Returns:
        The variables they set: every one, when a variable in them holds a
        text that sets one itself or the name of the one they set. The
        variables in such a text count too, and past DEPTH nobody can tell.
    """
    if any(map(SET_BY_NAME.search, texts)):
        return set(held)
    found, inner = set(), texts
    for _round in range(DEPTH):
        names = {name for text in inner for name in NAMED.findall(text)} & held.keys() - found
        found |= names
        inner = [text for name in names for text in held[name]]
        if not inner or set_in(inner):
            return set(held) if inner else set_in(texts)
    return set(held)


def set_in(texts: list) -> set:
    """
    Args:
        texts: Texts the shell takes for numbers.

    Returns:
        The variables they set, and in a text that sets something each one
        with an index.
    """
    listed = {name for text in texts if SETTING.search(text) for name in BEFORE_INDEX.findall(text)}
    return listed | {name for text in texts for pair in SET.findall(text) for name in pair if name}


def sums(part) -> list:
    """
    Args:
        part: A Part of a word.

    Returns:
        The texts in it that the shell takes for numbers.
    """
    if part.kind == WORDS:
        return [text for word in part.inner for each in word for text in sums(each)]
    if part.kind == VARIABLE:
        return sums_inside(part.text)
    if part.kind == TEXT and OPENED in part.text:
        return [part.text]
    return indexes(part.text) if part.kind == TEXT and not part.quoted else []


def sums_inside(text: str) -> list:
    """
    Args:
        text: What stands in a `${ }`.

    Returns:
        As sums(): all of it, or the places and offsets in it.
    """
    return [text] if OPENED in text or OLD in text else OFFSET.findall(text) + indexes(text)


def compared_in(text: str) -> tuple | None:
    """
    Args:
        text: A command.

    Returns:
        (one side, sign, other side) of a `(( ))` that compares two names or
        numbers, or one with 0; None for any other command.
    """
    alone = NOT_NULL.fullmatch(text)
    if alone is not None:
        return alone.group(1), "!=", "0"
    found = COMPARING.fullmatch(text)
    return None if found is None else found.groups()


def indexes(text: str) -> list:
    """
    Returns:
        Each part of the text from a `[` to the `]` that closes it, and to
        the end where none does.
    """
    found, start, depth = [], 0, 0
    for sign in BRACKET.finditer(text):
        if sign.group() == "[":
            start = start if depth else sign.start()
            depth += 1
        elif depth:
            depth -= 1
            found += [] if depth else [text[start : sign.end()]]
    return [*found, text[start:]] if depth else found


def has_round(head: str) -> bool:
    """
    Returns:
        Whether the `(( ))` of a `for` surely lets a first round begin.
    """
    found = COUNTING.match(head)
    if found is None:
        return False
    first, last = (int(text, 8 if text[0] == "0" else 10) for text in found.group(2, 4))
    return first + (not found.group(3)) <= last
