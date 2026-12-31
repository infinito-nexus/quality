import re
from dataclasses import dataclass
from itertools import dropwhile

TEXT, VARIABLE, COMMANDS, WORDS = "text", "variable", "commands", "words"
ENCLOSED = "enclosed"
BESIDE = ("<(", ">(")
PATTERN = re.compile(r"[*?\[]|\{(?!(?:\w+\.\.\w+|[\w./-]+(?:,[\w./-]+)+)\})")
FILLED_IN = frozenset({VARIABLE, COMMANDS})
MARK = re.compile(r"\0\d+\0")
EXPRESSION = "${{ }}"
SHORT = re.compile(r"\w+|\W")
CONTINUED = re.compile(r"\\\r?\n|(\\.)")
ASSIGNED = re.compile(r"([A-Za-z_]\w*)(?:(\[[^\]]*\]=|\+=)|=)")


@dataclass(frozen=True)
class Part:
    """
    Args:
        kind: TEXT, VARIABLE, COMMANDS for a substitution, WORDS for the
            `( )` of an array, or ENCLOSED for an expression of GitHub
            between double quotes.
        text: The text without its quotes, what stands inside `${ }`, or the
            raw text of a substitution, with BESIDE in front for one that
            runs beside the command.
        quoted: True where the shell does not split its value into words.
            An ENCLOSED one may close the quotes itself, so it is not.
        inner: The tokens of a substitution, the words of an array, or one
            word with the substitutions that stand in a `${ }` or `(( ))`.
    """

    kind: str
    text: str
    quoted: bool
    inner: tuple


def plain(word) -> str | None:
    """
    Returns:
        The word when nothing in it is quoted or filled in, else None.
    """
    if any(part.kind != TEXT or part.quoted for part in word):
        return None
    return "".join(part.text for part in word)


def sign_of(part: Part) -> str:
    """
    Returns:
        How a script writes the part, with `%s` for its text. An expression
        of GitHub stands for itself.
    """
    if MARK.fullmatch(part.text):
        return "\0%s\0"
    if part.kind == VARIABLE:
        return "$%s" if SHORT.fullmatch(part.text) else "${%s}"
    return "$(%s)" if part.kind == COMMANDS and not beside(part) else "%s"


def written(word: tuple) -> str:
    """
    Returns:
        The word as the script writes it, without its quotes: a variable and
        an expression of GitHub by their sign, never by what they hold.
    """
    texts = [sign_of(part) % part.text.strip("\0") for part in word]
    return " ".join(MARK.sub(EXPRESSION, "".join(texts)).split("\0"))


def one_word(word) -> bool:
    """
    Returns:
        Whether the word surely makes at least one: it is plain(), or quoted
        and names no list, which may be empty. A pattern for the names of
        files may match none, also one in a variable without quotes, and
        braces may hold nothing but commas.
    """
    if any(not part.quoted and (part.kind in FILLED_IN or PATTERN.search(part.text)) for part in word):
        return False
    return bool(plain(word)) or (any(part.quoted for part in word) and not any(map(listed, word)))


def beside(part: Part) -> bool:
    """
    Returns:
        Whether its commands run beside the command it stands in, which does
        not wait for them.
    """
    return part.kind == COMMANDS and part.text.startswith(BESIDE)


def listed(part: Part) -> bool:
    """
    Returns:
        Whether it may name a list, itself or by the name of a variable.
    """
    return part.kind == WORDS or "@" in part.text or (part.kind == VARIABLE and part.text[:1] == "!")


def marked(text: str) -> list:
    """
    Args:
        text: Text the shell takes as it is, though GitHub fills it in.

    Returns:
        The Parts it consists of.
    """
    found = []
    pos = 0
    for hit in MARK.finditer(text):
        found += [Part(TEXT, text[pos : hit.start()], True, ()), Part(VARIABLE, hit.group(), True, ())]
        pos = hit.end()
    return [*found, Part(TEXT, text[pos:], True, ())]


def substitutions(words, certain: bool) -> list:
    """
    Args:
        words: Words of a command.
        certain: False where the shell can leave them out, as it does with a
            default nobody needs.

    Returns:
        (Part, certain) per Part in them that runs commands of its own, in
        order.
    """
    found = []
    for part in (part for word in words for part in word):
        if part.kind == COMMANDS:
            found.append((part, certain))
        else:
            found += substitutions(part.inner, certain and part.kind != VARIABLE)
    return found


def assigned(word: tuple) -> re.Match | None:
    """
    Returns:
        The match of ASSIGNED when the word assigns a variable.
    """
    first = word[0]
    return ASSIGNED.match(first.text) if first.kind == TEXT and not first.quoted else None


def joined(text: str) -> str:
    """
    Returns:
        The text of a substitution without its line continuations.
    """
    return CONTINUED.sub(r"\1", text)


def behind_assigned(words: tuple) -> tuple:
    return tuple(dropwhile(lambda word: assigned(word) is not None, words))
