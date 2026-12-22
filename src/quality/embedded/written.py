import ast
import re
from collections import Counter

from quality.embedded.program import literal

WRITTEN = "written program"
MIN_LINES = 2
EXEC_BITS = 0o111
SCRIPT_START = re.compile(r"\s*(?:#!|<\?php)")
SCRIPT_SUFFIXES = (".sh", ".bash", ".zsh", ".php")
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
WITHS = (ast.With, ast.AsyncWith)


def is_program(text: str, paths: list, executable: bool) -> bool:
    """
    Args:
        text: What a call writes to a file.
        paths: Strings the target path is built from.
        executable: Whether the file is made executable.

    Returns:
        True when the text is not blank and starts with a shebang or `<?php`,
        or the file is executable, or a path ends in a shell or PHP suffix
        and the text has two or more non-blank lines.
    """
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return False
    suffixed = len(lines) >= MIN_LINES and any(path.lower().endswith(SCRIPT_SUFFIXES) for path in paths)
    return bool(SCRIPT_START.match(text)) or executable or suffixed


def written_hit(line: int, text: str) -> tuple:
    return (line, WRITTEN, max(MIN_LINES, text.count("\n") + 1))


def scope_nodes(scope) -> list:
    """
    Args:
        scope: A module, function or lambda node.

    Returns:
        Its nodes in pre-order, an ancestor before its descendants, without
        the bodies of nested functions and lambdas.
    """
    found = []
    stack = list(reversed(list(ast.iter_child_nodes(scope))))
    while stack:
        node = stack.pop()
        found.append(node)
        if not isinstance(node, SCOPES):
            stack.extend(reversed(list(ast.iter_child_nodes(node))))
    return found


def scope_names(nodes: list, outer: dict) -> tuple:
    """
    Args:
        nodes: The nodes of one scope.
        outer: Resolvable names of the enclosing scope.

    Returns:
        (names, ambiguous): each name the scope or an enclosing one binds
        exactly once by a plain assignment, mapped to its value, and the
        names the scope binds more than once.
    """
    stores = binding_counts(nodes)
    names = {name: value for name, value in outer.items() if name not in stores}
    for target, value in plain_assignments(nodes):
        if stores[target] == 1:
            names[target] = value
    return names, {name for name, count in stores.items() if count > 1}


def binding_counts(nodes: list) -> Counter:
    stores = Counter(node.id for node in nodes if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store))
    stores.update(node.arg for node in nodes if isinstance(node, ast.arg))
    return stores


def plain_assignments(nodes: list) -> list:
    assigns = [node for node in nodes if isinstance(node, ast.Assign) and len(node.targets) == 1]
    return [(node.targets[0].id, node.value) for node in assigns if isinstance(node.targets[0], ast.Name)]


def scopes(scope, outer: dict):
    nodes = scope_nodes(scope)
    names, ambiguous = scope_names(nodes, outer)
    yield nodes, names, ambiguous
    for node in nodes:
        if isinstance(node, SCOPES):
            yield from scopes(node, names)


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


def known(expr, ambiguous: set) -> bool:
    return not any(isinstance(node, ast.Name) and node.id in ambiguous for node in ast.walk(expr))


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


def chmod_keys(calls: list, ambiguous: set) -> set:
    targets = filter(None, (chmod_target(call) for call in calls))
    return {ast.unparse(path) for path, mode in targets if mode_executable(mode) and known(path, ambiguous)}


def open_path(call):
    if not isinstance(call, ast.Call):
        return None
    func = call.func
    if isinstance(func, ast.Name) and func.id == "open" and call.args:
        return call.args[0]
    return func.value if isinstance(func, ast.Attribute) and func.attr == "open" else None


def handle_write(node, handle: str) -> bool:
    func = node.func if isinstance(node, ast.Call) else None
    return isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == handle


def handle_paths(nodes: list) -> dict:
    """
    Args:
        nodes: The nodes of one scope, an ancestor before its descendants.

    Returns:
        The id of each `handle.write` call inside a `with open(...) as
        handle` block, mapped to the path of the innermost such block.
    """
    found = {}
    for node in nodes:
        if not isinstance(node, WITHS):
            continue
        for item in node.items:
            path = open_path(item.context_expr)
            if path is None or not isinstance(item.optional_vars, ast.Name):
                continue
            for inner in (child for statement in node.body for child in ast.walk(statement)):
                if handle_write(inner, item.optional_vars.id):
                    found[id(inner)] = path
    return found


def write_sink(call, handles: dict) -> tuple | None:
    func = call.func
    if not isinstance(func, ast.Attribute) or not call.args:
        return None
    if func.attr == "write_text":
        return func.value, call.args[0]
    if func.attr != "write":
        return None
    path = handles[id(call)] if id(call) in handles else open_path(func.value)
    return None if path is None else (path, call.args[0])


def scope_written(nodes: list, names: dict, ambiguous: set) -> list:
    calls = [node for node in nodes if isinstance(node, ast.Call)]
    keys = chmod_keys(calls, ambiguous)
    handles = handle_paths(nodes)
    found = []
    for call in calls:
        sink = write_sink(call, handles)
        text = None if sink is None else text_of(sink[1], names)
        if text is None:
            continue
        executable = known(sink[0], ambiguous) and ast.unparse(sink[0]) in keys
        if is_program(text, path_strings(sink[0], names, frozenset()), executable):
            found.append(written_hit(call.lineno, text))
    return found


def python_written(data: bytes) -> list:
    """
    Args:
        data: Content of a Python file.

    Returns:
        (line, name, lines) per `write_text`, `write` or `open().write` whose
        text, resolved from a literal or a name its scope or an enclosing one
        binds once, is a program: see is_program(). A `chmod` counts only in
        the scope of the write, and a name bound twice there has no value.
        Empty when it does not parse.
    """
    try:
        tree = ast.parse(data)
    except (SyntaxError, ValueError, RecursionError):
        return []
    found = []
    for nodes, names, ambiguous in scopes(tree, {}):
        found += scope_written(nodes, names, ambiguous)
    return sorted(found)
