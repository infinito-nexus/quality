import re

from quality.bots.automerge.conditions import Unreadable
from quality.bots.automerge.shell.commands.builtins import declared
from quality.bots.automerge.shell.ends import FALSE, TRUE
from quality.bots.automerge.shell.syntax.parts import plain

ONLY_INSIDE, OPTIONS = "local", "-"
LOCAL = frozenset({ONLY_INSIDE, "declare", "typeset"})
DECLARING = LOCAL | {"export", "readonly"}
CHANGES = re.compile("[iluc]")


def flags_of(words: tuple) -> str:
    """
    Args:
        words: The words behind one of DECLARING.

    Returns:
        Its options, one letter each, with the signs between them.
    """
    return "".join(word for word in map(plain, words) if word and word[0] == "-")


def ends_here(shell, name: str, words: tuple) -> bool:
    """
    Args:
        shell: The Shell that runs the declaration.
        name: One of DECLARING.
        words: The words behind it.

    Returns:
        Whether what it declares ends with the function it stands in.
        Raises Unreadable for a name that stands for another variable, and
        while the job is followed for a commit for `local -`, which gives
        back the options of the shell at the end of the function.
    """
    flags = flags_of(words)
    if "n" in flags or (shell.scope.unsigned and name == ONLY_INSIDE and OPTIONS in map(plain, words)):
        raise Unreadable
    return shell.saved is not None and name in LOCAL and "g" not in flags


def declare(shell, name: str, words: tuple) -> int:
    if name == ONLY_INSIDE and shell.scope.unsigned and shell.saved is None:
        return FALSE
    inside, flags = ends_here(shell, name, words), flags_of(words)
    for word in words:
        introduce(shell, name, word, flags, inside)
    return TRUE


def introduce(shell, name: str, word: tuple, flags: str, inside: bool) -> None:
    """
    Args:
        shell: The Shell that runs the declaration.
        name: One of DECLARING.
        word: One of the words behind it.
        flags: The flags_of() all these words.
        inside: Whether what it declares ends with a function.
    """
    given = declared(shell.scope, word)
    variable = plain(word) if given is None else given[0]
    if inside and variable:
        shell.saved.setdefault(variable, shell.scope.texts.get(variable))
        given = (variable, ("",)) if given is None else given
    bend(shell, variable, CHANGES.search(flags) is not None)
    if given is not None:
        shell.assign(*given)
    bend(shell, variable, name == "readonly" or "r" in flags)
    shell.scope.exported |= {variable} if name == "export" and variable else set()


def bend(shell, variable: str | None, changes: bool) -> None:
    """
    Args:
        shell: As in ends_here().
        variable: What a word of a declaration names.
        changes: Whether the variable no longer holds what is assigned to
            it from now on.
    """
    shell.bent.update([variable] if changes else [])
