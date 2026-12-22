import ast
import re

from quality.adapters.uxrules import ERROR_CALLS, line_of, to_stderr

PROMPT_CALLS = frozenset({"input", "getpass", "prompt", "confirm"})
HELP_KEYWORDS = frozenset({"help", "description", "epilog", "usage", "prompt"})
HOOK_KEYS = frozenset({"reason", "permissionDecisionReason", "stopReason", "systemMessage"})
CALL_LINES = 12
FRONT_MATTER = re.compile(r"\A---\n.*?\n---$", re.DOTALL | re.MULTILINE)
SHELL_SPEECH = re.compile(
    r"""
    \b(?:echo|printf)\b(?:"(?:[^"\\]|\\.)*+"|'[^']*+'|\\.|[^"'\\>|;&\n]|>(?!&2))*+>&2
    |>&2[ \t]*(?:echo|printf)\b[^\n]*
    |^[ \t]*cat\b[^\n>]*(?:>&2)?[^\n>]*<<-?[ \t]*["']?(?P<end>\w+)["']?[ \t]*(?:>&2)?[ \t]*\n(?:[^\n]*\n){0,200}?[ \t]*(?P=end)$
    |\bread[ \t]+(?:-\w+[ \t]+)*-\w*p\b[^\n]*
    |\$\{\w+:?\?[^\n]*
    |(?:^|[;&|{(])[ \t]*(?:die|fail|abort|warn|usage)[ \t]+["'][^\n]*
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
        to `sys.stderr` and a prompt, and every help keyword.
    """
    name = called(node)
    speaks = name in ERROR_CALLS | PROMPT_CALLS or (name == "print" and to_stderr(node))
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
        return node.exc.args
    if isinstance(node, ast.Dict):
        pairs = zip(node.keys, node.values, strict=True)
        return [value for key, value in pairs if isinstance(key, ast.Constant) and key.value in HOOK_KEYS]
    return []


def python_rows(text: str) -> set:
    """
    Args:
        text: Python source.

    Returns:
        The lines holding a string literal a person reads, see said_by();
        none for source that does not parse.
    """
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return set()
    literals = [
        part
        for node in ast.walk(tree)
        for said in said_by(node)
        for part in ast.walk(said)
        if isinstance(part, ast.JoinedStr) or (isinstance(part, ast.Constant) and isinstance(part.value, str))
    ]
    return {row for part in literals for row in range(part.lineno, part.end_lineno + 1)}


def span_rows(text: str, pattern) -> set:
    return {
        row
        for found in pattern.finditer(text)
        for row in range(line_of(text, found.start()), line_of(text, found.end()) + 1)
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
