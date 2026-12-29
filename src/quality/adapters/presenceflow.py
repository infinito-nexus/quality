import ast

from quality.adapters.pylabels import call_name, write_mode
from quality.adapters.textpresence import PATCHES

DEFERRED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
WRITERS = frozenset({"write_text", "write_bytes"})
READ_PATCHES = frozenset({"open", "read_text", "read_bytes", "read", "readlines"})


def executed(node) -> list:
    """
    Args:
        node: A syntax node.

    Returns:
        The node and every node below it that runs when it does: a function
        or lambda body is deferred, so nothing in one is listed.
    """
    if isinstance(node, DEFERRED):
        return []
    found = [node]
    for child in ast.iter_child_nodes(node):
        found += executed(child)
    return found


def reads_patched(function) -> bool:
    """
    Args:
        function: A test function definition.

    Returns:
        True where a patch decorator of it replaces a read, such as
        `builtins.open` or `Path.read_text`, so the asserted text is no
        repository file.
    """
    return any(patches_read(decorator) for decorator in function.decorator_list)


def patches_read(node) -> bool:
    """
    Args:
        node: An expression, a decorator or a `with` item.

    Returns:
        True where it is a patch call whose string target names a read.
    """
    if not (isinstance(node, ast.Call) and call_name(node.func) in PATCHES):
        return False
    targets = [arg.value for arg in node.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
    return any(target.rsplit(".", 1)[-1] in READ_PATCHES for target in targets)


def patched_lines(function) -> set:
    """
    Args:
        function: A test function definition.

    Returns:
        The line of each statement inside a `with` block that patches a
        read.
    """
    scoped = [node for node in ast.walk(function) if isinstance(node, (ast.With, ast.AsyncWith)) and any(patches_read(item.context_expr) for item in node.items)]
    return {inner.lineno for node in scoped for statement in node.body for inner in ast.walk(statement) if isinstance(inner, ast.stmt)}


def written(function) -> set:
    """
    Args:
        function: A test function definition.

    Returns:
        The source text of each path expression the test writes: the
        receiver of `write_text` or `write_bytes` and the first argument of
        an `open` in a writing mode.
    """
    return {ast.unparse(target) for target in write_targets(ast.walk(function), write_mode)}


def write_targets(nodes, writes) -> list:
    """
    Args:
        nodes: Syntax nodes.
        writes: The modes of an `open` that count, write_mode() or
            replace_mode().

    Returns:
        The write_target() of every call among them that writes a path.
    """
    return [target for node in nodes if isinstance(node, ast.Call) for target in [write_target(node, writes)] if target is not None]


def write_target(call, writes):
    """
    Args:
        call: A call node.
        writes: As for write_targets().

    Returns:
        The expression of the path it writes, or None for a call that writes
        no path.
    """
    func = call.func
    if isinstance(func, ast.Name):
        return call.args[0] if func.id == "open" and call.args and writes(call) else None
    if not isinstance(func, ast.Attribute):
        return None
    if func.attr in WRITERS:
        return func.value
    if func.attr == "open" and writes(ast.Call(func, [func.value, *call.args], call.keywords)):
        return func.value
    return None


def derived_names(function, origins: set) -> set:
    """
    Args:
        function: A test function definition.
        origins: The id() of the nodes a value starts from.

    Returns:
        The names assigned in it from an origin or from another such name.
    """
    if not origins:
        return set()
    assigns = [node for node in ast.walk(function) if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None]
    names = set()
    while fresh := {name for assign in assigns if uses(assign.value, origins, names) for name in assigned(assign)} - names:
        names |= fresh
    return names


def assigned(assign) -> set:
    """
    Args:
        assign: An assignment statement.

    Returns:
        Every name its targets bind.
    """
    targets = [assign.target] if isinstance(assign, ast.AnnAssign) else assign.targets
    return {node.id for target in targets for node in ast.walk(target) if isinstance(node, ast.Name)}


def aliases(function, paths: set) -> set:
    """
    Args:
        function: A test function definition.
        paths: Source text of the path expressions the test writes.

    Returns:
        The paths and every name bound to one by a plain `a = b` assignment,
        in either direction.
    """
    links = [
        (node.targets[0].id, node.value.id)
        for node in ast.walk(function)
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Name)
    ]
    known = set(paths)
    while fresh := {other for pair in links for one, other in (pair, pair[::-1]) if one in known} - known:
        known |= fresh
    return known


def uses(statement, origins: set, names: set) -> bool:
    """
    Args:
        statement: One statement.
        origins: The id() of the nodes a value starts from.
        names: Names derived from them by derived_names().

    Returns:
        True where it holds an origin node or one of the names.
    """
    return any(id(node) in origins or (isinstance(node, ast.Name) and node.id in names) for node in ast.walk(statement))


def generated_lines(function) -> set:
    """
    Args:
        function: A test function definition.

    Returns:
        The line of each assertion statement that reads a path the test
        writes, straight or through a name assigned from it.
    """
    paths = written(function)
    if not paths:
        return set()
    paths = aliases(function, paths)
    origins = {id(node) for node in ast.walk(function) if isinstance(node, ast.expr) and ast.unparse(node) in paths}
    names = derived_names(function, origins)
    return {node.lineno for node in ast.walk(function) if isinstance(node, (ast.Assert, ast.Expr)) and uses(node, origins, names)}
