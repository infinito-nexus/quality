import re

from quality.bots.automerge.calls import (
    PREFIXES,
    READERS,
    SHELLS,
    compares,
    merge_of,
    program,
    start_of,
)
from quality.bots.automerge.conditions import Unreadable
from quality.bots.automerge.shell.commands.builtins import (
    INTO_VARIABLE,
    forget,
)
from quality.bots.automerge.shell.commands.names import (
    CALLERS,
    OWN_FILE,
    TRAP,
    own_name,
)
from quality.bots.automerge.shell.ends import EITHER, FALSE, LEFT, TRUE
from quality.bots.automerge.shell.outputs import unread_writes
from quality.bots.automerge.shell.scope import Scope
from quality.bots.automerge.shell.signature.results import settable
from quality.bots.automerge.shell.signature.streams.files import loosen, scattered
from quality.bots.automerge.shell.signature.streams.log import watched
from quality.bots.automerge.shell.syntax.names import LOOKING, PRINTERS, TEE
from quality.bots.automerge.shell.syntax.parts import ASSIGNED, plain
from quality.bots.automerge.shell.syntax.words import HERE, READING
from quality.bots.automerge.shell.texts import (
    ANY_OF,
    FAILURE,
    STATUS,
    UNSURE,
    alternatives,
    changes,
    printed,
)

TRAP_WORD = re.compile(r"[\w-]+")
TRAP_SHOWN = 60
SIGNALS = frozenset({"0", "1", "2", "3", "15", "EXIT", "ERR", *(f"{start}{name}" for start in ("", "SIG") for name in ("HUP", "INT", "QUIT", "TERM"))})
ENDING = frozenset({"0", "EXIT", "SIGEXIT"})
UNSENT = ENDING | {"ERR"}
KILLERS = frozenset({"kill", "pkill", "killall"})
CLEARING = frozenset({"env", "sudo"})
BASH_ONLY = re.compile(r"&>|\[\[|\[ (?:(?!\[ )[^\]\n])* == |\becho\b(?:(?!\becho\b)[^\n])*?\\|\blocal[ \t]+\w+[ \t]*(?:[;&|\n]|$)")
PLAIN_SHELL = re.compile(r"(?:^|[/\s])(?:da)?sh\b")
STRICT = re.compile(r"-\w*e\w*")


def external(shell, node, words: list) -> int:
    """
    Args:
        shell: The Shell that runs the command.
        node: The command.
        words: Its words.

    Returns:
        How it can end, as the tracked files it runs tell or else
        without_file().
    """
    read = [text for sign, word in node.files if sign in (READING, HERE) for text in shell.scope.text(word)]
    name, known = program(words), own_name(words, shell.scope)
    merge = merge_of(name, words + read, shell.fed)
    if merge is not None:
        shell.merges.append((id(node), merge))
        shell.trail.merges()
    shell.killing = shell.killing or known in KILLERS
    if OWN_FILE.fullmatch(known) and shell.scope.unsigned:
        forget(shell, [known, known[1:-1]])
    note_writes(shell, node, known, words[start_of(words) + 1 :], read)
    left = run_later(shell, known, words)
    state = started(shell, node, name, words, read)
    if state:
        return state
    watched(shell, node, known, words + read)
    return without_file(shell, node, known, words + read) | left


def run_later(shell, name: str, words: list) -> int:
    """
    Args:
        shell: The Shell that runs the command.
        name: The program it runs.
        words: Its words.

    Returns:
        How the commands handed() to it can leave the script, which counts
        while the job is followed for a commit. Those of a `trap` cannot.
    """
    bodies, behind = handed(shell, name, words), words[start_of(words) + 1 :]
    if name == TRAP:
        for body in bodies:
            trap(shell, body, behind)
        note_trap(shell, behind)
        return 0
    left = 0
    for body in bodies:
        left |= perhaps(shell, body, None)
    return left & ~EITHER if shell.scope.unsigned else 0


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
        shell.outputs.write(said(shell, name, words, read))
    elif read or node is not shell.served:
        with shell.outputs.into(shell.outputs.sinks | shell.outputs.copied(node.words, shell.scope)):
            shell.outputs.write("\n".join(read) if read else None)


def said(shell, name: str, words: list, read: list) -> str | None:
    """
    Args:
        shell: The Shell that runs the command.
        name: The program it runs.
        words: The words behind it.
        read: The texts it reads.

    Returns:
        As texts.printed(), None too for a text that the program changes
        while the job is followed for a commit.
    """
    changed = shell.scope.unsigned and name in PRINTERS and changes([name, *words])
    return None if changed else printed(name, words, read)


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


def handed(shell, name: str, words: list) -> list:
    """
    Args:
        shell: The Shell that runs the command.
        name: The program it runs.
        words: Its words.

    Returns:
        The commands it may run, now, later or never: those in the text for
        `trap` and `eval`, and the body of every function when nobody can
        tell which program it runs. Raises Unreadable for a text that is no
        script.
    """
    start = start_of(words)
    if "$" in name or any(ANY_OF in word for word in words[: start + 1]):
        return [body for bodies in shell.scope.functions.values() for body in bodies]
    if name not in CALLERS:
        return []
    tree = shell.files.commands(script_of(shell, name, words[start + 1 :]))
    if tree is None:
        raise Unreadable
    return [tree] if tree else []


def script_of(shell, name: str, given: list) -> str:
    """
    Args:
        shell: The Shell that runs the command.
        name: One of CALLERS.
        given: The words behind it.

    Returns:
        The text it runs. Of a `trap` that is the first word alone, which is
        read so while the job is followed for a commit.
    """
    return " ".join(given[:1] if name == TRAP and shell.scope.unsigned else given)


def perhaps(shell, body: tuple, later: dict | None) -> int:
    """
    Args:
        shell: The Shell that runs it.
        body: The commands that may run or not.
        later: The variables known when it runs at a time nobody knows, None
            when it runs now, with all of them.

    Returns:
        How the commands can end.
    """
    start = shell.scope
    shell.scope = start.copy()
    if later is not None:
        shell.scope.doubt(shell.scope.texts)
        shell.scope.texts.update(later)
    before = shell.scope.copy()
    with shell.outputs.only(False) if later is None else shell.outputs.late():
        ended = shell.call(body, None, True)
    for name in before.texts.keys() | shell.scope.texts.keys():
        if before.held(name) != shell.scope.held(name):
            start.either(name, shell.scope.held(name))
    start.strict = start.strict and (shell.scope.strict or not start.unsigned)
    shell.scope = start
    return ended


def note_trap(shell, given: list) -> None:
    """
    Args:
        shell: The Shell that runs a `trap`. It notes each word that can name
            a function, which may be defined later.
        given: As in trap().
    """
    if shell.scope.unsigned:
        shell.trapped.update({word: [word, *given[1:]] for word in TRAP_WORD.findall(" ".join(given))})


def trap(shell, body: tuple, given: list) -> None:
    """
    Args:
        shell: The Shell that runs the `trap`. It is told when the commands
            can turn the failure of a check into a good end.
        body: The commands of the `trap`, or of a function it names that is
            defined behind it.
        given: What the `trap` runs and its signals. After a failure each of
            SIGNALS leaves the status of it, which is not 0. Another command
            can send any signal but those of ENDING at any time, so what the
            `trap` sets or writes then may change unseen, and the status may be a good
            one, but for UNSENT, which no command sends.
    """
    told = shell.scope.unsigned and given[1:] and SIGNALS.issuperset(given[1:])
    outer, shell.trapping, shell.changed = (shell.trapping, shell.changed), bool(told), set()
    strict, writes = shell.scope.strict, dict(shell.scope.writes)
    ends = perhaps(shell, body, {STATUS: (FAILURE,)} if told else {})
    hides = bool(shell.scope.unsigned and ends & LEFT)
    firm = hides and not told and not leaves(shell, body, (FAILURE,))
    shell.trapping, changed = outer[0], shell.changed
    shell.changed = outer[1] | changed
    shown = " ".join(" ".join(given[:1]).split())[:TRAP_SHOWN]
    if ENDING.issuperset(given[1:]):
        shell.scope.strict = strict
    elif shell.scope.unsigned:
        shell.bent |= changed
        shell.scope.doubt(changed)
        loosen(shell.scope, writes)
        note_sent(shell, body, given[1:], shown)
    if hides:
        hide(shell, shown, firm)


def note_sent(shell, body: tuple, signals: list, shown: str) -> None:
    """
    Args:
        shell: As in trap(). It notes the first one that can end it well
            when another command sends its signal.
        body: As in trap().
        signals: What it runs for.
        shown: As in hide().
    """
    if not shell.signalled and not UNSENT.issuperset(signals) and leaves(shell, body, (UNSURE,)):
        shell.signalled = shown


def leaves(shell, body: tuple, status: tuple) -> bool:
    """
    Args:
        shell: The Shell that runs a `trap`.
        body: What the `trap` runs.
        status: Every text the status of the last command may be there.

    Returns:
        Whether it can end the script well.
    """
    return bool(perhaps(shell, body, {STATUS: status}) & LEFT)


def hide(shell, shown: str, sent: bool) -> None:
    """
    Args:
        shell: The Shell that runs a `trap` that can end a failed check well.
        shown: What it runs, as the finding shows it.
        sent: True when it can do so for its signals alone, and not when it
            runs for UNSENT.
    """
    if shell.scope.hiding is not None:
        shell.hides = True
        shell.scope.hiding.add((shown, sent))


def note_signals(shell) -> None:
    """
    Args:
        shell: The Shell of a script, or of one inside it, behind its last
            command. A `trap` that can end it well at any time counts when it
            sends signals.
    """
    if shell.killing and shell.signalled:
        hide(shell, shell.signalled, True)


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


def split_by(program: str | None, code: str, scope: Scope) -> bool:
    """
    Args:
        program: The shell that runs a script, or the first line of it.
        code: The script.
        scope: The scope it runs in.

    Returns:
        Whether something in it means another thing there than in bash, while
        the job is followed for a commit.
    """
    return bool(scope.unsigned) and BASH_ONLY.search(code) is not None and PLAIN_SHELL.search(program or "") is not None


def first_flags(shell, path: str, name: str) -> list:
    """
    Args:
        shell: The Shell that runs the file.
        path: A tracked code file.
        name: The program that is named in front of it.

    Returns:
        What stands behind the program in its first line. It counts while the
        job is followed for a commit, and when no shell is named.
    """
    counts = shell.scope.unsigned and name not in SHELLS
    return shell.files.text(path).partition("\n")[0].split()[1:] if counts else []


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
        args = tuple(shell.scope.listed(node.words, words)[place + 1 :]) if sure and place < len(words) else None
        flags = texts[:place] + first_flags(shell, path, name)
        scope = shell.scope.child(given(node, shell.scope), args, any(map(STRICT.fullmatch, flags)))
        clear(scope, texts[:place])
        shell.outputs.complete = shell.outputs.complete and sure
        with shell.outputs.only(sure):
            state |= followed(shell, path, name if name in SHELLS else "", scope) | (0 if sure else EITHER)
    return state


def clear(scope: Scope, words: list) -> None:
    """
    Args:
        scope: The scope a file starts with. The variables in it may be gone
            behind one of CLEARING, while the job is followed for a commit.
        words: The words in front of the file.
    """
    cleared = scope.unsigned and not CLEARING.isdisjoint(word.rpartition("/")[2] for word in words)
    scope.doubt(settable(scope, {}, True) if cleared else ())


def unread(shell, path: str, scope: Scope, known: bool) -> None:
    """
    Args:
        shell: The Shell that runs the file.
        path: A tracked code file that nobody can follow.
        scope: The scope it starts with.
        known: Whether it ran in that scope before.
    """
    merges = shell.files.merges(path, scope)
    shell.merges += [] if known else merges
    if merges:
        shell.trail.merges()
    shell.outputs.doubt(shell.files.writes(path))
    shell.outputs.foreign()
    shell.outputs.complete = False
    if scope.unsigned:
        scattered(shell.scope)


def followed(shell, path: str, named: str, scope: Scope) -> int:
    """
    Args:
        shell: The Shell that runs the file.
        path: A tracked code file.
        named: The shell it is given to, empty when its first line names it.
        scope: The scope it starts with.

    Returns:
        TRUE, FALSE or both. A file is followed once per scope, and one that
        runs itself adds nothing that is not known yet. While the job is
        followed for a commit nobody can follow that, and a file is followed
        each time, because it can write the same again.
    """
    if path in shell.active and scope.unsigned:
        raise Unreadable
    key = (path, scope.args, scope.strict, frozenset(scope.texts.items()))
    code = shell.files.text(path)
    tree = None if split_by(named or code.partition("\n")[0], code, scope) else shell.files.tree(path)
    if tree is None:
        unread(shell, path, scope, key in shell.known)
        return shell.known.setdefault(key, EITHER)
    with shell.trail.into(tree):
        if key not in shell.known or scope.unsigned:
            shell.known[key] = EITHER
            if path not in shell.active:
                shell.active.add(path)
                returns, shell.returns = shell.returns, False
                shell.known[key] = shell.aside(tree, False, scope, 0)
                shell.returns = returns
                shell.active.discard(path)
    return shell.known[key]
