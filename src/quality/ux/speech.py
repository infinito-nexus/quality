import ast
import re
from bisect import bisect_right

from quality.adapters.uxrules import ERROR_CALLS, is_stderr, to_stderr

PROMPT_CALLS = frozenset({"input", "getpass", "prompt", "confirm"})
HELP_KEYWORDS = frozenset({"help", "description", "epilog", "usage", "prompt"})
HOOK_KEYS = frozenset({"reason", "permissionDecisionReason", "stopReason", "systemMessage"})
WRITES = frozenset({"write", "writelines"})
UNPARSED = (SyntaxError, ValueError, RecursionError, MemoryError)
CALL_LINES = 12
FRONT_MATTER = re.compile(r"\A---\n.*?\n---$", re.DOTALL | re.MULTILINE)
STDERR = r"(?:>&2|>[ \t]*+/dev/stderr\b)"
ARGUMENTS = rf"""(?:"(?:[^"\\]|\\.)*+"|'[^']*+'|\\.|[^"'\\>|;&\n]|(?!{STDERR})>)*+"""
SHELL_SPEECH = re.compile(
    rf"""
    \{{(?:\$\{{[^{{}}]*+\}}|[^{{}}])*+\}}[ \t]*+{STDERR}
    |(?:^|[;&|{{()!]|\b(?:then|do|else)\b)[ \t]*+[@-]*+(?:echo|printf)\b{ARGUMENTS}(?:{STDERR}{ARGUMENTS}|(?P<silent>))
    |{STDERR}[ \t]*+(?:echo|printf)\b{ARGUMENTS}
    |^[ \t]*+cat\b(?:[^\n<>]|{STDERR}|<(?!<))*+<<-?[ \t]*+["'\\]?(?P<end>\w++)(?:[^\n>]|{STDERR})*+$(?:\n(?![ \t]*+(?P=end)$)[^\n]*+)*+(?:\n[^\n]*+)?
    |\bread[ \t]++(?:-\w++[ \t]++){{0,8}}?-\w*p\b[^\n]*+
    |\$\{{\w++:?\?[^\n]*+
    |(?:^|[;&|{{(])[ \t]*+(?:die|fail|abort|warn|usage)[ \t]++["'][^\n]*+
    """,
    re.VERBOSE | re.MULTILINE | re.DOTALL,
)
CALL_SPEECH = re.compile(
    r"""
    \b(?:stderr|System\.err|Console\.Error|console\.(?:error|warn)|errors\.New|fmt\.Errorf|log\.Fatal\w*)\b
    |\b(?:eprintln|panic|bail|anyhow)!
    |\bthrow[ \t]+new\b
    |(?:^|[;&|{(])[ \t]*(?:die|fail|abort|warn|raise|prompt|confirm|alert)[ \t]*[("']
    """,
    re.VERBOSE | re.MULTILINE,
)


def called(node) -> str:
    return node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")


def said_by_call(node) -> list:
    """
    Args:
        node: A Python call.

    Returns:
        The arguments of it a person reads: those of an error call, a print
        or write to `sys.stderr` and a prompt, and every help keyword.
    """
    name = called(node)
    writes = name in WRITES and isinstance(node.func, ast.Attribute) and is_stderr(node.func.value)
    speaks = writes or name in ERROR_CALLS | PROMPT_CALLS or (name == "print" and to_stderr(node))
    return [*(node.args if speaks else []), *(item.value for item in node.keywords if item.arg in HELP_KEYWORDS)]


def said_by(node) -> list:
    """
    Args:
        node: Any Python syntax node.

    Returns:
        The expressions under it a person reads: a call's, see
        said_by_call(), the arguments of a raised exception and the reason
        a hook answers with.
    """
    if isinstance(node, ast.Call):
        return said_by_call(node)
    if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
        return [*node.exc.args, *(item.value for item in node.exc.keywords)]
    if isinstance(node, ast.Dict):
        pairs = zip(node.keys, node.values, strict=True)
        return [value for key, value in pairs if isinstance(key, ast.Constant) and key.value in HOOK_KEYS]
    return []


def root_name(node) -> str | None:
    """
    Args:
        node: An expression a person reads.

    Returns:
        The name it starts with, such as TEXT for `TEXT.format(x)` and
        `TEXT % x`, or None.
    """
    while isinstance(node, (ast.Call, ast.Attribute, ast.BinOp)):
        node = getattr(node, {ast.Call: "func", ast.Attribute: "value", ast.BinOp: "left"}[type(node)])
    return node.id if isinstance(node, ast.Name) else None


def values_of(tree: ast.Module, names: set) -> list:
    """
    Args:
        tree: A Python module.
        names: The names wanted.

    Returns:
        What the module assigns to them; `__doc__` is its docstring.
    """
    docstring = [tree.body[0].value] if "__doc__" in names and ast.get_docstring(tree, clean=False) is not None else []
    assigned = [node for node in ast.walk(tree) if isinstance(node, ast.Assign)]
    return docstring + [node.value for node in assigned if any(isinstance(at, ast.Name) and at.id in names for at in node.targets)]


def is_text(node) -> bool:
    return isinstance(node, ast.JoinedStr) or (isinstance(node, ast.Constant) and isinstance(node.value, str))


def python_rows(text: str) -> set:
    """
    Args:
        text: Python source.

    Returns:
        The lines holding a string literal a person reads, see said_by(),
        also one a name stands for; none for source that does not parse.
    """
    try:
        tree = ast.parse(text)
    except UNPARSED:
        return set()
    said = [item for node in ast.walk(tree) for item in said_by(node)]
    literals = [
        part
        for item in [*said, *values_of(tree, {root_name(item) for item in said})]
        for part in ast.walk(item)
        if is_text(part)
    ]
    return {row for part in literals for row in range(part.lineno, part.end_lineno + 1)}


def span_rows(text: str, pattern) -> set:
    """
    Args:
        text: Any source.
        pattern: Compiled pattern; a match with the group `silent` only
            skips text.

    Returns:
        The lines its matches lie on.
    """
    starts = [0, *(found.end() for found in re.finditer("\n", text))]
    return {
        row
        for found in pattern.finditer(text)
        if found.groupdict().get("silent") is None
        for row in range(bisect_right(starts, found.start()), bisect_right(starts, found.end()) + 1)
    }


def call_rows(text: str) -> set:
    """
    Args:
        text: Source of a language with calls in parentheses.

    Returns:
        The lines of every call that reports an error or asks, up to the
        line closing its parentheses and at most CALL_LINES of them.
    """
    lines = text.split("\n")
    found = set()
    for first in span_rows(text, CALL_SPEECH):
        depth = 0
        for row in range(first, min(first + CALL_LINES, len(lines) + 1)):
            found.add(row)
            depth += lines[row - 1].count("(") - lines[row - 1].count(")")
            if depth <= 0:
                break
    return found


def speaking_rows(kinds: frozenset, text: str) -> set:
    """
    Args:
        kinds: Every kind of the program.
        text: Its source.

    Returns:
        The lines that speak to a person: errors, help and prompts.
    """
    if "python" in kinds:
        return python_rows(text)
    if kinds & {"shell", "make"}:
        return span_rows(text, SHELL_SPEECH)
    return call_rows(text)


def skill_rows(text: str) -> set:
    return span_rows(text, FRONT_MATTER)
