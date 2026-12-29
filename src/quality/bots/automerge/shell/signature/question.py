import re

from quality.bots.automerge.shell.signature.commits import fixed
from quality.bots.automerge.shell.signature.filters import (
    filtered,
    of_template,
)
from quality.bots.automerge.shell.signature.verdict import answer

COMMIT_PATH = re.compile(
    r"(?:https://api\.github\.com/|\$\{GITHUB_API_URL\}/|/)?repos/(?:[^/?#]+/){1,2}commits/([^/?#]+)",
)
GIT_PATH = re.compile(
    r"(?:https://api\.github\.com/|\$\{GITHUB_API_URL\}/|/)?repos/(?:[^/?#]+/[^/?#]+|[^/?#]*\$[^/?#]*)/git/commits/([^/?#]+)",
)
GIT_WAY = ("verification", "verified")
REST_WAY = ("commit", *GIT_WAY)
GITHUB = "github.com"
HOST, CONFIG = "GH_HOST", "GH_CONFIG_DIR"
GRAPHQL = "graphql"
GRAPHQL_WAY = ("data", "repository", "object", "signature", "isValid")
QUERY = "query"
SIGNATURE_QUERY = re.compile(
    r"(?:query ?\w* ?(?:\([^(){}#]*\))? ?)?\{ ?repository ?\([^(){}#]*\) ?\{"
    r" ?object ?\( ?(?:oid|expression) ?: ?(?:\$(\w+)|\"([^\"\\]+)\") ?\) ?\{"
    r" ?\.\.\. ?on Commit ?\{ ?(?:\w+ )*signature ?\{ ?((?:\w+ )*\w+) ?\}(?: ?\w+(?: \w+)*)? ?\} ?\} ?\} ?\}"
)
FILTERS, HEADERS = frozenset({"-q", "--jq"}), frozenset({"-H", "--header"})
TEMPLATES, HOSTS = frozenset({"-t", "--template"}), frozenset({"--hostname"})
METHODS, FIELDS = frozenset({"-X", "--method"}), frozenset({"-f", "-F", "--field", "--raw-field"})
VALUED = FILTERS | TEMPLATES | HOSTS | HEADERS | METHODS | FIELDS


def options_of(words: list) -> dict | None:
    """
    Args:
        words: The words behind `gh api`.

    Returns:
        Option to its values, and the other words under an empty name; None
        when one of the options is not in VALUED.
    """
    found = {"": []}
    rest = iter(words)
    for word in rest:
        name, sign, value = word.partition("=")
        if name[:1] != "-":
            found[""].append(word)
        elif name not in VALUED or (sign and name[:2] != "--"):
            return None
        else:
            found.setdefault(name, []).append(value if sign else next(rest, ""))
    return found


def picked(options: dict, names: frozenset) -> list:
    return [value for name in sorted(names & options.keys()) for value in options[name]]


def commit_of_query(fields: list) -> str:
    """
    Args:
        fields: The `name=value` texts of a GraphQL call.

    Returns:
        The commit whose `signature { isValid }` it asks for, with other
        plain fields next to it or without, empty for a query of any other
        form.
    """
    given = dict(field.partition("=")[::2] for field in fields)
    found = SIGNATURE_QUERY.fullmatch(" ".join(given.get(QUERY, "").split()))
    if found is None or len(given) != len(fields) or GRAPHQL_WAY[-1] not in found.group(3).split():
        return ""
    variable, literal, _fields = found.groups()
    return given.get(variable, "") if variable else literal


def replied(words: list) -> str:
    """
    Args:
        words: The words of a `gh` command.

    Returns:
        The text that stands for what it prints, empty unless it is a
        `gh api` that asks GitHub about a fixed() commit.
    """
    options = options_of(words[2:]) if words[1:2] == ["api"] else None
    if options is None or len(options[""]) != 1 or not {GITHUB}.issuperset(picked(options, HOSTS)):
        return ""
    (path,), filters = options[""], [*picked(options, FILTERS), *map(of_template, picked(options, TEMPLATES))]
    text = over_graphql(options) if path == GRAPHQL else over_rest(options, path)
    if len(filters) > 1:
        return ""
    return filtered(text, filters[0]) if filters else text


def over_graphql(options: dict) -> str:
    return "" if picked(options, METHODS) else answer(GRAPHQL_WAY, fixed(commit_of_query(picked(options, FIELDS))))


def over_rest(options: dict, path: str) -> str:
    reads = picked(options, METHODS) in ([], ["GET"]) and not picked(options, FIELDS)
    for form, way in ((GIT_PATH, GIT_WAY), (COMMIT_PATH, REST_WAY)):
        found = form.fullmatch(path)
        if found is not None:
            return answer(way, fixed(found.group(1))) if reads else ""
    return ""
