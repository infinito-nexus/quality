import re
from contextlib import contextmanager

from quality.bots.automerge.shell.commands.names import NO_MORE_OPTIONS, TRAP
from quality.bots.automerge.shell.ends import LEFT
from quality.bots.automerge.shell.signature.streams.files import loosen
from quality.bots.automerge.shell.syntax.parts import written
from quality.bots.automerge.shell.texts import FAILURE, STATUS, UNSURE

TRAP_WORD = re.compile(r"[\w-]+")
TRAP_SHOWN = 60
SIGNALS = frozenset({"0", "1", "2", "3", "15", "EXIT", "ERR", *(f"{start}{name}" for start in ("", "SIG") for name in ("HUP", "INT", "QUIT", "TERM"))})
ENDING = frozenset({"0", "EXIT", "SIGEXIT"})
UNSENT = ENDING | {"ERR"}


@contextmanager
def quoting(shell, shown: str | None):
    """
    Args:
        shell: The Shell that runs commands.
        shown: What a finding shows of a `trap` among them, None where it
            shows the `trap` itself.
    """
    outer, shell.quoted = shell.quoted, shown
    yield
    shell.quoted = outer


def shown_of(shell, node) -> str:
    """
    Args:
        shell: The Shell that runs the command.
        node: The command.

    Returns:
        What a `trap` runs, or the whole of another command, as the script
        writes it. In a text that a command runs, values are filled in, so
        that command is shown instead.
    """
    if shell.quoted is not None:
        return shell.quoted
    words = [written(word) for word in node.words]
    behind = words[words.index(TRAP) + 1 :] if TRAP in words else [" ".join(words)]
    return " ".join("".join(behind[behind[:1] == [NO_MORE_OPTIONS] :][:1]).split())[:TRAP_SHOWN]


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


def trap(shell, body: tuple, given: list, shown: str) -> int:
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
        shown: What it runs, as the finding shows it.

    Returns:
        How the commands can leave the script now, which those of a `trap`
        never do.
    """
    told = shell.scope.unsigned and given[1:] and SIGNALS.issuperset(given[1:])
    outer, shell.trapping, shell.changed = (shell.trapping, shell.changed), bool(told), set()
    strict, writes = shell.scope.strict, dict(shell.scope.writes)
    ends = perhaps(shell, body, {STATUS: (FAILURE,)} if told else {})
    hides = bool(shell.scope.unsigned and ends & LEFT)
    firm = hides and not told and not leaves(shell, body, (FAILURE,))
    shell.trapping, changed = outer[0], shell.changed
    shell.changed = outer[1] | changed
    if ENDING.issuperset(given[1:]):
        shell.scope.strict = strict
    elif shell.scope.unsigned:
        shell.bent |= changed
        shell.scope.doubt(changed)
        loosen(shell.scope, writes)
        note_sent(shell, body, given[1:], shown)
    if hides:
        hide(shell, shown, firm)
    return 0


def note_sent(shell, body: tuple, signals: list, shown: str) -> None:
    """
    Args:
        shell: As in trap(). It notes the first one that can end it well
            when another command sends its signal.
        body: As in trap().
        signals: What it runs for.
        shown: As in trap().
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
        shown: As in trap().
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
