import re

from quality.bots.automerge.calls import start_of
from quality.bots.automerge.shell.signature.commits import HARMLESS_VALUE
from quality.bots.automerge.shell.signature.streams.files import scattered
from quality.bots.automerge.shell.signature.streams.speech import says, silent
from quality.bots.automerge.shell.signature.streams.terminal import ERRORS, TERMINAL
from quality.bots.automerge.shell.signature.verdict import (
    VERDICT,
    unmarked,
)
from quality.bots.automerge.shell.syntax.names import (
    GREPS,
    LOOKING,
    PRINTERS,
    TEE,
)
from quality.bots.automerge.shell.texts import printed

WORDLESS = frozenset({"sleep", "date", "mktemp", "seq", "rm", "mkdir", "cd", "wait", "uuidgen"})
GH = "gh"
KNOWN = WORDLESS | LOOKING | {TEE, "tr", "cut", "sort", "uniq", "basename", "dirname", GH}
GH_ASKING = frozenset({"api", "search", "status"})
GH_GROUPS = frozenset({"pr", "issue", "run", "workflow", "release", "repo", "label", "cache", "ruleset", "variable", "secret"})
GH_SHOWING = frozenset({"view", "list", "diff", "checks", "status", "watch", "get"})
GH_QUIET = {
    *(("pr", verb) for verb in ("merge", "comment", "edit", "review", "close", "reopen", "ready")),
    *(("issue", verb) for verb in ("comment", "edit", "close", "reopen")),
    *(("label", verb) for verb in ("create", "edit")),
    ("workflow", "run"),
}
GREP_QUIET = re.compile(r"-(?=\w*q)\w+|--quiet")
OLD_OUTPUT = "::set-output"
UNKNOWN_TEXT = re.compile(r"[$\0]")


def watched(shell, node, name: str, texts: list) -> None:
    """
    Args:
        shell: The Shell that runs the command. While the job is followed for
            a commit it is told when the command may write an output of the
            step or a file that nobody sees.
        node: The command.
        name: The program it runs, no tracked file.
        texts: Its words and what it reads.
    """
    if not shell.scope.unsigned:
        return
    known = name in KNOWN and (name != GH or own_of(texts) or told_by(texts) in GH_QUIET)
    if not known:
        scattered(shell.scope)
        shell.outputs.foreign()
    if not known or not (hidden(shell, node) or readable(name, texts, shell.scope.unsigned)):
        shell.outputs.complete = False


def told_by(texts: list) -> tuple:
    """
    Returns:
        The two words behind the `gh` of a command.
    """
    return tuple(texts[start_of(texts) + 1 :][:2])


def own_of(texts: list) -> bool:
    """
    Returns:
        Whether the words of a `gh` run a command of its own that only shows
        something, and no extension.
    """
    group, verb = (*told_by(texts), "", "")[:2]
    return group in GH_ASKING or (group in GH_GROUPS and verb in GH_SHOWING)


def hidden(shell, node) -> bool:
    """
    Returns:
        Whether nothing but GitHub's answer goes from the command to the log,
        which gets its errors too.
    """
    targets = {word_of(word) for _sign, word in node.files}
    if ERRORS in targets or not TERMINAL.isdisjoint(targets.union(map(word_of, node.words[1:]))):
        return False
    return shell.captured or shell.piped or bool(shell.outputs.sinks) or silent(node) or bool(says(node, shell.scope))


def word_of(word: tuple) -> str:
    return "".join(part.text for part in word)


def readable(name: str, texts: list, unsigned: str) -> bool:
    """
    Args:
        name: One of KNOWN.
        texts: As in watched().
        unsigned: As in Scope.

    Returns:
        Whether it surely prints no line to the log that starts with
        OLD_OUTPUT, which writes an output too.
    """
    if name in PRINTERS:
        said = " ".join([*texts, printed(name, texts[1:], []) or ""])
        text = HARMLESS_VALUE.sub("", unmarked(said).replace(VERDICT + unsigned, ""))
        return OLD_OUTPUT not in text and UNKNOWN_TEXT.search(text) is None
    if name in GREPS:
        return any(map(GREP_QUIET.fullmatch, texts))
    return (name in WORDLESS and OLD_OUTPUT not in " ".join(texts)) or (name == GH and told_by(texts) in GH_QUIET)
