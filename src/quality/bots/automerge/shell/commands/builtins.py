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
from quality.bots.automerge.shell.held import UNDEFINED
from quality.bots.automerge.shell.signature.arguments import MORE
from quality.bots.automerge.shell.signature.streams.files import renamed
from quality.bots.automerge.shell.signature.verdict import TESTS
from quality.bots.automerge.shell.syntax.parts import plain
from quality.bots.automerge.shell.texts import BRACES, FAILURE, number

STATUSES = 256
LAST_STATUS = ("", "${?}")
SIGNS = ("-", "+")
LAST_OPTION = ("-", "--")
VARIABLE_NAME = re.compile(r"[A-Za-z_]\w*")
INTO_VARIABLE, INTO_PROCESS = "-v", "-p"
FILLED = ("REPLY", "MAPFILE", "OPTARG", "OPTIND")
UNFOLLOWED = ("expand_aliases", "lastpipe")
BENDING_FLAGS = frozenset("Cknt")
BENDING_NAMES = frozenset({"keyword", "noclobber", "noexec", "onecmd"})
IN_VARIABLE = re.compile(r"\$(?:\{[^{}]*\}|\w+|.)")
SWITCHING = re.compile(r"(?=.*o)[oq]*s[osq]*")


def leave(shell, words: list) -> int:
    """
    Args:
        shell: The Shell that runs the command.
        words: `return` or `exit` with the words behind it.

    Returns:
        How the script or function can end by it. A `return` with nothing to
        return from ends a script of `sh` and only fails in one of `bash`.

    Raises:
        Unreadable: For a `return` of a `trap` itself that can hide a failed
            command from the function the `trap` interrupts.
    """
    name, *rest = words
    ends = ended_with("".join(rest[:1]), shell.last)
    if name == "exit":
        return told(FALSE if shell.trapping and not rest else ends, LEFT, FAILED)
    if not shell.returns:
        return told(ends, LEFT, FAILED) | FALSE
    if ends & TRUE and shell.returns is shell.answering:
        raise Unreadable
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
        name: The word behind an `o` among them, empty without one. One that
            is no plain name may be any name, which counts only as a reason
            to take the shell for one that goes on behind a failure. So do
            flags behind a `+` with a variable in them.

    Raises:
        Unreadable: For an option under which the shell refuses to write a
            file that is there, runs no or only one further command, or takes
            words of a command for variables, while the job is followed for a
            commit.
    """
    turned_on = flags[0] == "-"
    if scope.unsigned and turned_on and (name in BENDING_NAMES or not BENDING_FLAGS.isdisjoint(IN_VARIABLE.sub("", flags))):
        raise Unreadable
    if "e" in flags or name == "errexit" or (not turned_on and any_option(scope, flags, name)):
        scope.strict = turned_on


def any_option(scope, flags: str, name: str) -> bool:
    """
    Args:
        scope: As for switch().
        flags: As for switch().
        name: As for switch().

    Returns:
        Whether nobody can tell which options these are.
    """
    return (name != "" and VARIABLE_NAME.fullmatch(name) is None) or (bool(scope.unsigned) and "$" in flags)


def options(shell, words: list) -> int:
    """
    Returns:
        TRUE. A lone `-` ends the options as `--` does, and leaves the
        arguments alone when none follows it.
    """
    given = words[1:]
    while given and given[0][:1] in SIGNS and given[0] not in LAST_OPTION:
        flags = given.pop(0)
        switch(shell.scope, flags, "")
        for _letter in range(flags.count("o")):
            if given and given[0][:1] not in ("", *SIGNS):
                switch(shell.scope, flags[0], given.pop(0))
    if given and given != [LAST_OPTION[0]]:
        shell.scope.args = tuple(given[1:] if given[0] in LAST_OPTION else given)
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
    if words[:1] == ["unset"]:
        take_away(shell.scope, names)
    for name in names:
        shell.scope.forget(name)
    renamed(shell.scope, [f"${{{name}}}" for name in names])
    shell.changed.update(names if shell.scope.unsigned else ())
    return EITHER


def take_away(scope, names: list) -> None:
    """
    Args:
        scope: The variables and functions of the shell. While the job is
            followed for a commit a call of these functions may find none.
        names: What the shell forgets.
    """
    held = [name for name in names if name in scope.functions] if scope.unsigned else []
    scope.functions.update({name: (*scope.functions[name], UNDEFINED) for name in held})


def wait(shell, words: list) -> int:
    """
    Returns:
        EITHER. With `-p` it sets a variable, which is read while the job is
        followed for a commit.
    """
    named = words[words.index(INTO_PROCESS) + 1 :][:1] if shell.scope.unsigned and INTO_PROCESS in words else []
    return forget(shell, words[:1] + named) if named else EITHER


def behave(shell, words: list) -> int:
    """
    Returns:
        EITHER. Raises Unreadable when the shell from here on takes names for
        other commands, or keeps what the last stage of a pipe sets. With
        `-o` and `-s` or `-u` it sets what `set` does.
    """
    if any(option in word for option in UNFOLLOWED for word in words):
        raise Unreadable
    sign = turning(words)
    for name in [word for word in words[1:] if word[:1] != "-"] if sign else ():
        switch(shell.scope, sign, name)
    return EITHER


def rename(_shell, _words: list) -> int:
    """
    Raises:
        Unreadable: Always, since a name can stand for another command from
            here on.
    """
    raise Unreadable


def turning(words: list) -> str:
    """
    Args:
        words: A `shopt` with the words behind it.

    Returns:
        The one of SIGNS with which `set` does the same, empty when it leaves
        the options of `set` alone. One with `-u` among others counts as
        switching off, also where the shell refuses them together.
    """
    flags = "".join(word[1:] for word in words[1:] if word[:1] == "-")
    if {"o", "u"} <= set(flags):
        return "+"
    return "-" if SWITCHING.fullmatch(flags) else ""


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


def built_in(shell, name: str, words: list) -> int:
    """
    Args:
        shell: The Shell that runs the command.
        name: One of BUILTINS.
        words: The command with the words behind it.

    Returns:
        As run(). Raises Unreadable for one of FOLDING with braces that the
        shell makes several words of, while the job is followed for a commit.
    """
    if name in FOLDING and shell.scope.unsigned and any(map(BRACES.search, words)):
        raise Unreadable
    return BUILTINS[name](shell, words)


FOLDING = frozenset({"set", "shopt", "unset"})
BUILTINS = {
    "alias": rename,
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
