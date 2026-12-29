from quality.bots.automerge.shell.signature.streams.terminal import AWAY, ERRORS
from quality.bots.automerge.shell.signature.verdict import OTHER_WORDS
from quality.bots.automerge.shell.syntax.grammar import Group, Simple
from quality.bots.automerge.shell.syntax.names import PRINTERS
from quality.bots.automerge.shell.syntax.words import APPENDING, EMPTYING
from quality.bots.automerge.shell.texts import printed

OF_ERRORS = f"{ERRORS}>"
WRITING = frozenset({EMPTYING, APPENDING})
WORDLESS = frozenset({"true", ":", "false", "exit", "return"})
NO_FIELDS = frozenset({"{}", "[]"})


def harmless(part, scope) -> bool:
    """
    Args:
        part: The command behind the `||` of a question.
        scope: The scope it runs in.

    Returns:
        Whether it surely prints nothing or plain words without `true` in
        them, or JSON without a field.
    """
    text = uttered(part, scope)
    return text is not None and (text.strip() in NO_FIELDS or OTHER_WORDS.fullmatch(text) is not None)


def plainly(part, scope) -> str:
    """
    Args:
        part: One that is harmless().
        scope: As in harmless().

    Returns:
        The plain words it prints. JSON without a field counts as none, since
        the answer in front of it may be missing anyway.
    """
    text = uttered(part, scope).strip()
    return "" if text in NO_FIELDS else text


def uttered(part, scope) -> str | None:
    """
    Args:
        part: As in harmless().
        scope: As in harmless().

    Returns:
        The plain text it prints, None when nobody can tell.
    """
    texts = [None]
    if isinstance(part, Group):
        texts = [uttered(each, scope) for each in part.body]
    elif isinstance(part, Simple):
        ways = scope.called(part.words)
        texts = [worded(ways[0]) if len(ways) == 1 else None]
    if None in texts:
        return None
    targets = targets_of(part, scope)
    if targets:
        return "" if all(sign in WRITING and path in AWAY for sign, path in targets) else None
    return "".join(texts)


def targets_of(part, scope) -> list:
    """
    Returns:
        (sign, file) per redirection of a command, but those of its errors.
    """
    return [(sign, text) for sign, word in part.files if not sign.startswith(OF_ERRORS) for text in scope.text(word)]


def worded(words: list) -> str | None:
    """
    Args:
        words: The words of a command.

    Returns:
        The text it prints, None for any other program than those that only
        print or end the script.
    """
    name = "".join(words[:1])
    if name in WORDLESS:
        return ""
    return printed(name, words[1:], []) if name in PRINTERS else None
