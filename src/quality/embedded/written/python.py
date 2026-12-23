import ast
import itertools
from collections import ChainMap

from quality.embedded.program import literal
from quality.embedded.written.facts import (
    EXEC_BITS,
    PATH_LIMIT,
    Scope,
    Text,
    Write,
    hits,
    read_text,
    resolved,
    script_named,
    variable,
)

WITHS = (ast.With, ast.AsyncWith)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
PATHLESS_OPENS = frozenset(("NamedTemporaryFile", "SpooledTemporaryFile", "TemporaryFile", "fdopen"))
PATH_CALLS = frozenset(
    "Path PosixPath PurePath PurePosixPath abspath absolute as_posix basename expanduser expandvars"
    " format fspath join joinpath normpath realpath relpath resolve str with_name with_suffix".split()
)
NAME_FIELDS = {
    ast.FunctionDef: "name",
    ast.AsyncFunctionDef: "name",
    ast.ClassDef: "name",
    ast.ExceptHandler: "name",
    ast.MatchAs: "name",
    ast.MatchStar: "name",
    ast.MatchMapping: "rest",
}


class Handle:
    def __init__(self, path, name: ast.Name, scope: Scope):
        """
        Args:
            path: Expression of the file it writes to, None when it is no
                opened file.
            name: What the `with` block binds it to.
            scope: The scope of its `with` block.
        """
        self.path = path
        self.name = name
        self.scope = scope
        self.target = None


def collected(tree) -> Scope:
    """
    Args:
        tree: A parsed module.

    Returns:
        Its scope, holding the scopes of its functions, classes and
        comprehensions.
    """
    root = Scope(None, True)
    stack = [(tree, root, ChainMap())]
    while stack:
        node, scope, handles = stack.pop()
        if isinstance(node, WITHS):
            handles = handles.new_child(opened_handles(node, scope))
        note(node, scope, handles)
        stack += [(child, place, handles) for child, place in reversed(placed(node, scope)) if child._fields]
    return root


def placed(node, scope: Scope) -> list:
    """
    Args:
        node: A node of the scope.
        scope: The scope that evaluates it.

    Returns:
        (child, scope) per child node: what a function, class or
        comprehension encloses goes to a scope of its own. The name of an
        annotation without a value is left out, since nothing is stored.
    """
    if isinstance(node, ast.NamedExpr):
        return [(node.target, scope.home), (node.value, scope)]
    if isinstance(node, ast.AnnAssign) and node.value is None:
        return [(node.annotation, scope)]
    if isinstance(node, (*FUNCTIONS, ast.ClassDef)):
        return headed(node, scope)
    if isinstance(node, COMPREHENSIONS):
        return looped(node, scope)
    return [(child, scope) for child in ast.iter_child_nodes(node)]


def looped(node, scope: Scope) -> list:
    """
    Args:
        node: A comprehension.
        scope: The scope around it, which evaluates its first iterable.

    Returns:
        See placed().
    """
    inner = scope.opened(function=False, inherited=True)
    first = node.generators[0]
    children = [*ast.iter_child_nodes(first), *(child for child in ast.iter_child_nodes(node) if child is not first)]
    return [(child, scope if child is first.iter else inner) for child in children]


def headed(node, scope: Scope) -> list:
    """
    Args:
        node: A function, lambda or class.
        scope: The scope that defines it and evaluates its header.

    Returns:
        See placed(); a function's own scope starts with its parameters.
    """
    function = isinstance(node, FUNCTIONS)
    inner = scope.opened(function=function, inherited=function)
    if function:
        inner.stores.update(each.arg for each in ast.iter_child_nodes(node.args) if isinstance(each, ast.arg))
    body = {id(child) for child in (node.body if isinstance(node.body, list) else [node.body])}
    return [(child, inner if id(child) in body else scope) for child in ast.iter_child_nodes(node)]


def note(node, scope: Scope, handles) -> None:
    """
    Args:
        node: A node of the scope; they come in source order.
        scope: Gets the calls, `with` blocks, assigned values and stored names.
        handles: The Handle of each name the `with` blocks around it bind.
    """
    if isinstance(node, (ast.Call, *WITHS)):
        scope.calls.append((node, handles))
    elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        scope.values.append((scope, [target.id for target in targets if isinstance(target, ast.Name)], node.value))
    elif isinstance(node, ast.Global):
        scope.globals.update(node.names)
    elif isinstance(node, ast.Nonlocal):
        scope.nonlocals.update(node.names)
    elif (name := bound_name(node)) is not None:
        store(node, name, scope, handles)


def store(node, name: str, scope: Scope, handles) -> None:
    """
    Args:
        node: The node that binds a name.
        name: The name.
        scope: Gets the store: one of its own, or a change of a scope around
            it that a `global` or `nonlocal` names.
        handles: See note(); a handle whose name is bound anew has no path.
    """
    held = scope.changes if name in scope.globals or name in scope.nonlocals else scope.stores
    held[name] += not (is_submodule(node) and name in held)
    handle = handles.get(name)
    if handle is not None and handle.scope is scope and handle.name is not node:
        handle.path = None


def is_submodule(node) -> bool:
    """
    Args:
        node: A node that binds a name.

    Returns:
        Whether it is the `os.path` of `import os.path`, which binds the same
        `os` as `import os`.
    """
    return isinstance(node, ast.alias) and node.asname is None and "." in node.name


def bound_name(node) -> str | None:
    if isinstance(node, ast.Name):
        return node.id if isinstance(node.ctx, ast.Store) else None
    if isinstance(node, ast.alias):
        return (node.asname or node.name).partition(".")[0]
    field = NAME_FIELDS.get(type(node))
    return None if field is None else getattr(node, field)


def opened_handles(block, scope: Scope) -> dict:
    return {
        item.optional_vars.id: Handle(open_path(item.context_expr), item.optional_vars, scope)
        for item in block.items
        if isinstance(item.optional_vars, ast.Name)
    }


def argument(call, position: int, keyword: str):
    """
    Args:
        call: A call.
        position: Index of the argument among the positional ones.
        keyword: Its name.

    Returns:
        The argument, None when the call lacks it.
    """
    if len(call.args) > position:
        return call.args[position]
    return next((each.value for each in call.keywords if each.arg == keyword), None)


def called_name(func) -> str | None:
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else None


def is_module(node, *modules: str) -> bool:
    return isinstance(node, ast.Name) and node.id in modules


def open_path(call):
    """
    Args:
        call: The expression a `with` block enters or a `write` belongs to.

    Returns:
        The expression of the path it opens; the suffix of a temporary file,
        or the call itself when it names neither; None when it opens no file.
    """
    if not isinstance(call, ast.Call):
        return None
    name = called_name(call.func)
    if name in PATHLESS_OPENS:
        suffix = argument(call, len(call.args), "suffix")
        return call if suffix is None else suffix
    if name != "open":
        return None
    if isinstance(call.func, ast.Name) or is_module(call.func.value, "aiofiles", "codecs", "io"):
        return argument(call, 0, "file")
    return call.func.value


def text_of(node, names: dict) -> Text | None:
    if isinstance(node, ast.Call) and called_name(node.func) == "dedent" and node.args:
        node = node.args[0]
    if isinstance(node, ast.Name):
        return names[node.id][-1].text
    if isinstance(node, ast.JoinedStr):
        return read_text("".join(part.value for part in node.values if isinstance(part, ast.Constant)))
    text = literal(node)
    return None if text is None else read_text(text)


def ends_in_script(path, names: dict) -> bool:
    """
    Args:
        path: Expression of a target path.
        names: See resolved().

    Returns:
        Whether the part it ends in is a string with a shell or PHP suffix,
        or a name bound to such a path; False after PATH_LIMIT steps.
    """
    end = path
    for _ in range(PATH_LIMIT):
        part = last_part(end)
        if part is None:
            break
        end = part
    if isinstance(end, ast.Name):
        return names[end.id][-1].script_path
    text = literal(end)
    return text is not None and script_named(text)


def last_part(node):
    if isinstance(node, ast.BinOp):
        return node.left if isinstance(node.op, ast.Mod) else node.right
    if isinstance(node, ast.JoinedStr):
        return node.values[-1] if node.values else None
    if isinstance(node, ast.FormattedValue):
        return node.value
    return called_part(node) if isinstance(node, ast.Call) else None


def called_part(call):
    name = called_name(call.func)
    if name not in PATH_CALLS:
        return None
    if call.args and name != "format":
        return call.args[-1]
    return call.func.value if isinstance(call.func, ast.Attribute) else None


def value_of(node, names: dict) -> tuple:
    return text_of(node, names), ends_in_script(node, names)


def path_key(path, names: dict) -> tuple | None:
    """
    Args:
        path: Expression of a target path.
        names: See resolved().

    Returns:
        Its nodes in walk order, equal for two expressions that spell the same
        path; None when it has more than PATH_LIMIT nodes or reads a name
        without a variable().
    """
    nodes = list(itertools.islice(ast.walk(path), PATH_LIMIT + 1))
    key = tuple(node_key(node, names) for node in nodes)
    return None if len(nodes) > PATH_LIMIT or None in key else key


def node_key(node, names: dict) -> tuple | None:
    if isinstance(node, ast.Name):
        return variable(node.id, names)
    return (type(node), *(field_key(value) for _, value in ast.iter_fields(node)))


def field_key(value):
    """
    Args:
        value: A field of a node.

    Returns:
        What it adds to a path_key(): a number by its digits, since numbers
        that differ can share one hash.
    """
    if isinstance(value, ast.AST):
        return type(value)
    if isinstance(value, int):
        return (int, hex(value))
    return len(value) if isinstance(value, list) else value


def target_of(path, names: dict) -> tuple | None:
    """
    Args:
        path: Expression of the file a call writes to, or None.
        names: See resolved().

    Returns:
        (script_path, path) of its Write.
    """
    return None if path is None else (ends_in_script(path, names), path_key(path, names))


def written_target(func, handles, names: dict) -> tuple | None:
    if func.attr == "write_text":
        return target_of(func.value, names)
    if not isinstance(func.value, ast.Name):
        return target_of(open_path(func.value), names)
    handle = handles.get(func.value.id)
    return handle.target if handle is not None and names[func.value.id][-1].scope is handle.scope else None


def write_of(call, handles, names: dict) -> Write | None:
    func = call.func
    if not isinstance(func, ast.Attribute) or func.attr not in ("write", "write_text"):
        return None
    content = argument(call, 0, "data")
    text = None if content is None else text_of(content, names)
    target = None if text is None else written_target(func, handles, names)
    return None if target is None else Write(call.lineno, text, *target, executable=False)


def chmod_key(call, names: dict) -> tuple | None:
    """
    Args:
        call: A call.
        names: See resolved().

    Returns:
        The path_key() of the file it makes executable, None when it makes
        none so.
    """
    func = call.func
    if called_name(func) != "chmod":
        return None
    function = isinstance(func, ast.Name) or is_module(func.value, "os")
    path = argument(call, 0, "path") if function else func.value
    mode = argument(call, int(function), "mode")
    return path_key(path, names) if path is not None and mode is not None and mode_executable(mode) else None


def mode_executable(node) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return bool(node.value & EXEC_BITS)
    return True


def python_written(tree) -> list:
    """
    Args:
        tree: A parsed module.

    Returns:
        (line, name, lines) per `write_text`, `write` to a `with` handle or
        `open().write` whose text, a literal or a name bound to one, is a
        program: see is_program().
    """
    writes = []
    executables = set()
    for scope, names in resolved(collected(tree), value_of):
        for node, handles in scope.calls:
            if isinstance(node, ast.Call):
                writes.append(write_of(node, handles, names))
                executables.add(chmod_key(node, names))
                continue
            for handle in handles.maps[0].values():
                handle.target = target_of(handle.path, names)
    return hits(writes, executables)
