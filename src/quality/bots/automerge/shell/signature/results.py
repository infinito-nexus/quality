import re

from quality.bots.automerge.conditions import (
    LENGTH_LIMIT,
    NOTHING,
    Facts,
    pair,
    quoted,
)
from quality.bots.automerge.shell.signature.commits import NAME_IN_BRACKETS
from quality.bots.automerge.shell.signature.question import CONFIG, HOST
from quality.bots.automerge.shell.signature.verdict import denied, same
from quality.bots.automerge.shell.syntax.arithmetic import MOVING
from quality.bots.automerge.shell.texts import (
    ANYTHING,
    ENV_FILE,
    OUTPUT_FILE,
    PLAIN_WORDS,
    UNSURE,
)
from quality.embedded.workflow import scalar

VALUE_NAMED = re.compile(r"(?<![.\w])(?:env\.(\w+)|steps\.[\w-]+\.outputs\.[\w-]+)")
RESULT_NAMED = re.compile(r"(?<![.\w])steps\.[\w-]+\.(?:outcome|conclusion)\b", re.IGNORECASE)
WORD_NAMED = re.compile(r"'([^']*)'")
PAIRS_LIMIT = 10000
KEPT_WORDS = frozenset({HOST, CONFIG, "GH_REPO", "GITHUB_REPOSITORY", "GITHUB_API_URL", ENV_FILE, OUTPUT_FILE})
NOTHING_NAMED = re.compile(r"\bnull\b", re.IGNORECASE)
ZERO = re.compile(r"\s*+(?:[-+]?(?:0x)?[0.]+(?:e\d+)?)?\s*", re.IGNORECASE)
OTHER_TEXT = re.compile(r"[-+]?[0-9.][0-9a-fxo_.+-]*|\.inf|\.nan", re.IGNORECASE)
COUNT = re.compile(r"0|-?[1-9][0-9]{0,14}")


def certain(name: str, written: dict) -> bool:
    """
    Args:
        name: A name that a step can set.
        written: What it writes to one file of GitHub.

    Returns:
        Whether nothing nobody knows can set it last.
    """
    return ANYTHING not in written or name in written[ANYTHING]


def settable(scope, variables: dict, foreign: bool) -> list:
    """
    Args:
        scope: A Scope behind a step.
        variables: What the step writes to the environment.
        foreign: True when it runs a program nobody follows.

    Returns:
        The variables that may be set anew for the next steps: those not
        certain() there, those the shell sets itself, and behind such a
        program those that hold plain words, without KEPT_WORDS.
    """
    unknown = scope.texts.keys() - variables[ANYTHING] if ANYTHING in variables else set()
    found = unknown | (MOVING & scope.texts.keys() if scope.unsigned else set())
    plain = [name for name, texts in scope.texts.items() if UNSURE not in texts and any(map(PLAIN_WORDS.fullmatch, texts))] if foreign else []
    return [*found, *(name for name in plain if name not in KEPT_WORDS)]


def handed_over(node) -> str:
    """
    Args:
        node: A value of a workflow.

    Returns:
        The text a step gets for it. GitHub reads one without quotes as a
        truth value, a number or nothing when it can, and writes it in its
        own way.
    """
    text = scalar(node) or ""
    if not text or node.style:
        return text
    if text.lower() in ("true", "false"):
        return text.lower()
    if text.lower() in ("null", "~"):
        return ""
    return UNSURE + text if OTHER_TEXT.fullmatch(text) and COUNT.fullmatch(text) is None else text


def held_by(scope, named: re.Match) -> tuple:
    """
    Args:
        scope: A Scope.
        named: A match of VALUE_NAMED.

    Returns:
        Every text that the variable or output may hold, none when nothing
        is known.
    """
    if named.group(1) is None:
        return scope.context(named.group().lower())
    return scope.texts[named.group(1)] if named.group(1) in scope.texts else ()


def known(condition: str, scopes: tuple, results: dict, ran: bool) -> Facts:
    """
    Args:
        condition: The text of a step's `if:`.
        scopes: The Scope in front of the step and the one inside it, whose
            variables the condition may read.
        results: The steps.bad_results() of the steps in front of it.
        ran: False when one of those may have been skipped, because another
            one in front of it failed.

    Returns:
        Which words the results, variables and outputs in it hold, or do not
        hold, because GitHub has not verified the commit. NOTHING while no
        commit is taken for that, and for a condition past LENGTH_LIMIT.
    """
    if not scopes[0].unsigned or len(condition) > LENGTH_LIMIT:
        return NOTHING
    condition = NAME_IN_BRACKETS.sub(r".\1", condition)
    values, unlike = failures(condition, results, ran)
    for path, texts in texts_in(condition, scopes):
        values.update({path: quoted(text) for text in texts if len(texts) == 1 and same(text, text)})
    return Facts(values, frozenset(unlike | differing(condition, scopes)))


def texts_in(condition: str, scopes: tuple) -> list:
    """
    Args:
        condition: As in known().
        scopes: As in known().

    Returns:
        (path, every text it may hold, none when nobody knows) per variable
        and output in the condition. Next to a `null` nobody knows a 0,
        which GitHub takes for the same.
    """
    found = {}
    for named in {named.group(): named for named in VALUE_NAMED.finditer(condition)}.values():
        found.setdefault(named.group().lower(), set()).update(text for scope in scopes for text in held_by(scope, named))
    empty = NOTHING_NAMED.search(condition) is not None
    return [(path, set() if empty and any(text and ZERO.fullmatch(text) for text in texts) else texts) for path, texts in found.items()]


def differing(condition: str, scopes: tuple) -> set:
    """
    Args:
        condition: As in known().
        scopes: As in known().

    Returns:
        The `differ` of Facts: each variable and output in the condition with
        the words in it that it surely is not, none for a condition with more
        than PAIRS_LIMIT of these.
    """
    held = [(path, texts) for path, texts in texts_in(condition, scopes) if texts]
    words = {*WORD_NAMED.findall(condition)}
    pairs = [(path, texts, word) for path, texts in held for word in words] if len(held) * len(words) <= PAIRS_LIMIT else []
    return {pair(path, quoted(word)) for path, texts, word in pairs if all(denied(text, word, scopes[0].unsigned) for text in texts)}


def failures(condition: str, results: dict, ran: bool) -> tuple:
    """
    Args:
        condition: As in known().
        results: As in known().
        ran: As in known().

    Returns:
        The `values` and the `differ` of Facts, for each result in it that
        cannot be `success`.
    """
    named = [path for path in map(str.lower, RESULT_NAMED.findall(condition)) if path in results]
    return {path: quoted("failure") for path in named if ran and results[path]}, {pair(path, quoted("success")) for path in named}
