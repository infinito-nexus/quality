import ast
import re

from quality.embedded.program import JS_STRING, js_value, line_at, line_starts, literal

WRITTEN = "written program"
MIN_LINES = 2
EXEC_BITS = 0o111
SCRIPT_START = re.compile(r"\s*(?:#!|<\?php)")
SCRIPT_SUFFIXES = (".sh", ".bash", ".zsh", ".fish", ".php", ".py", ".pl", ".rb", ".ps1", ".js", ".mjs", ".cjs", ".ts")
JS_WRITE = re.compile(r"(?<![\w$])(?:[\w$]+\.)*(?:writeFileSync|writeFile|appendFileSync|appendFile)\s*\(")
JS_CHMOD = re.compile(r"(?<![\w$])(?:[\w$]+\.)*(?:chmodSync|chmod)\s*\(")
JS_CONST = re.compile(r"(?:const|let|var)\s+([\w$]+)\s*(?::[^=;]+)?=\s*(" + JS_STRING.pattern + ")", re.S)
JS_MODE = re.compile(r"""['"]?(?:0o)?([0-7]{3,4})['"]?""")
JS_OPTION_MODE = re.compile(r"\bmode\s*:\s*([^,}\s]+)")
JS_TEMPLATE_PART = re.compile(r"\$\{[^}]*\}")
JS_NAME = re.compile(r"[\w$]+")
OPENERS = "([{"
CLOSERS = ")]}"


def is_program(text: str, paths: list, executable: bool) -> bool:
    """
    Args:
        text: What a call writes to a file.
        paths: Strings the target path is built from.
        executable: Whether the file is made executable.

    Returns:
        True when the text is not blank and starts with a shebang or `<?php`,
        or the file is executable, or a path ends in a script suffix and the
        text has two or more non-blank lines.
    """
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return False
    suffixed = len(lines) >= MIN_LINES and any(path.lower().endswith(SCRIPT_SUFFIXES) for path in paths)
    return bool(SCRIPT_START.match(text)) or executable or suffixed


def written_hit(line: int, text: str) -> tuple:
    return (line, WRITTEN, max(MIN_LINES, text.count("\n") + 1))


def bindings(tree) -> dict:
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found.setdefault(target.id, node.value)
    return found


def text_of(node, names: dict) -> str | None:
    if isinstance(node, ast.JoinedStr):
        return "".join(part.value for part in node.values if isinstance(part, ast.Constant))
    if isinstance(node, ast.Name):
        return literal(names.get(node.id))
    return literal(node)


def path_strings(expr, names: dict, seen: frozenset) -> list:
    found = []
    for node in ast.walk(expr):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.append(node.value)
        elif isinstance(node, ast.Name) and node.id in names and node.id not in seen:
            found += path_strings(names[node.id], names, seen | {node.id})
    return found


def mode_executable(node) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return bool(node.value & EXEC_BITS)
    return True


def chmod_target(call) -> tuple | None:
    func = call.func
    if not isinstance(func, ast.Attribute) or func.attr != "chmod":
        return None
    if isinstance(func.value, ast.Name) and func.value.id == "os":
        return (call.args[0], call.args[1]) if len(call.args) > 1 else None
    return (func.value, call.args[0]) if call.args else None


def chmod_keys(calls: list) -> set:
    targets = [chmod_target(call) for call in calls]
    return {ast.unparse(path) for path, mode in filter(None, targets) if mode_executable(mode)}


def open_path(call):
    if not isinstance(call, ast.Call):
        return None
    func = call.func
    if isinstance(func, ast.Name) and func.id == "open" and call.args:
        return call.args[0]
    return func.value if isinstance(func, ast.Attribute) and func.attr == "open" else None


def open_targets(tree) -> dict:
    found = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.With):
            continue
        for item in node.items:
            path = open_path(item.context_expr)
            if path is not None and isinstance(item.optional_vars, ast.Name):
                found[item.optional_vars.id] = path
    return found


def write_sink(call, opened: dict) -> tuple | None:
    func = call.func
    if not isinstance(func, ast.Attribute) or not call.args:
        return None
    if func.attr == "write_text":
        return func.value, call.args[0]
    if func.attr != "write":
        return None
    if isinstance(func.value, ast.Name) and func.value.id in opened:
        return opened[func.value.id], call.args[0]
    path = open_path(func.value)
    return None if path is None else (path, call.args[0])


def python_written(data: bytes) -> list:
    """
    Args:
        data: Content of a Python file.

    Returns:
        (line, name, lines) per `write_text`, `write` or `open().write` whose
        text, resolved from a literal or a string name of the module, is a
        program: see is_program(). Empty when it does not parse.
    """
    try:
        tree = ast.parse(data)
    except (SyntaxError, ValueError, RecursionError):
        return []
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    names = bindings(tree)
    keys = chmod_keys(calls)
    opened = open_targets(tree)
    found = []
    for call in calls:
        sink = write_sink(call, opened)
        text = None if sink is None else text_of(sink[1], names)
        if text is not None and is_program(text, path_strings(sink[0], names, frozenset()), ast.unparse(sink[0]) in keys):
            found.append(written_hit(call.lineno, text))
    return found


def js_args(text: str, pos: int) -> list:
    """
    Args:
        text: JavaScript source.
        pos: Offset just after the opening parenthesis of a call.

    Returns:
        The top-level arguments of the call as stripped source text.
    """
    args = []
    depth = 0
    start = pos
    index = pos
    while index < len(text):
        string = JS_STRING.match(text, index)
        char = text[index]
        if string is not None:
            index = string.end()
            continue
        if char in OPENERS:
            depth += 1
        elif char in CLOSERS and depth:
            depth -= 1
        elif char in CLOSERS or (char == "," and depth == 0):
            args.append(text[start:index].strip())
            start = index + 1
            if char in CLOSERS:
                return args
        index += 1
    return args


def js_constants(text: str) -> dict:
    return {found.group(1): js_value(found.group(2)) for found in JS_CONST.finditer(text)}


def js_text(arg: str, names: dict) -> str | None:
    if JS_STRING.fullmatch(arg):
        return JS_TEMPLATE_PART.sub("", js_value(arg)) if arg.startswith("`") else js_value(arg)
    return names.get(arg)


def js_path_strings(arg: str, names: dict) -> list:
    quoted = [js_value(found.group()) for found in JS_STRING.finditer(arg)]
    return quoted + [names[word] for word in JS_NAME.findall(arg) if word in names]


def js_mode_executable(arg: str) -> bool:
    found = JS_MODE.fullmatch(arg)
    return True if found is None else bool(int(found.group(1), 8) & EXEC_BITS)


def js_chmod_keys(text: str) -> set:
    keys = set()
    for call in JS_CHMOD.finditer(text):
        args = js_args(text, call.end())
        if len(args) > 1 and js_mode_executable(args[1]):
            keys.add(args[0])
    return keys


def js_write_executable(args: list) -> bool:
    options = JS_OPTION_MODE.search(args[2]) if len(args) > 2 else None
    return options is not None and js_mode_executable(options.group(1))


def javascript_written(text: str) -> list:
    """
    Args:
        text: JavaScript or TypeScript source.

    Returns:
        (line, name, lines) per writeFile, writeFileSync, appendFile or
        appendFileSync call whose text, a literal or a string constant of
        the module, is a program: see is_program().
    """
    found = []
    starts = line_starts(text)
    names = js_constants(text)
    keys = js_chmod_keys(text)
    for call in JS_WRITE.finditer(text):
        args = js_args(text, call.end())
        content = js_text(args[1], names) if len(args) > 1 else None
        executable = args[0] in keys if args else False
        if content is not None and is_program(content, js_path_strings(args[0], names), executable or js_write_executable(args)):
            found.append(written_hit(line_at(starts, call.start()), content))
    return found
