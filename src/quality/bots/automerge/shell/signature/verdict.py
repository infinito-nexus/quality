import re

from quality.bots.automerge.shell.texts import FAILURE, PLAIN_WORDS, SUCCESS

VERDICT, BARE = "\0verdict\0", "\0bare\0"
FRESH, LOST, VOID = "\0fresh\0", "\0lost\0", "\0void\0"
MARKS = re.compile(f"{BARE}|{FRESH}|{LOST}|{VOID}")
ANSWER, END = "\0answer\0", "\0"
VERIFIED = "true"
FOR_TRUE = frozenset({VERIFIED, "^true$", "^true", "true$"})
TESTS = frozenset({"test", "[", "[["})
UNVERIFIED = frozenset({"", "false", "null"})
OTHER_WORDS = re.compile(r"(?!.*true)[\w .,:;!/-]*", re.IGNORECASE)


def unmarked(text: str) -> str:
    return MARKS.sub("", text)


def heeded(texts) -> tuple:
    """
    Args:
        texts: What a command prints. An answer of GitHub is FRESH while
            nobody knows what a failure of the request does: `gh` prints the
            error then.

    Returns:
        The same behind a command whose failure ends the script.
    """
    return tuple(text.replace(FRESH, "") for text in texts)


def unheeded(texts) -> tuple:
    """
    Returns:
        The same where the script goes on after a failure: each FRESH answer
        is LOST, it may be an error or nothing at all.
    """
    return tuple(text.replace(FRESH, LOST) for text in texts)


def unsure(text: str) -> bool:
    """
    Returns:
        Whether the text may be nothing at all since a request may have failed.
    """
    return LOST in text or VOID in text


def answer(way: tuple, commit: str) -> str:
    """
    Args:
        way: The names that lead from what a command prints to whether GitHub
            verified the commit, none for just that.
        commit: What commits.fixed() returned, empty for no such commit.

    Returns:
        The text that stands for it, empty without a commit.
    """
    if not commit:
        return ""
    return f"{ANSWER}{'.'.join(way)}{END}{commit}" if way else VERDICT + commit


def opened(text: str) -> tuple | None:
    """
    Args:
        text: What a variable or a file holds or a command prints.

    Returns:
        (way, commit) as answer() takes them, None for any other text.
    """
    text = unmarked(text)
    if text.startswith(VERDICT):
        return (), text.removeprefix(VERDICT)
    way, sign, commit = text.removeprefix(ANSWER).partition(END)
    return (tuple(way.split(".")), commit) if text.startswith(ANSWER) and sign else None


def refused(text: str, unsigned: str) -> bool:
    """
    Returns:
        Whether the text is GitHub's answer about the commit that is not
        verified, or plain words without `true` in them.
    """
    return OTHER_WORDS.fullmatch(text) is not None or unmarked(text) == VERDICT + unsigned


def denied(left: str, right: str, unsigned: str) -> bool:
    """
    Returns:
        Whether the two differ for sure, without a look at the case: plain
        words, the status of a failure and 0, or GitHub's answer about the
        commit that is not verified and a word that is no such answer.
    """
    texts = {unmarked(text).lower() for text in (left, right)}
    if len(texts) == 1 or texts == {FAILURE, SUCCESS}:
        return len(texts) != 1
    others = texts - {VERDICT + unsigned.lower()}
    return all(map(PLAIN_WORDS.fullmatch, others)) and (len(others) != 1 or UNVERIFIED.isdisjoint(others))


def same(left: str, right: str) -> bool:
    """
    Returns:
        Whether both are the same plain words for sure.
    """
    return left == right and PLAIN_WORDS.fullmatch(left) is not None


def bared(text: str) -> str:
    """
    Args:
        text: What stands in a command without quotes.

    Returns:
        The text, GitHub's answer about a commit with BARE in front, since it
        makes no word when it is empty.
    """
    return BARE + text if unmarked(text).startswith(VERDICT) else text


def pasted(text: str) -> str:
    """
    Args:
        text: What GitHub writes into a script in place of a `${{ }}`.

    Returns:
        The text, with BARE in front of an answer that may be an error, since
        that closes the quotes around it and makes several words.
    """
    return BARE + unmarked(text) if text.startswith((FRESH, LOST)) else text


def handed_on(words: list) -> list:
    """
    Args:
        words: The words of a command.

    Returns:
        Per way what its program gets. Only a test cares whether GitHub's
        answer stood without quotes. For any other program an empty one that
        made no word lets those behind it move up.
    """
    if not any(BARE in word for word in words) or not TESTS.isdisjoint(words):
        return [words]
    kept = [word.replace(BARE, "") for word in words]
    moved = [word.replace(BARE, "") for word in words if not word.startswith(BARE)]
    return [kept] if kept[: len(moved)] == moved else [kept, moved]
