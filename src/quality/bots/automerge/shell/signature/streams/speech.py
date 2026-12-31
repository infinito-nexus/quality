import re
from dataclasses import replace
from itertools import dropwhile, filterfalse, takewhile

from quality.bots.automerge.shell.signature.filters import filtered
from quality.bots.automerge.shell.signature.question import (
    CONFIG,
    GITHUB,
    HOST,
    replied,
)
from quality.bots.automerge.shell.signature.streams.fallback import (
    OF_ERRORS,
    harmless,
    plainly,
)
from quality.bots.automerge.shell.signature.streams.files import (
    FILE,
    filed,
)
from quality.bots.automerge.shell.signature.verdict import (
    FOR_TRUE,
    FRESH,
    OTHER_WORDS,
    VERDICT,
    opened,
    refused,
    unheeded,
    unmarked,
    unsure,
)
from quality.bots.automerge.shell.syntax.grammar import (
    Chain,
    Group,
    Pipe,
    Simple,
)
from quality.bots.automerge.shell.syntax.names import TEE
from quality.bots.automerge.shell.syntax.words import EMPTYING, HERE, READING
from quality.bots.automerge.shell.texts import changes, printed

STDIN = "\0stdin\0"
CARRIED = (STDIN, FILE)
OR_ELSE = "||"
FOLDERS = frozenset({"cd", "pushd", "popd"})
FIRST_LINE = re.compile(r"(?:-n ?|--lines[= ]|-)1(?: |$)")
FOLDER = "\0folder\0"
SAID = "said"
SAYING_LIMIT = 1000
JQ, GREP = "jq", "grep"
TIMEOUT, COMMAND = "timeout", "command"
DURATION = re.compile(r"[0-9.]+[smhd]?")
TEE_REPLACES = re.compile(r"-[ip]+")
JQ_FLAGS = re.compile(r"-[recM]+|--raw-output|--exit-status|--compact-output")
GREP_LAST = re.compile(r"-[qxwiFE]*e")
JQ_FAILS = re.compile(r"-\w*e\w*|--exit-status")
GREP_FLAGS = re.compile(r"-[qxwiFE]+|-m1|--quiet|--line-regexp|--word-regexp|--ignore-case")


def given_to(scope) -> tuple:
    """
    Returns:
        Every text a command may read from its standard input, none when
        nobody can tell.
    """
    return scope.texts[STDIN] if STDIN in scope.texts else ()


def fed(scope, given: tuple):
    """
    Args:
        scope: What the variables and files hold.
        given: The given_to() the result.

    Returns:
        The scope a command that reads it runs in.
    """
    if given == given_to(scope):
        return scope
    texts = {name: held for name, held in scope.texts.items() if name != STDIN}
    return replace(scope, texts={**texts, STDIN: given} if given else texts)


def heard(node, scope) -> tuple:
    """
    Args:
        node: A command or a block with redirections.
        scope: The scope it runs in.

    Returns:
        What it reads, as given_to() tells, from a file or a text too.
    """
    sources = [(sign, word) for sign, word in node.files if sign in (READING, HERE)] if scope.unsigned else []
    if not sources:
        return given_to(scope)
    sign, word = sources[-1]
    texts = scope.text(word)
    return tuple(map(str.strip, texts)) if sign == HERE else read_from(list(texts), (), scope)


def read_from(paths: list, given: tuple, scope) -> tuple:
    if len(paths) > 1:
        return ()
    return filed(scope, paths[0]) if paths else given


def by_gh(words: list, _given: tuple, scope) -> tuple:
    given = scope.texts
    known = CONFIG not in given and (HOST not in given or given[HOST] == (GITHUB,))
    return (FRESH + replied(words),) if known and replied(words) else ()


def by_printer(words: list, _given: tuple, _scope) -> tuple:
    text = printed(words[0], words[1:], [])
    text = None if text is not None and changes(words) else text
    return () if text is None else (text.strip(),)


def by_cat(words: list, given: tuple, scope) -> tuple:
    return read_from(words[1:], given, scope)


def by_tee(_words: list, given: tuple, _scope) -> tuple:
    return given


def read_by(words: list, given: tuple, scope) -> tuple:
    """
    Returns:
        What a `jq` reads, as by_words() takes its arguments, none without a
        program.
    """
    rest = [*filterfalse(JQ_FLAGS.fullmatch, words[1:])]
    return read_from(rest[1:], given, scope) if rest else ()


def by_jq(words: list, given: tuple, scope) -> tuple:
    texts = read_by(words, given, scope)
    return tuple(filtered(text, program) for program in [*filterfalse(JQ_FLAGS.fullmatch, words[1:])][:1] for text in texts)


def by_head(words: list, given: tuple, scope) -> tuple:
    """
    Returns:
        What a `head` or a `tail` prints that keeps one line, as by_words()
        takes its arguments. Whether GitHub verified a commit has one line, a
        larger part of its answer may have more.
    """
    rest = FIRST_LINE.sub("", " ".join(words[1:]), count=1)
    texts = read_from(rest.split(), given, scope) if FIRST_LINE.match(" ".join(words[1:])) else ()
    return texts if all(opened(text) is None or not opened(text)[0] for text in texts) else ()


SPEAKERS = {"gh": by_gh, "head": by_head, "tail": by_head, "echo": by_printer, "printf": by_printer, "cat": by_cat, TEE: by_tee, JQ: by_jq}


def by_words(words: list, given: tuple, scope) -> tuple:
    """
    Args:
        words: The words of a command.
        given: What it reads, as given_to() tells.
        scope: The scope it runs in.

    Returns:
        Every text it may print, all of them readable(), else none. Behind
        a `timeout` or `command` stands a program, never a function.
    """
    name = words[0] if words else ""
    if name in scope.functions:
        scope.followed[SAID] += 1
        bodies = scope.functions[name] if scope.followed[SAID] <= SAYING_LIMIT else []
        texts = told(Group(bodies[0], False, ()), replace(fed(scope, given), args=tuple(words[1:]))) if len(bodies) == 1 else ()
    else:
        plain = unwrapped(words)
        texts = SPEAKERS[plain[0]](plain, given, scope) if plain and plain[0] in SPEAKERS else ()
    return texts if all(map(readable, texts)) else ()


def readable(text: str) -> bool:
    """
    Returns:
        Whether the text is opened(), or plain words without `true` in them
        that a script says when GitHub gives no answer.
    """
    return opened(text) is not None or (bool(text) and OTHER_WORDS.fullmatch(text) is not None)


def started(words: list, scope) -> list:
    """
    Args:
        words: The words of a command.
        scope: The scope it runs in.

    Returns:
        Those of a function of the script as they stand, else unwrapped().
    """
    return words if words[:1] and words[0] in scope.functions else unwrapped(words)


def unwrapped(words: list) -> list:
    """
    Args:
        words: The words of a command.

    Returns:
        Those of the command that a `timeout` or `command` in front of it
        starts.
    """
    if words[:1] == [COMMAND]:
        return words[1:]
    if words[:1] != [TIMEOUT]:
        return words
    rest = [*dropwhile(lambda word: word.startswith("--") and "=" in word, words[1:])]
    return rest[1:] if rest and DURATION.fullmatch(rest[0]) else words


def elsewhere(word: tuple, scope) -> bool:
    """
    Returns:
        Whether a word in front of a command lets `gh` ask another host than
        GitHub.
    """
    return word[0].text.startswith(HOST) and scope.assignment(word) != (HOST, (GITHUB,))


def simply(node: Simple, scope) -> tuple:
    if not node.words:
        return heard(node, scope)
    if silent(node) or any(elsewhere(word, scope) for word in node.words):
        return ()
    given = heard(node, scope)
    found = [by_words(words, given, scope) for words in scope.called(node.words)]
    return tuple(dict.fromkeys(text for texts in found for text in texts)) if all(found) else ()


def says(node, scope) -> tuple:
    """
    Args:
        node: A command.
        scope: The scope it runs in.

    Returns:
        Every text it may print, each of them readable() and one of them
        opened(): GitHub's answer about a commit or a part of it. None when it
        may print anything else.
    """
    texts = told(node, scope)
    return texts if any(map(opened, texts)) else ()


def told(node, scope) -> tuple:
    """
    Returns:
        As says(), also for a command that prints only plain words.
    """
    return BY_KIND[type(node)](node, scope) if type(node) in BY_KIND else ()


def by_chain(node: Chain, scope) -> tuple:
    if not all(sign == OR_ELSE and harmless(part, scope) for sign, part in node.rest):
        return ()
    texts = unheeded(told(node.first, scope))
    return (*texts, *filter(None, (plainly(part, scope) for _sign, part in node.rest))) if texts else ()


def by_pipe(node: Pipe, scope) -> tuple:
    given = given_to(scope)
    for stage in node.stages:
        given = told(stage, fed(scope, given))
    return unheeded(given)


def by_group(node: Group, scope) -> tuple:
    return told(node.body[0], fed(scope, heard(node, scope))) if len(node.body) == 1 and not silent(node) else ()


BY_KIND = {Chain: by_chain, Pipe: by_pipe, Group: by_group, Simple: simply}


def silent(node) -> bool:
    """
    Returns:
        Whether a command or a block prints into a file.
    """
    return any(sign.endswith(EMPTYING) and not sign.startswith(OF_ERRORS) for sign, _word in node.files)


def spoken(part, scope) -> tuple:
    """
    Args:
        part: A substitution of a script.
        scope: What the variables and files hold.

    Returns:
        As says(), and notes for which commits a script asks for the answer.
    """
    texts = says(part.inner[0], scope) if len(part.inner) == 1 else ()
    return noted(texts, scope)


def noted(texts: tuple, scope) -> tuple:
    scope.asked.update(text.removeprefix(VERDICT) for text in map(unmarked, texts) if text.startswith(VERDICT))
    return texts


def looks_for_true(words: list) -> bool:
    """
    Args:
        words: The options and the pattern behind `grep`.

    Returns:
        Whether it fails unless a line has `true` in it, which no other
        answer of GitHub has.
    """
    *flags, pattern = words
    named = bool(flags) and GREP_LAST.fullmatch(flags[-1]) is not None
    return pattern in FOR_TRUE and all(map(GREP_FLAGS.fullmatch, flags[: len(flags) - named]))


def examined(words: list, given: tuple, scope) -> tuple:
    """
    Args:
        words: The words of a command.
        given: What it reads, as given_to() tells.
        scope: The scope it runs in.

    Returns:
        The texts of which each has to be `true` for a good end of a `jq -e`
        or a `grep`, none for any other command.
    """
    name, *rest = words if words else [""]
    if name in scope.functions:
        return ()
    if name == JQ and any(map(JQ_FAILS.fullmatch, filter(JQ_FLAGS.fullmatch, rest))):
        return () if any(map(unsure, read_by(words, given, scope))) else by_words(words, given, scope)
    flags = [*takewhile(lambda word: word[:1] == "-", rest)]
    pattern, paths = rest[len(flags) : len(flags) + 1], rest[len(flags) + 1 :]
    return read_from(paths, given, scope) if name == GREP and pattern and looks_for_true(flags + pattern) else ()


def fails(node: Simple, ways: list, scope) -> bool:
    """
    Args:
        node: A command.
        ways: The scope's called() of its words.
        scope: The scope it runs in.

    Returns:
        Whether it fails because GitHub did not verify the commit the scope
        takes for not verified.
    """
    ways = [started(words, scope) for words in ways]
    if not scope.unsigned or not any(words[:1] in ([JQ], [GREP]) for words in ways):
        return False
    given = heard(node, scope)
    found = [noted(examined(words, given, scope), scope) for words in ways]
    return all(texts and all(refused(text, scope.unsigned) for text in texts) for texts in found)
