import ast
import bisect
import re

from quality.embedded.shell import argv_findings, embedded_bodies
from quality.pysource import tree_of

ARGV_CALLS = frozenset(("subprocess", name) for name in ("run", "call", "check_call", "check_output", "Popen"))
SPREAD_CALLS = frozenset({("asyncio", "create_subprocess_exec")})
SHELL_CALLS = frozenset(
    {
        ("os", "system"),
        ("os", "popen"),
        ("subprocess", "getoutput"),
        ("subprocess", "getstatusoutput"),
        ("asyncio", "create_subprocess_shell"),
    }
)
JS_ARGV_CALL = re.compile(r"(?<![\w$])(?:[\w$]+\.)?(?:execaSync|execaNode|execa|spawnSync|spawn|execFileSync|execFile)\s*\(\s*")
NEWLINE = re.compile(r"\n")
JS_SHELL_CALL = re.compile(r"(?<![\w$.])(?:child_process\.)?(?:execSync|exec)\s*\(\s*")
JS_STRING = re.compile(r"""'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*"|`(?:[^`\\]|\\.)*`""", re.S)
JS_ESCAPE = re.compile(r"\\(?:u\{([0-9A-Fa-f]+)\}|u([0-9A-Fa-f]{4})|x([0-9A-Fa-f]{2})|(.))", re.S)
JS_SIMPLE = {"n": "\n", "t": "\t", "r": "\r", "\n": ""}
JS_SEPARATOR = re.compile(r"\s*,\s*")
JS_LIST_START = re.compile(r"\s*,\s*\[\s*")


def literal(node) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def dotted(func) -> tuple | None:
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return (func.value.id, func.attr)
    return None


def stride_of(raw_lines: int, value: str) -> int:
    """
    Args:
        raw_lines: Line breaks the literal spans in the source.
        value: The text it holds.

    Returns:
        1 where each line of the text stands on its own source line, else 0.
    """
    return 1 if raw_lines and raw_lines == value.count("\n") else 0


def shell_text(node) -> list:
    text = literal(node)
    if text is None:
        return []
    return embedded_bodies(text, node.lineno, stride_of(node.end_lineno - node.lineno, text))


def shell_flag(call) -> bool:
    return any(
        keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True
        for keyword in call.keywords
    )


def argv_call(call) -> list:
    command = call.args[0]
    if isinstance(command, (ast.List, ast.Tuple)):
        return argv_findings([literal(item) for item in command.elts], call.lineno)
    return shell_text(command) if shell_flag(call) else []


def call_bodies(call) -> list:
    """
    Args:
        call: One call of a Python module.

    Returns:
        (line, interpreter, lines) per body it hands to an interpreter:
        through an argument list of subprocess or asyncio, or nested in a
        command string run by a shell.
    """
    name = dotted(call.func)
    if name in ARGV_CALLS and call.args:
        return argv_call(call)
    if name in SPREAD_CALLS:
        return argv_findings([literal(item) for item in call.args], call.lineno)
    if name in SHELL_CALLS and call.args:
        return shell_text(call.args[0])
    return []


def python_bodies(data: bytes) -> list:
    """
    Args:
        data: Content of a Python file.

    Returns:
        (line, interpreter, lines) per body its subprocess, os and asyncio
        calls hand to an interpreter; none when it does not parse.
    """
    try:
        tree = tree_of(data)
    except (SyntaxError, ValueError, RecursionError):
        return []
    return [found for node in ast.walk(tree) if isinstance(node, ast.Call) for found in call_bodies(node)]


def js_value(raw: str) -> str:
    return JS_ESCAPE.sub(js_escape, raw[1:-1])


def js_escape(found) -> str:
    code = found.group(1) or found.group(2) or found.group(3)
    if code is not None:
        return chr(min(int(code, 16), 0x10FFFF))
    char = found.group(4)
    return JS_SIMPLE[char] if char in JS_SIMPLE else char


def js_list(text: str, pos: int) -> list:
    """
    Args:
        text: JavaScript source.
        pos: Start of the first item of an array literal.

    Returns:
        The values of the string literals the array starts with.
    """
    items = []
    found = JS_STRING.match(text, pos)
    while found is not None:
        items.append(js_value(found.group()))
        separator = JS_SEPARATOR.match(text, found.end())
        found = None if separator is None else JS_STRING.match(text, separator.end())
    return items


def line_starts(text: str) -> list:
    return [0, *(found.end() for found in NEWLINE.finditer(text))]


def line_at(starts: list, pos: int) -> int:
    """
    Args:
        starts: Offset of every line's first character, see line_starts().
        pos: Offset in the text.

    Returns:
        The 1-based line holding pos.
    """
    return bisect.bisect_right(starts, pos)


def js_argv(text: str, call, starts: list) -> list:
    command = JS_STRING.match(text, call.end())
    if command is None:
        return []
    start = JS_LIST_START.match(text, command.end())
    rest = [] if start is None else js_list(text, start.end())
    return argv_findings([js_value(command.group()), *rest], line_at(starts, call.start()))


def js_shell(text: str, call, starts: list) -> list:
    command = JS_STRING.match(text, call.end())
    if command is None:
        return []
    value = js_value(command.group())
    raw_lines = command.group().count("\n")
    return embedded_bodies(value, line_at(starts, command.start()), stride_of(raw_lines, value))


def javascript_bodies(text: str) -> list:
    """
    Args:
        text: JavaScript or TypeScript source.

    Returns:
        (line, interpreter, lines) per body an execa or child_process call
        hands to an interpreter through string literals: an interpreter and
        its argument array, or a command string run by a shell.
    """
    found = []
    starts = line_starts(text)
    for call in JS_ARGV_CALL.finditer(text):
        found += js_argv(text, call, starts)
    for call in JS_SHELL_CALL.finditer(text):
        found += js_shell(text, call, starts)
    return found
