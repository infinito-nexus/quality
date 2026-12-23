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
from quality.bots.automerge.shell.scope import number

STATUSES = 256
LAST_STATUS = ("", "${?}")
SIGNS = ("-", "+")
INTO_VARIABLE = "-v"
UNFOLLOWED = frozenset({"expand_aliases", "lastpipe"})


def leave(shell, words: list) -> int:
    good, bad = (RETURNED, REFUSED) if words[0] == "return" else (LEFT, FAILED)
    if words[0] == "return":
        shell.exits.append((inf, shell.scope.copy()))
    status = words[1] if len(words) > 1 else ""
    value = number(status.removeprefix("-"))
    if value is not None:
        return bad if value % STATUSES else good
    ends = shell.last if status in LAST_STATUS else EITHER
    return (good if ends & TRUE else 0) | (bad if ends & FALSE else 0)


def jump(shell, words: list) -> int:
    """
    Returns:
        JUMPED. Outside of a loop, which a function starts, nothing happens.
    """
    given = number("".join(words[1:]))
    levels = min(given if given else 1, shell.loops)
    if not levels:
        return TRUE
    shell.exits.append((levels, shell.scope.copy()))
    return JUMPED


def options(shell, words: list) -> int:
    given = words[1:]
    while given and given[0][:1] in SIGNS and given[0] != "--":
        flags = given.pop(0)
        name = given.pop(0) if given and flags.endswith("o") else ""
        if "e" in flags or name == "errexit":
            shell.scope.strict = flags[0] == "-"
    if given:
        shell.scope.args = tuple(given[1:] if given[0] == "--" else given)
    return TRUE


def shift(shell, words: list) -> int:
    count = number(words[1]) if words[1:] else 1
    known = shell.scope.args is not None and count is not None
    shell.scope.args = shell.scope.args[count:] if known else None
    return EITHER


def forget(shell, words: list) -> int:
    for word in words[1:]:
        shell.scope.forget(word.removeprefix(INTO_VARIABLE))
    return EITHER


def behave(_shell, words: list) -> int:
    """
    Returns:
        EITHER. Raises Unreadable when the shell from here on takes names for
        other commands, or keeps what the last stage of a pipe sets.
    """
    if not UNFOLLOWED.isdisjoint(words):
        raise Unreadable
    return EITHER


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
    **dict.fromkeys(("test", "[", "[["), compared),
    **dict.fromkeys(("read", "mapfile", "readarray", "getopts", "unset"), forget),
}
