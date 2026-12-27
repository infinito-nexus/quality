import re
from math import inf

from quality.bots.automerge.conditions import Unreadable
from quality.bots.automerge.shell.ends import (
    EITHER,
    FAILED,
    FALSE,
    JUMPED,
    LEFT,
    REFUSED,
    RETURNED,
    TRUE,
)
from quality.bots.automerge.shell.signature.arguments import MORE
from quality.bots.automerge.shell.signature.files import renamed
from quality.bots.automerge.shell.signature.verdict import TESTS
from quality.bots.automerge.shell.syntax.parts import plain
from quality.bots.automerge.shell.texts import FAILURE, number

STATUSES = 256
LAST_STATUS = ("", "${?}")
SIGNS = ("-", "+")
VARIABLE_NAME = re.compile(r"[A-Za-z_]\w*")
INTO_VARIABLE, INTO_PROCESS = "-v", "-p"
FILLED = ("REPLY", "MAPFILE", "OPTARG", "OPTIND")
UNFOLLOWED = frozenset({"expand_aliases", "lastpipe"})


def leave(shell, words: list) -> int:
    """
    Args:
        shell: The Shell that runs the command.
        words: `return` or `exit` with the words behind it.

    Returns:
        How the script or function can end by it. A `return` with nothing to
        return from ends a script of `sh` and only fails in one of `bash`.
    """
    name, *rest = words
    ends = ended_with("".join(rest[:1]), shell.last)
    if name == "exit":
        return told(FALSE if shell.trapping and not rest else ends, LEFT, FAILED)
    if not shell.returns:
        return told(ends, LEFT, FAILED) | FALSE
    shell.exits.append((inf, shell.scope.copy()))
    return told(ends, RETURNED, REFUSED)


def told(ends: int, good: int, bad: int) -> int:
    """
    Args:
        ends: Whether the status can be TRUE, FALSE or both.
        good: The way to end with a status of 0.
        bad: The way to end with any other.

    Returns:
        Each way it can end.
    """
    return (good if ends & TRUE else 0) | (bad if ends & FALSE else 0)


def ended_with(status: str, last: int) -> int:
    """
    Args:
        status: The word behind `return` or `exit`, empty without one.
        last: How the last command in front of it can end.

    Returns:
        How the script or function can end by it.
    """
    value = number(status.removeprefix("-"))
    if status == FAILURE or value is not None and value % STATUSES:
        return FALSE
    if value is not None:
        return TRUE
    return last if status in LAST_STATUS else EITHER


def jump(shell, words: list) -> int:
    """
    Returns:
        JUMPED. Outside of a loop, which a function starts, nothing happens.
        Not every shell ends the loop around a function then, so nobody can
        follow it while the job is followed for a commit.
    """
    given = number("".join(words[1:]))
    levels = min(given if given else 1, shell.loops)
    if not levels:
        if shell.scope.unsigned and shell.saved is not None:
            raise Unreadable
        return TRUE
    shell.exits.append((levels, shell.scope.copy()))
    return JUMPED


def switch(scope, flags: str, name: str) -> None:
    """
    Args:
        scope: The scope of the script.
        flags: Options of `set` with the sign in front.
        name: The name behind an `o` among them, empty without one.

    Raises:
        Unreadable: For the option under which the shell refuses to write a
            file that is there, while the job is followed for a commit.
    """
    turned_on = flags[0] == "-"
    if scope.unsigned and turned_on and ("C" in flags or name == "noclobber"):
        raise Unreadable
    if "e" in flags or name == "errexit":
        scope.strict = turned_on


def options(shell, words: list) -> int:
    given = words[1:]
    while given and given[0][:1] in SIGNS and given[0] != "--":
        flags = given.pop(0)
        switch(shell.scope, flags, given.pop(0) if given and flags.endswith("o") else "")
    if given:
        shell.scope.args = tuple(given[1:] if given[0] == "--" else given)
    return TRUE


def shift(shell, words: list) -> int:
    count = number(words[1]) if words[1:] else 1
    if shell.scope.unsigned and None not in (shell.scope.args, count) and MORE not in shell.scope.args and count > len(shell.scope.args):
        return EITHER
    known = shell.scope.args is not None and count is not None and MORE not in shell.scope.args[:count]
    shell.scope.args = shell.scope.args[count:] if known else None
    return EITHER


def forget(shell, words: list) -> int:
    """
    Returns:
        EITHER. While the job is followed for a commit an element stands for
        its whole list.
    """
    names = [word.removeprefix(INTO_VARIABLE) for word in words[1:]]
    if shell.scope.unsigned:
        names = [*(name.partition("[")[0] for name in names), *FILLED]
    for name in names:
        shell.scope.forget(name)
    renamed(shell.scope, [f"${{{name}}}" for name in names])
    shell.changed.update(names if shell.scope.unsigned else ())
    return EITHER


def wait(shell, words: list) -> int:
    """
    Returns:
        EITHER. With `-p` it sets a variable, which is read while the job is
        followed for a commit.
    """
    named = words[words.index(INTO_PROCESS) + 1 :][:1] if shell.scope.unsigned and INTO_PROCESS in words else []
    return forget(shell, words[:1] + named) if named else EITHER


def behave(_shell, words: list) -> int:
    """
    Returns:
        EITHER. Raises Unreadable when the shell from here on takes names for
        other commands, or keeps what the last stage of a pipe sets.
    """
    if not UNFOLLOWED.isdisjoint(words):
        raise Unreadable
    return EITHER


def declared(scope, word: tuple) -> tuple | None:
    """
    Args:
        scope: What the variables hold.
        word: A word behind `export` or another program that declares.

    Returns:
        As Scope.assignment(), and with `unsigned` for a quoted word too. One
        whose variable only shows when it runs leaves none of them certain.
    """
    found = scope.assignment(word)
    if found is not None or not scope.unsigned or plain(word) is not None:
        return found
    pairs = [text.partition("=") for text in scope.text(word)]
    if VARIABLE_NAME.fullmatch(pairs[0][0]) is not None:
        return pairs[0][0], tuple(pair[2] for pair in pairs)
    scope.doubt(scope.texts)
    return None


def compared(shell, words: list) -> int:
    return shell.compare.test(words)


BUILTINS = {
    "exit": leave,
    "return": leave,
    "break": jump,
    "continue": jump,
    "true": lambda _shell, _words: TRUE,
    ":": lambda _shell, _words: TRUE,
    "false": lambda _shell, _words: FALSE,
    "set": options,
    "shift": shift,
    "shopt": behave,
    "wait": wait,
    **dict.fromkeys(TESTS, compared),
    **dict.fromkeys(("read", "mapfile", "readarray", "getopts", "unset"), forget),
}
