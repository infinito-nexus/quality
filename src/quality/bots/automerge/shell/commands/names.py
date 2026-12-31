import re
from itertools import dropwhile

from quality.bots.automerge.calls import PREFIXES, program, start_of
from quality.bots.automerge.shell.commands.builtins import BUILTINS
from quality.bots.automerge.shell.scope import Scope
from quality.bots.automerge.shell.signature.arguments import MORE
from quality.bots.automerge.shell.signature.verdict import TESTS
from quality.bots.automerge.shell.syntax.parts import ASSIGNED, assigned, plain
from quality.bots.automerge.shell.texts import UNSURE

TRAP, NO_MORE_OPTIONS = "trap", "--"
CALLERS = frozenset({TRAP, "eval"})
OWN_FILE = re.compile(r"\{\w+\}")
IN_FRONT, EXEC = frozenset({"command", "builtin"}), "exec"
OUTSIDE = PREFIXES - {"time"}
APART = PREFIXES - IN_FRONT - {"time"}
ONLY_INSIDE = (BUILTINS.keys() | CALLERS | {"source", "."}) - TESTS - {"true", "false"}


def own_name(words: list, scope: Scope) -> str:
    """
    Args:
        words: The words of a command.
        scope: The scope it runs in.

    Returns:
        The name of the program it runs. While the job is followed for a
        commit it has none with a folder in front, being no command of the
        shell and none the rule knows, nor for a command that only the shell
        has behind a program such as `env`, which finds none of that name.
    """
    start, name = start_of(words), program(words)
    lost = "/" in "".join(words[start:][:1]) or (name in ONLY_INSIDE and not APART.isdisjoint(words[:start]))
    return "" if scope.unsigned and lost else name


def may_replace(words: list) -> bool:
    """
    Args:
        words: The words of a command.

    Returns:
        Whether it can be an `exec` of the shell with a program behind it.
        One that only opens files goes on, also with `{name}` for their
        number.
    """
    called = list(dropwhile(lambda word: word in IN_FRONT or word.startswith("-") or ASSIGNED.match(word) is not None, words))
    return called[:1] == [EXEC] and any(OWN_FILE.fullmatch(word) is None and not word.startswith("-") for word in called[1:])


def in_front(word: tuple) -> bool:
    return assigned(word) is not None or plain(word) in IN_FRONT


def doubtful(words: list) -> bool:
    return any(UNSURE in word or MORE in word for word in words)


def defines(shell, name: str, before: list) -> bool:
    """
    Args:
        shell: The run of the script.
        name: The program a command names.
        before: The words in front of it.

    Returns:
        Whether it is a function of the script. While the job is followed
        for a commit, none is called behind a word like `command`.
    """
    return name in shell.scope.functions and not (shell.scope.unsigned and OUTSIDE.intersection(before))
