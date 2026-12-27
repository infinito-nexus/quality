import re
from dataclasses import dataclass

TEXT, VARIABLE, COMMANDS, WORDS = "text", "variable", "commands", "words"
ENCLOSED = "enclosed"
MARK = re.compile(r"\0\d+\0")


@dataclass(frozen=True)
class Part:
    """
    Args:
        kind: TEXT, VARIABLE, COMMANDS for a substitution, WORDS for the
            `( )` of an array, or ENCLOSED for an expression of GitHub
            between double quotes.
        text: The text without its quotes, what stands inside `${ }`, or the
            raw text of a substitution.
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
