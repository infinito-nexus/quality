import ast
import re
from dataclasses import dataclass

from quality import QualityError
from quality.declared import document, known_keys
from quality.gate import row_hits
from quality.generic.python import last_name, parsed
from quality.linearglob import GlobSpec, glob_spec
from quality.ruledata import require

PATH = ".quality/defaults.yml"
STRICT, PATHS, NAMES = "strict", "paths", "names"
EXAMPLES = {PATHS: "'*.py'", NAMES: "'APP_*'; leave it out where every name counts"}
DOCKERFILE_KIND, PYTHON_KIND, SHELL_KIND = "dockerfile", "python", "shell"
EMPTY = r"""(?:""|''|''''|\\"\\"|``|(?i:false|none|null|nil|undefined)|\[\s*\]|\{\s*\}|\(\s*\))?"""
EXPANSION = re.compile(rf"\$\{{(?P<name>[A-Za-z_]\w*):?(?P<sets>[-=])(?P<value>\s*+{EMPTY}\s*+)\}}")
ARGUMENTS = re.compile(r"[ \t]*+ARG[ \t]", re.IGNORECASE)
ARGUMENT = re.compile(rf"(?<=[ \t])(?P<name>\w++)=(?P<value>{EMPTY})(?=[ \t]|$)")
READERS = frozenset({"get", "getenv"})
KEY, DEFAULT, MOST = "key", "default", "most_globs"
CONTAINERS = frozenset({"list", "dict", "set", "tuple", "frozenset", "str", "bytes"})


@dataclass(frozen=True)
class Scope:
    """
    Args:
        paths: Files whose empty defaults count too.
        names: Names of the variables it holds, None for every one.
    """

    paths: GlobSpec
    names: GlobSpec | None

    def holds(self, name: str) -> bool:
        return self.names is None or self.names.match_file(name)


def globs(entry: dict, key: str) -> GlobSpec:
    """
    Args:
        entry: One entry of `strict`.
        key: `paths` or `names`.

    Returns:
        The spec of its patterns.

    Raises:
        QualityError: The key holds no non-empty list of non-empty strings.
    """
    patterns = entry.get(key)
    if not isinstance(patterns, list) or not patterns or not all(isinstance(item, str) and item for item in patterns):
        raise QualityError(f"{PATH}: {key} of an entry of {STRICT} must list at least one glob, such as {EXAMPLES[key]}")
    return glob_spec(patterns)


def strict_entries(snapshot) -> list:
    """
    Args:
        snapshot: Snapshot of one side.

    Returns:
        The entries `strict` of .quality/defaults.yml lists; empty without
        the file.

    Raises:
        QualityError: The file or an entry holds another key, or `strict` is
            no non-empty list of mappings.
    """
    declared = document(snapshot, PATH)
    if declared is None:
        return []
    known_keys(declared, (STRICT,), PATH)
    listed = declared.get(STRICT)
    if not isinstance(listed, list) or not listed or not all(isinstance(entry, dict) for entry in listed):
        raise QualityError(f"{PATH}: {STRICT} must list at least one entry with {PATHS} and, if only some names count, {NAMES}")
    for entry in listed:
        known_keys(entry, (PATHS, NAMES), f"{PATH} {STRICT}")
    return listed


def scopes(listed: list, most: int) -> list:
    """
    Args:
        listed: The strict_entries().
        most: The most globs they may hold together, since each file is
            matched against every one.

    Returns:
        The Scope of each entry.

    Raises:
        QualityError: `paths` or `names` is malformed, or there are more
            globs than `most`.
    """
    held = sum(len(value) for entry in listed for value in entry.values() if isinstance(value, list))
    if held > most:
        raise QualityError(f"{PATH}: {STRICT} lists {held} globs, more than the {most} allowed; name a folder instead of its files")
    return [Scope(globs(entry, PATHS), globs(entry, NAMES) if NAMES in entry else None) for entry in listed]


def empty_value(node: ast.expr) -> bool:
    """
    Args:
        node: The default of a read.

    Returns:
        Whether it is a value clean.default-value lets pass: None, False, an
        empty text or an empty container.
    """
    if isinstance(node, ast.Constant):
        return node.value is None or node.value is False or node.value in ("", b"")
    if isinstance(node, (ast.List, ast.Tuple)):
        return not node.elts
    if isinstance(node, ast.Dict):
        return not node.keys
    return isinstance(node, ast.Call) and not node.args and not node.keywords and last_name(node.func) in CONTAINERS


def defaulted(call: ast.Call) -> str | None:
    """
    Args:
        call: A call of `get` or `getenv`.

    Returns:
        The name it reads where it gives an empty default, both by position
        or as the keywords `key` and `default`; None for any other call.
    """
    words = {word.arg: word.value for word in call.keywords}
    named = (DEFAULT,) if call.args else (KEY, DEFAULT)
    values = call.args + [words[arg] for arg in named if arg in words]
    if len(values) != 2 or not empty_value(values[1]):
        return None
    name = values[0]
    return name.value if isinstance(name, ast.Constant) and isinstance(name.value, str) else None


def python_reads(data: bytes) -> list:
    """
    Args:
        data: Python source.

    Returns:
        (line, name) per read that is defaulted().
    """
    tree = parsed(data)
    nodes = () if tree is None else ast.walk(tree)
    reads = [(node.lineno, defaulted(node)) for node in nodes if isinstance(node, ast.Call) and last_name(node.func) in READERS]
    return [(row, name) for row, name in reads if name is not None]


def code_lines(data: bytes, comments: dict) -> list:
    """
    Args:
        data: Content of a file in UTF-8.
        comments: Line number to the comment it ends with.

    Returns:
        Its lines without their comments; one that starts with # is empty in
        a file of any kind.
    """
    lines = [line.removesuffix("\r") for line in data.decode("utf-8-sig", "replace").split("\n")]
    code = [line.removesuffix(comments[row]) if row in comments else line for row, line in enumerate(lines, 1)]
    return ["" if line.lstrip().startswith("#") else line for line in code]


def text_reads(data: bytes, comments: dict, kinds: frozenset) -> list:
    """
    Args:
        data: Content of a file in UTF-8.
        comments: Line number to the comment it ends with.
        kinds: The kinds of the file.

    Returns:
        (line, name) per empty default of an expansion such as `${NAME:-}`
        and of an ARG in a Dockerfile, outside comments. A shell script reads
        an unset name under `set -u` by `${NAME:-}`, which sets no default.
    """
    found = []
    for row, code in enumerate(code_lines(data, comments), 1):
        matches = [match for match in EXPANSION.finditer(code) if SHELL_KIND not in kinds or match["sets"] == "=" or match["value"]]
        if DOCKERFILE_KIND in kinds and ARGUMENTS.match(code):
            matches += ARGUMENT.finditer(code)
        found += [(row, match["name"]) for match in matches]
    return found


def strict_defaults(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its files.
        snapshot: Snapshot of one side, whose .quality/defaults.yml says
            where an empty default counts as a default.

    Returns:
        One finding per line that names one there; the other enforcers of
        the rule report every other default.
    """
    rule = item.binding
    declared = scopes(strict_entries(snapshot), require(rule.settings, MOST, f"enforcer of {rule.rule.id}"))

    def rows(path: str) -> list:
        held = [scope for scope in declared if scope.paths.match_file(path)]
        data = snapshot.text(path) if held else None
        if data is None:
            return []
        kinds = snapshot.kinds_of(path)
        reads = python_reads(data) if PYTHON_KIND in kinds else text_reads(data, snapshot.comments(path), kinds)
        return sorted({row for row, name in reads if any(scope.holds(name) for scope in held)})

    return row_hits(item, snapshot, rows)


BUILTINS = {"strict-default": strict_defaults}
