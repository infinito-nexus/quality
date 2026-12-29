from collections import Counter
from dataclasses import replace

from quality.bots.automerge.shell.signature.streams.files import (
    keep,
    moved,
    named_in,
    place_of,
)
from quality.bots.automerge.shell.signature.streams.speech import (
    FOLDER,
    FOLDERS,
    TEE_REPLACES,
    fed,
    heard,
    says,
    told,
)
from quality.bots.automerge.shell.signature.streams.terminal import NO_FILES
from quality.bots.automerge.shell.signature.verdict import TESTS, heeded, unheeded
from quality.bots.automerge.shell.syntax.grammar import Group, Simple
from quality.bots.automerge.shell.syntax.names import LOOKING, TEE
from quality.bots.automerge.shell.syntax.words import EMPTYING, HERE, READING
from quality.bots.automerge.shell.texts import UNSURE


def kept(node, ways: list, scope) -> list:
    """
    Args:
        node: A command or a block with redirections.
        ways: The scope's called() of its words, none for a block.
        scope: The scope it runs in.

    Returns:
        (file, every text it may write there, none when nobody can tell) per
        file it writes, while the job is followed for a commit.
    """
    if not scope.unsigned:
        return []
    written = [(sign, scope.text(word)) for sign, word in node.files if sign.endswith(EMPTYING)]
    texts = written and says(replace(node, files=tuple(filter(read_in, node.files))), scope)
    found = [pair for sign, paths in written for pair in redirected(sign, paths, texts)]
    return found + [pair for words in ways for pair in touched(words, node, len(ways) == 1, scope)]


def read_in(redirection: tuple) -> bool:
    return redirection[0] in (READING, HERE)


def redirected(sign: str, paths: tuple, texts: tuple) -> list:
    """
    Args:
        sign: A redirection of a command into a file.
        paths: Every file it may name.
        texts: Every text the command may print, none when nobody can tell.

    Returns:
        As kept(), for this redirection.
    """
    names = [path for path in paths if path not in NO_FILES]
    if sign != EMPTYING or len(names) != 1:
        return [(name, ()) for name in names]
    return [(names[0], texts)]


def touched(words: list, node: Simple, sure: bool, scope) -> list:
    """
    Args:
        words: The words of a command.
        node: The command.
        sure: True when this is the only way to read its words.
        scope: The scope it runs in.

    Returns:
        As kept(), for the files it is given by name.
    """
    name, *rest = words if words else [""]
    if name == TEE:
        return copied(rest, heard(node, scope) if sure else ())
    if name in LOOKING | TESTS:
        return []
    return [(FOLDER, ()) for _name in FOLDERS.intersection([name])] + [(path, ()) for path in named_in(scope, rest)]


def copied(rest: list, texts: tuple) -> list:
    """
    Args:
        rest: The words behind `tee`.
        texts: Every text it may read, none when nobody can tell.

    Returns:
        As kept(). It adds to the files with any other option than those of
        TEE_REPLACES.
    """
    flags = [word for word in rest if word[:1] == "-"]
    known = texts if all(map(TEE_REPLACES.fullmatch, flags)) else ()
    return [(word, known) for word in rest if word not in flags]


def note(wrote: list, scope, ends: bool) -> dict:
    """
    Args:
        wrote: What kept() found.
        scope: Gets what is in the files from now on.
        ends: True when a failure of the command ends the script.

    Returns:
        What the scope holds instead behind a good end of the command.
    """
    for path, texts in wrote:
        if path == FOLDER:
            moved(scope)
        else:
            known = heeded(texts) if ends else unheeded(texts)
            keep(scope, path, known if texts else (UNSURE,))
    return {place_of(path): heeded(texts) for path, texts in wrote if texts}


def staged(stages: tuple, scope) -> tuple:
    """
    Args:
        stages: The stages of a pipe.
        scope: What the variables and files hold in front of it.

    Returns:
        (the scope each stage runs in, what kept() finds of all of them). A
        file that one stage writes is no source for the ones behind it, which
        run at the same time.
    """
    if not scope.unsigned:
        return [scope.copy() for _stage in stages], []
    scopes, wrote, found, inner = [], [], [], scope.copy()
    for stage in stages:
        note([(path, ()) for path, _texts in found], inner, False)
        scopes.append(inner)
        ways = inner.called(stage.words) if isinstance(stage, Simple) else []
        found = kept(stage, ways, inner) if isinstance(stage, (Simple, Group)) else []
        wrote += found
        inner = fed(inner, told(stage, inner)).copy()
    return scopes, wrote


def once_written(wrote: list, writers: Counter) -> list:
    """
    Args:
        wrote: What kept() finds of the stages of a pipe.
        writers: The place_of() each file to how many stages write it,
            themselves or in a function, a loop or a script they run.

    Returns:
        All of it. Nobody can tell which of two stages writes the same file
        last.
    """
    return [(path, texts if writers[place_of(path)] == 1 else ()) for path, texts in wrote]
