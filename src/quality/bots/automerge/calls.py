import re
from dataclasses import dataclass
from itertools import pairwise

from quality.bots.automerge.shell.scope import Scope
from quality.bots.automerge.shell.signature.commits import HEAD
from quality.bots.automerge.shell.syntax.names import GREPS
from quality.bots.automerge.shell.syntax.parts import ASSIGNED
from quality.bots.automerge.shell.texts import ANY_OF, alternatives
from quality.embedded.statements import closing

GRAPHQL = r"\bmergePullRequest\b|\benablePullRequestAutoMerge\b|\benqueuePullRequest\b"
ACTIONS = r"(?i:auto[-_]?merge|merge[-_]?(?:me|pull|pr|dependabot)|(?:pull[-_]?request|\bpr)[-_]?merge)"
MERGING_ACTION = re.compile(ACTIONS)
MERGE_WORD = re.compile(rf"\bmerge\b(?!-)|{GRAPHQL}|{ACTIONS}")
GRAPHQL_MERGE = re.compile(GRAPHQL)
MERGE_TEXT = re.compile(
    r"\bgh\s+pr\s+(?:(?:-R|--repo)[\s=]\s*\S+\s+)?merge\b|\bpulls/[^\s'\"]{0,200}/merge\b|\bpulls\.merge\b"
    r"|\bpulls\[[\"'`]merge[\"'`]\]|[\"']pr[\"']\s*,\s*[\"']merge[\"']|" + GRAPHQL
)
SCRIPT_MERGE = re.compile(r"\bpulls(?:\.merge|\[[\"'`]merge[\"'`]\])\s*\(")
SCRIPT_SHA = re.compile(r"\bsha\s*:\s*([^,}\n]+)|[{,]\s*(sha)\s*(?=[,}])")
SCRIPT_ENV = re.compile(r"process\.env\.(\w+)")
SCRIPT_VALUE = re.compile(r"(?<![\w.$])([A-Za-z_$][\w$]*)\s*=(?![=>])\s*([^;\n]+)")
SCRIPT_HEAD = "context.payload.pull_request.head.sha"
SCRIPT_EVENT = "context.payload."
SCRIPT_CONTEXT = {SCRIPT_EVENT: "github.event.", "context.sha": "github.sha"}
SCRIPT_COMMENT = re.compile(
    r"""(\\.|"[^"\\\n]*(?:\\.[^"\\\n]*)*"?|'[^'\\\n]*(?:\\.[^'\\\n]*)*'?|`[^`\\]*(?:\\.[^`\\]*)*`?)"""
    r"""|//[^\n]*|/\*.*?(?:\*/|\Z)""",
    re.DOTALL,
)
READ_REQUEST = re.compile(r"\bGET\s+[^\s'\"`]+")
SHA_FIELD = re.compile(r"(?:-[fF]|--(?:raw-)?field=)?sha=(.*)", re.DOTALL)
REPOSITORY = ("-R", "--repo")
OTHER_METHODS = frozenset({"GET", "HEAD", "POST", "PATCH", "DELETE"})
NO_AUTO = "--disable-auto"
ADMIN_FLAG = "--admin"
NO_ADMIN = "--admin=false"
FREE_TEXT = ("-b", "--body", "-t", "--subject", "-F", "--body-file", "-A", "--author-email")
PREFIXES = frozenset({"sudo", "env", "exec", "command", "builtin", "nohup", "time"})
SHELLS = frozenset({"bash", "sh", "dash", "zsh", "ksh"})
INTERPRETERS = SHELLS | {"source", "python", "python3", "node"}
FEEDERS = INTERPRETERS | {".", "xargs", "parallel"}
AWKS = frozenset({"awk", "gawk", "mawk"})
INVERTED = re.compile(r"-(?=\w*v)\w+|--invert-match")
READERS = GREPS.union(
    AWKS,
    ("echo", "printf", "cat", "tee", "head", "tail", "jq", "yq", "sed", "git", "diff", "cp", "mv", "rm", "ls", "chmod", "mkdir", "tar"),
    ("shellcheck", "shfmt", "yamllint", "actionlint", "sha256sum"),
)


@dataclass(frozen=True)
class Merge:
    """
    Args:
        commits: Every text it gives as the commit it expects, none when it
            names no commit.
        admin: True when it asks to skip the required checks.
    """

    commits: tuple
    admin: bool

    @property
    def pinned(self) -> bool:
        """
        Returns:
            Whether it names the head commit of the labeled event and
            nothing else.
        """
        return bool(self.commits) and all(text == HEAD for text in self.commits)


UNREAD = Merge((), False)


def start_of(words: list) -> int:
    """
    Returns:
        The place of the program the words run, behind variables set for it
        and programs that only start another.
    """
    return next((place for place, word in enumerate(words) if word not in PREFIXES and ASSIGNED.match(word) is None), len(words))


def program(words: list) -> str:
    """
    Returns:
        The name of the program the words run, without its folder.
    """
    return "".join(words[start_of(words) :][:1]).rsplit("/", 1)[-1]


def feeds(words: list) -> bool:
    """
    Args:
        words: The words of a command behind a pipe.

    Returns:
        Whether it runs what it reads, over another program such as
        `timeout` too.
    """
    return program(words) not in READERS and any(word.rsplit("/", 1)[-1] in FEEDERS for word in alternatives(words))


def compares(name: str, words: list) -> bool:
    """
    Args:
        name: The program a command runs.
        words: Its words.

    Returns:
        Whether it fails when it does not find what it is given: a grep
        without `-v`, and an awk whose program calls `exit`.
    """
    if name in AWKS:
        return any("exit" in word for word in words)
    return name in GREPS and not any(map(INVERTED.fullmatch, words))


def options(words: list, flag: str) -> list:
    """
    Returns:
        Every value given to the flag, as the next word or behind a `=`.
    """
    after = [words[index + 1] for index, word in enumerate(words[:-1]) if word == flag]
    return after + [word[len(flag) + 1 :] for word in words if word.startswith(f"{flag}=")]


def without_repository(words: list) -> list:
    values = {place + 1 for place, word in enumerate(words) if word in REPOSITORY}
    return [word for place, word in enumerate(words) if place not in values and not word.startswith(REPOSITORY)]


def asks_admin(words: list) -> bool:
    """
    Returns:
        Whether one of the words is or can become the flag that skips the
        required checks. The text of a merge commit cannot.
    """
    given = [word for before, word in pairwise(["", *words]) if before not in FREE_TEXT and not word.startswith(FREE_TEXT)]
    return any(ADMIN_FLAG in word and word != NO_ADMIN for word in given)


def can_merge(words: list) -> bool:
    """
    Args:
        words: The alternatives() of a `gh` command.

    Returns:
        Whether it can be `gh pr merge`: the word behind `pr` says so, or it
        has more texts than anybody follows and one of them does.
    """
    pairs = set(pairwise(words))
    return ("pr", "merge") in pairs or (("pr", ANY_OF) in pairs and "merge" in words)


def cli_call(words: list) -> Merge | None:
    named = alternatives(without_repository(words))
    if not can_merge(named) or (NO_AUTO in named and ANY_OF not in named):
        return None
    return Merge(tuple(options(words, "--match-head-commit")), asks_admin(words))


def api_call(words: list) -> Merge | None:
    glued = [word[2:] for word in words if word.startswith("-X") and word[2:3] not in ("", "=")]
    methods = [*options(words, "-X"), *options(words, "--method"), *glued]
    if all(method.upper() in OTHER_METHODS for method in methods):
        return None
    if not any(word.partition("?")[0].rstrip("/").endswith("/merge") for word in words):
        return None
    return Merge(tuple(found.group(1) for word in words if (found := SHA_FIELD.fullmatch(word))), False)


def unread(words: list, pattern: re.Pattern) -> Merge | None:
    return UNREAD if any(map(pattern.search, words)) else None


def merge_of(name: str, words: list, fed: bool) -> Merge | None:
    """
    Args:
        name: The program a command runs.
        words: All its words, and what it reads from a here-document.
        fed: True when another program runs what it prints.

    Returns:
        The merge it makes, one without a pin when its text names a merge in
        a form nobody can check, such as `bash -c` or curl, else None.
    """
    if name == "gh":
        return cli_call(words) or api_call(words) or unread(words, GRAPHQL_MERGE)
    if name in READERS:
        return unread(words, MERGE_TEXT) if fed else None
    return cli_call(words) or unread(words, MERGE_TEXT)


def script_merges(text: str, scope: Scope) -> list:
    """
    Args:
        text: JavaScript code.
        scope: What its environment and the expressions in it hold.

    Returns:
        One Merge per `pulls.merge()` call, and one without a pin when the
        rest of the text names a merge in another form. Comments count for
        nothing.
    """
    text = SCRIPT_COMMENT.sub(lambda hit: hit.group(1) if hit.group(1) else " ", text)
    named = script_values(text, scope)
    found = []
    for call, later in pairwise([*SCRIPT_MERGE.finditer(text), None]):
        region = text[call.end() : later.start() if later else None]
        values = [(value or name).strip() for value, name in SCRIPT_SHA.findall(region[: closing(region, 0, "(")])]
        heads = tuple(head for value in values for head in (named[value] if value in named else script_texts(value, scope)))
        found.append(Merge(heads, False))
    return found + ([UNREAD] if MERGE_TEXT.search(READ_REQUEST.sub("", SCRIPT_MERGE.sub("", text))) else [])


def script_values(text: str, scope: Scope) -> dict:
    """
    Args:
        text: JavaScript code.
        scope: As in script_merges().

    Returns:
        Each variable it assigns to the script_texts() of every value.
    """
    found = {}
    for name, value in SCRIPT_VALUE.findall(text):
        found.setdefault(name, []).extend(script_texts(value, scope))
    return found


def script_texts(value: str, scope: Scope) -> tuple:
    text = value.strip().strip("\"'`").replace("?.", ".")
    held = SCRIPT_ENV.fullmatch(text)
    if held is not None:
        return scope.held(held.group(1))
    if text == SCRIPT_HEAD:
        return (HEAD,)
    for start, path in SCRIPT_CONTEXT.items():
        if text.startswith(start):
            return ("${{" + text.replace(start, path, 1).replace('"', "'") + "}}",)
    return scope.held(text) if text.startswith("\0") else (text,)
