import re

from quality.bots.automerge.shell.signature.commits import HARMLESS_VALUE
from quality.bots.automerge.shell.signature.verdict import pasted
from quality.bots.automerge.shell.syntax.parts import ENCLOSED, TEXT, Part
from quality.bots.automerge.shell.texts import PLAIN_WORDS, UNSURE

MORE = "\0more\0"
ALL_OF_THEM = "@"
SPREADING = re.compile(r"@.*|\w+\[@\].*", re.DOTALL)
FILE_NAMES = re.compile(r"[*?\[{~]")
ONE_WORD = re.compile(rf"[\w.,:;!/-]+|{HARMLESS_VALUE.pattern}")


def at_place(args: tuple, place: int | None, followed: bool) -> tuple:
    """
    Args:
        args: The arguments of a script or a function.
        place: The number of one of them, 0 for the name of the script, None
            for another variable.
        followed: True while the job is followed for a commit.

    Returns:
        Its text as the only one of a tuple, the empty text past the last. An
        empty tuple when nobody can tell it.
    """
    if place is None or MORE in args[:place] or (followed and not place):
        return ()
    return (args[place - 1] if 0 < place <= len(args) else "",)


def stays(part: Part, scope) -> bool:
    """
    Args:
        part: A Part of a word of a command.
        scope: What the variables hold.

    Returns:
        Whether the shell surely makes no further word of it and does not
        leave it out.
    """
    if part.kind == TEXT:
        return part.quoted or FILE_NAMES.search(part.text) is None
    if part.kind == ENCLOSED:
        return all(pasted(text) == text for text in scope.texts_of(part))
    if part.quoted:
        return SPREADING.fullmatch(part.text) is None
    texts = scope.texts_of(part)
    return all(map(ONE_WORD.fullmatch, texts)) and not any(map(scope.torn, texts))


def placed(words: tuple, scope) -> int:
    """
    Args:
        words: The words of a command, without the assignments before it.
        scope: What the variables hold.

    Returns:
        How many of the words the shell makes of them surely stand at their
        place, -1 when all of them do.
    """
    count = 0
    for word in words:
        if len(word) == 1 and word[0].quoted and word[0].text == ALL_OF_THEM and scope.args is not None and MORE not in scope.args:
            count += len(scope.args)
        elif all(stays(part, scope) for part in word):
            count += 1
        else:
            return count
    return -1


def listed(words: tuple, given: list, scope) -> list:
    """
    Args:
        words: As in placed().
        given: What the shell makes of them in one way to read them.
        scope: The scope they stand in, while the job is followed for a
            commit.

    Returns:
        The same, without plain words that may stand at another place, and
        with MORE behind them when there may be others.
    """
    count = placed(words, scope)
    if count < 0:
        return given
    return given[:count] + [UNSURE if PLAIN_WORDS.fullmatch(text) else text for text in given[count:]] + [MORE]
