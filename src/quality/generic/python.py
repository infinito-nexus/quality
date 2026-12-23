import ast


def parsed(text: str | bytes) -> ast.Module | None:
    """
    Args:
        text: Python source.

    Returns:
        Its tree, or None where it does not parse or nests deeper than the
        parser reads; coding.syntax-error owns that finding.
    """
    try:
        return ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def last_name(node: ast.expr) -> str | None:
    """
    Args:
        node: An expression.

    Returns:
        `c` for `c` and for `a.b.c`, None for any other expression.
    """
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else None


def from_module(node: ast.ImportFrom, path: str) -> str:
    """
    Args:
        node: A `from m import x` statement.
        path: Path of the importing file relative to the repository root.

    Returns:
        The absolute dotted name of the module it reads.
    """
    if not node.level:
        return node.module or ""
    package = path.removesuffix(".py").split("/")[:-1]
    base = package[: len(package) - node.level + 1]
    return ".".join([*base, *([node.module] if node.module else [])])


def import_both_forms(text: str, path: str) -> list:
    """
    Args:
        text: Python source.
        path: Path of the file relative to the repository root.

    Returns:
        The line of each `import m` whose module m the same file also reads
        with `from m import x`.
    """
    tree = parsed(text)
    if tree is None:
        return []
    read_from = {from_module(node, path) for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    return sorted(
        {
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
            if alias.name in read_from
        }
    )


def statements(body: list) -> list:
    """
    Args:
        body: The statements of a module.

    Returns:
        Them and those of every block below, such as an `if`, a `try` or a
        `with`, which bind module-level names too; those of a function or
        class are none. No recursion, so a long `elif` chain is read.
    """
    found, pending = [], list(body)
    while pending:
        node = pending.pop()
        if isinstance(node, ast.stmt):
            found.append(node)
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            pending += [child for child in ast.iter_child_nodes(node) if isinstance(child, (ast.stmt, ast.excepthandler, ast.match_case))]
    return found


def all_names(nodes: list) -> list:
    names = []
    for node in nodes:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets):
            if isinstance(node.value, (ast.List, ast.Tuple)):
                names += [(item.value, item.lineno) for item in node.value.elts if isinstance(item, ast.Constant) and isinstance(item.value, str)]
    return names


def imported_names(nodes: list) -> set:
    """
    Args:
        nodes: The name-binding statements of a module, see statements().

    Returns:
        The names an import binds.
    """
    found = set()
    for node in nodes:
        if isinstance(node, ast.Import):
            found.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.update(alias.asname or alias.name for alias in node.names)
    return found


def defined_names(nodes: list) -> set:
    """
    Args:
        nodes: The name-binding statements of a module, see statements().

    Returns:
        The names a definition or an assignment binds.
    """
    found = set()
    for node in nodes:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.add(node.name)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            found.add(node.target.id)
        elif isinstance(node, ast.Assign):
            found.update(target.id for target in node.targets if isinstance(target, ast.Name))
    return found


def type_like(name: str) -> bool:
    return name[:1].isupper() and not name.isupper()


def all_imported_name(text: str) -> list:
    """
    Args:
        text: Python source.

    Returns:
        The line of each CapWords name `__all__` lists that the module only
        imports and never defines; a function or CONSTANT re-export is none.
    """
    tree = parsed(text)
    if tree is None:
        return []
    nodes = statements(tree.body)
    imported, defined = imported_names(nodes), defined_names(nodes)
    return sorted(row for name, row in all_names(nodes) if name in imported and name not in defined and type_like(name))


def tuple_sizes(value) -> set:
    """
    Args:
        value: A returned expression, or None.

    Returns:
        The lengths of the tuple literals it can evaluate to, both sides of a
        conditional expression read.
    """
    if isinstance(value, ast.Tuple):
        return {len(value.elts)}
    if isinstance(value, ast.IfExp):
        return tuple_sizes(value.body) | tuple_sizes(value.orelse)
    return set()


def returned_sizes(function) -> set:
    """
    Args:
        function: A function definition.

    Returns:
        The tuple lengths of its return statements, those of nested
        functions, classes and lambdas left out.
    """
    sizes = set()
    pending = list(function.body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Return):
            sizes |= tuple_sizes(node.value)
        pending.extend(ast.iter_child_nodes(node))
    return sizes


def mixed_tuple_return(text: str) -> list:
    """
    Args:
        text: Python source.

    Returns:
        The line of each function without a return annotation whose return
        statements give tuple literals of several lengths.
    """
    tree = parsed(text)
    if tree is None:
        return []
    return sorted(
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns is None and len(returned_sizes(node)) > 1
    )
