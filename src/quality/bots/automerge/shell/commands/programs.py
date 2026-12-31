import re
from itertools import takewhile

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
    EXEC,
    NO_MORE_OPTIONS,
    OWN_FILE,
    TRAP,
    own_name,
)
from quality.bots.automerge.shell.commands.traps import (
    note_trap,
    perhaps,
    quoting,
    shown_of,
    trap,
)
from quality.bots.automerge.shell.ends import EITHER, FALSE, TRUE
from quality.bots.automerge.shell.outputs import unread_writes
from quality.bots.automerge.shell.scope import Scope
from quality.bots.automerge.shell.signature.results import settable
from quality.bots.automerge.shell.signature.streams.files import linked, scattered
from quality.bots.automerge.shell.signature.streams.log import watched
from quality.bots.automerge.shell.syntax.names import LOOKING, PRINTERS, TEE
from quality.bots.automerge.shell.syntax.parts import ASSIGNED, plain
from quality.bots.automerge.shell.syntax.words import HERE, READING
from quality.bots.automerge.shell.texts import (
    ANY_OF,
    alternatives,
    changes,
    printed,
)

KILLERS = frozenset({"kill", "pkill", "killall"})
CLEARING = frozenset({"env", "sudo"})
KEEPING, OPENING = frozenset({"-l", NO_MORE_OPTIONS}), ("-", "{", "$")
LINKING, COPYING = frozenset({"ln", "link", "mount"}), frozenset({"cp"})
LINKS = re.compile(r"-(?=[A-Za-z]*[ls])[A-Za-z]+|--link|--symbolic-link")
STARTED_FIRST = ("BASH_ENV", "BASHOPTS", "SHELLOPTS")
BASH_ONLY = re.compile(r"&>|\[\[|\[ (?:(?!\[ )[^\]\n])* == |\becho\b(?:(?!\becho\b)[^\n])*?\\|\blocal[ \t]+\w+[ \t]*(?:[;&|\n]|$)")
PLAIN_SHELL = re.compile(r"(?:^|[/\s])(?:da)?sh\b")
STRICT = re.compile(r"-(?=\w*e)\w+")
RUNS_ALL = re.compile(r"-[acefhlpuvxET]*|--(?:noprofile|norc|login|verbose)?")
NAMES_ONE = re.compile(r"-[acefhlpuvxET]*o")
OPTION_NAMES = frozenset({"errexit", "nounset", "pipefail", "verbose", "xtrace"})
RUNS_TEXT = re.compile(r"-(?=[A-Za-z]*c)[A-Za-z]+")
FIRST_LINE = "#!"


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
    note_links(shell.scope, known, words)
    note_writes(shell, node, known, words[start_of(words) + 1 :], read)
    left = run_later(shell, node, known, words)
    state = started(shell, node, name, words, read)
    if state:
        return state
    watched(shell, node, known, words + read)
    return without_file(shell, node, known, words + read) | left


def note_links(scope: Scope, name: str, words: list) -> None:
    """
    Args:
        scope: The scope of the script. Behind a program that gives a file a
            second name every file may be the one a command writes.
        name: The program the script runs.
        words: The words of the command.
    """
    if name in LINKING or (name in COPYING and any(map(LINKS.fullmatch, words))):
        linked(scope)


def run_later(shell, node, name: str, words: list) -> int:
    """
    Args:
        shell: The Shell that runs the command.
        node: The command.
        name: The program it runs.
        words: Its words.

    Returns:
        How the commands handed() to it can leave the script, which counts
        while the job is followed for a commit. Those of a `trap` cannot.
    """
    start = start_of(words) + 1
    behind = words[start + (name in CALLERS and words[start : start + 1] == [NO_MORE_OPTIONS]) :]
    bodies = handed(shell, name, words[:start] + behind)
    shown = shown_of(shell, node)
    left = 0
    with quoting(shell, shown):
        for body in bodies:
            shell.answering = body if name == TRAP and shell.scope.unsigned else shell.answering
            left |= trap(shell, body, behind, shown) if name == TRAP else perhaps(shell, body, None)
    if name == TRAP:
        note_trap(shell, behind)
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
    named = [word in OPTION_NAMES and NAMES_ONE.fullmatch(before) for before, word in zip(["", *words], words, strict=False)]
    return all(known or word in PREFIXES | SHELLS or word[:1] == "-" or ASSIGNED.match(word) for known, word in zip(named, words, strict=True))


def bends(words: list) -> bool:
    """
    Args:
        words: The words in front of a file.

    Returns:
        Whether a shell among them has an option under which it may not run
        all of the file as it is written.
    """
    behind = max((place + 1 for place, word in enumerate(words) if word.rpartition("/")[2] in SHELLS), default=len(words))
    followed_by = zip(words[behind:], [*words[behind + 1 :], ""], strict=False)
    named = [(word, NAMES_ONE.fullmatch(word) is not None and after in OPTION_NAMES) for word, after in followed_by]
    return any(word[:1] == "-" and not known and RUNS_ALL.fullmatch(word) is None for word, known in named)


def split_by(program: str | None, code: str, scope: Scope) -> bool:
    """
    Args:
        program: The shell that runs a script, or the first line of it.
        code: The script.
        scope: The scope it runs in.

    Returns:
        Whether something in it means another thing there than in bash, or
        bash starts with a file or with options that STARTED_FIRST names,
        while the job is followed for a commit.
    """
    if not scope.unsigned:
        return False
    if PLAIN_SHELL.search(program or "") is not None:
        return BASH_ONLY.search(code) is not None
    return any(name in scope.texts and scope.texts[name] != ("",) for name in STARTED_FIRST)


def first_flags(shell, path: str, name: str) -> list:
    """
    Args:
        shell: The Shell that runs the file.
        path: A tracked code file.
        name: The program that is named in front of it.

    Returns:
        What stands behind the program in its first line, nothing when that
        line names none. It counts while the job is followed for a commit, and
        when no shell is named.
    """
    line = shell.files.text(path).partition("\n")[0]
    counts = shell.scope.unsigned and name not in SHELLS and line.startswith(FIRST_LINE)
    return line.removeprefix(FIRST_LINE).split()[1:] if counts else []


def shell_of(name: str, front: list) -> str:
    """
    Args:
        name: The program a command runs.
        front: The words in front of a file.

    Returns:
        The program, when it is a shell that reads the file as its script.
    """
    return name if name in SHELLS and not any(map(RUNS_TEXT.fullmatch, front)) else ""


def bent(scope: Scope, front: list, first: list) -> bool:
    """
    Args:
        scope: The scope of the command.
        front: The words in front of a file.
        first: What first_flags() found in it.

    Returns:
        Whether bends() holds for one of them, while the job is followed for
        a commit.
    """
    return bool(scope.unsigned) and (bends(front) or bends(["sh", *first]))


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
        front = texts[:place]
        named = shell_of(name, front)
        first = first_flags(shell, path, named)
        sure = starts(front) and len(texts) == len(words + read) and not bent(shell.scope, front, first)
        args = tuple(shell.scope.listed(node.words, words)[place + 1 :]) if sure and place < len(words) else None
        scope = shell.scope.child(given(node, shell.scope), args, any(map(STRICT.fullmatch, front + first)))
        clear(scope, front)
        shell.outputs.complete = shell.outputs.complete and sure
        with shell.outputs.only(sure):
            state |= followed(shell, path, named, scope) | (0 if sure else EITHER)
    return state


def clear(scope: Scope, words: list) -> None:
    """
    Args:
        scope: The scope a file starts with. The variables in it may be gone
            behind one of CLEARING, or behind EXEC with an option that is
            none of KEEPING, while the job is followed for a commit.
        words: The words in front of the file.
    """
    named = [word.rpartition("/")[2] for word in words]
    behind = words[named.index(EXEC) + 1 :] if EXEC in named else []
    emptied = not KEEPING.issuperset(takewhile(lambda word: word.startswith(OPENING), behind))
    cleared = emptied or not CLEARING.isdisjoint(named)
    scope.doubt(settable(scope, {}, True) if scope.unsigned and cleared else ())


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


def lend(shell, node) -> None:
    """
    Args:
        shell: The run of the script.
        node: A command that calls a function or a sourced file. The
            variables set in front of it may stay set behind it.
    """
    for variable, texts in given(node, shell.scope).items() if shell.scope.unsigned else ():
        shell.changed.add(variable)
        shell.scope.either(variable, texts)
