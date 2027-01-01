import re

from quality.linearglob import glob_spec

BETWEEN = re.compile(r"(?<!\\)\s+")
UNSUPPORTED = re.compile(r"^!|\[")
OWNER = re.compile(r"@[\w.-]+(?:/[\w.-]+)?|[^@\s]+@[^@\s]+")
DIRECT = "/*"
EVERYTHING = "*"
OWNER_FILE = "CODEOWNERS"


def owner_rules(data: bytes) -> list:
    """
    Args:
        data: Content of a CODEOWNERS file.

    Returns:
        (line, pattern, owners in lower case) per rule, in order. GitHub
        ignores a pattern with `!` or `[ ]` and a line whose owners are not
        all a `@name`, a `@organization/team` or an email address.
    """
    found = []
    for row, line in enumerate(data.decode("utf-8", "replace").splitlines(), start=1):
        fields = [part for part in BETWEEN.split(line.split("#", 1)[0]) if part]
        if fields and UNSUPPORTED.search(fields[0]) is None and all(map(OWNER.fullmatch, fields[1:])):
            found.append((row, fields[0], [owner.lower() for owner in fields[1:]]))
    return found


def covers(pattern: str, path: str) -> bool:
    """
    Args:
        pattern: Pattern of a CODEOWNERS rule.
        path: A file path.

    Returns:
        Whether the rule covers the file. As in a .gitignore, except that
        `docs/*` covers no file of a folder below docs/.
    """
    spec = glob_spec([pattern])
    return spec.naming(path) != 0 if pattern.endswith(DIRECT) else spec.match_file(path)


def deciding(rules: list, path: str) -> tuple | None:
    """
    Returns:
        The last rule that covers the file, which alone counts, or None.
    """
    return next((rule for rule in reversed(rules) if covers(rule[1], path)), None)


def owned(rules: list, path: str, operator: str) -> bool:
    rule = deciding(rules, path)
    return rule is not None and f"@{operator.lower()}" in rule[2]


def sole_owner(rules: list, operator: str) -> bool:
    """
    Args:
        rules: The result of owner_rules().
        operator: Login of the operator.

    Returns:
        Whether the last rule for `*` names the operator and nobody else, so
        a script that reads the owners of `*` reads the operator.
    """
    named = [owners for _row, pattern, owners in rules if pattern == EVERYTHING]
    return bool(named) and named[-1] == [f"@{operator.lower()}"]
