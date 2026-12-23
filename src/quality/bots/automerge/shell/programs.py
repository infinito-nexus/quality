import re

from quality.bots.automerge.calls import (
    GREPS,
    PREFIXES,
    READERS,
    SHELLS,
    compares,
    merge_of,
    start_of,
)
from quality.bots.automerge.conditions import Unreadable
from quality.bots.automerge.shell.builtins import INTO_VARIABLE, forget
from quality.bots.automerge.shell.ends import EITHER, FALSE, TRUE
from quality.bots.automerge.shell.grammar import parsed
from quality.bots.automerge.shell.outputs import TEE, printed, unread_writes
from quality.bots.automerge.shell.scope import ANY_OF, Scope, alternatives
from quality.bots.automerge.shell.words import ASSIGNED, READING, plain

PRINTERS = frozenset({"echo", "printf"})
LOOKING = GREPS | PRINTERS | {"cat", "head", "tail", "wc", "ls", "diff", "jq"}
TRAP = "trap"
CALLERS = frozenset({TRAP, "eval"})
STRICT = re.compile(r"-\w*e\w*")


def external(shell, node, name: str, words: list) -> int:
    """
    Args:
        shell: The Shell that runs the command.
        node: The command.
        name: The program it runs.
        words: Its words.

    Returns:
        How it can end, as the tracked files it runs tell or else
        without_file().
    """
    read = [text for sign, word in node.files if sign == READING for text in shell.scope.text(word)]
    merge = merge_of(name, words + read, shell.fed)
    if merge is not None:
        shell.merges.append((id(node), merge))
    note_writes(shell, node, name, words[start_of(words) + 1 :], read)
    for body in handed(shell.scope.functions, name, words):
        perhaps(shell, body, name == TRAP)
    return started(shell, node, name, words, read) or without_file(shell, node, name, words + read)


def note_writes(shell, node, name: str, words: list, read: list) -> None:
    """
    Args:
        shell: The Shell that runs the command.
        node: The command. As a stage of a pipe a `tee` writes what the
            stages before it print, which is noted for those.
        name: The program it runs. It may write anything to a file it is
            given, unless it is one of LOOKING.
        words: The words behind it.
        read: The texts it reads.
    """
    if name == "printf" and "".join(words[:1]).startswith(INTO_VARIABLE):
        forget(shell, [name, *words])
    elif name != TEE:
        shell.outputs.doubt({} if name in LOOKING and not shell.fed else unread_writes(" ".join(words + read)))
        shell.outputs.write(printed(name, words, read))
    elif read or node is not shell.served:
        with shell.outputs.into(shell.outputs.sinks | shell.outputs.copied(node.words, shell.scope)):
            shell.outputs.write("\n".join(read) if read else None)


def without_file(shell, node, name: str, texts: list) -> int:
    """
    Args:
        shell: The Shell that runs the command.
        node: A command that runs no tracked file.
        name: The program it runs.
        texts: Its words and what it reads.

    Returns:
        How it can end: well when it only prints to the log, FALSE when it
        compares who set the label with the operator while the two differ.
    """
    if name in PRINTERS and not node.files and not shell.piped:
        return TRUE
    if compares(name, texts) and shell.compare.both(" ".join(texts)):
        return FALSE
    return EITHER


def handed(functions: dict, name: str, words: list) -> list:
    """
    Args:
        functions: The functions of the shell.
        name: The program a command runs.
        words: Its words.

    Returns:
        The commands it may run, now, later or never: those in the text for
        `trap` and `eval`, and the body of every function when nobody can
        tell which program it runs. Raises Unreadable for a text that is no
        script.
    """
    start = start_of(words)
    if "$" in name or any(ANY_OF in word for word in words[: start + 1]):
        return [body for bodies in functions.values() for body in bodies]
    tree = parsed(" ".join(words[start + 1 :])) if name in CALLERS else ()
    if tree is None:
        raise Unreadable
    return [tree] if tree else []


def perhaps(shell, body: tuple, later: bool) -> None:
    """
    Args:
        shell: The Shell that runs it.
        body: The commands that may run or not.
        later: True when it runs at a time nobody knows, with values nobody
            knows either.
    """
    start = shell.scope
    shell.scope = start.copy()
    if later:
        shell.scope.doubt(shell.scope.texts)
    before = shell.scope.copy()
    with shell.outputs.only(False):
        shell.call(body, None, True)
    for name in before.texts.keys() | shell.scope.texts.keys():
        if before.held(name) != shell.scope.held(name):
            start.either(name, shell.scope.held(name))
    shell.scope = start


def given(node, scope: Scope) -> dict:
    """
    Args:
        node: A command.
        scope: What its variables hold.

    Returns:
        The variables it sets for the program it starts.
    """
    found = {}
    for word in node.words:
        pair = scope.assignment(word)
        if pair is None and plain(word) not in PREFIXES:
            break
        found.update([] if pair is None else [pair])
    return found


def starts(words: list) -> bool:
    """
    Args:
        words: The words in front of a file.

    Returns:
        Whether they surely start it: a shell and its options, or nothing but
        what may stand before any program.
    """
    return all(word in PREFIXES | SHELLS or word[:1] == "-" or ASSIGNED.match(word) for word in words)


def started(shell, node, name: str, words: list, read: list) -> int:
    """
    Args:
        shell: The Shell that runs the command.
        node: The command.
        name: The program it runs.
        words: Its words.
        read: The texts it reads.

    Returns:
        How the tracked files end that it runs, 0 when it runs none.
    """
    if name in READERS and not shell.fed:
        return 0
    state = 0
    texts = alternatives(words + read)
    for path, place in shell.files.run_by(texts, shell.fed):
        sure = starts(texts[:place]) and len(texts) == len(words + read)
        args = tuple(words[place + 1 :]) if sure and place < len(words) else None
        scope = shell.scope.child(given(node, shell.scope), args, any(map(STRICT.fullmatch, texts[:place])))
        with shell.outputs.only(sure):
            state |= followed(shell, path, scope) | (0 if sure else EITHER)
    return state


def followed(shell, path: str, scope: Scope) -> int:
    """
    Args:
        shell: The Shell that runs the file.
        path: A tracked code file.
        scope: The scope it starts with.

    Returns:
        TRUE, FALSE or both. A file is followed once per scope, and one that
        runs itself adds nothing that is not known yet.
    """
    key = (path, scope.args, scope.strict, frozenset(scope.texts.items()))
    if key not in shell.known:
        tree = shell.files.tree(path)
        shell.known[key] = EITHER
        if tree is None:
            shell.merges += shell.files.merges(path, scope)
            shell.outputs.doubt(shell.files.writes(path))
        elif path not in shell.active:
            shell.active.add(path)
            shell.known[key] = shell.aside(tree, False, scope, 0)
            shell.active.discard(path)
    return shell.known[key]
