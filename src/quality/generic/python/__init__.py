import ast
import itertools

BUILTINS, FOREIGN = "builtins", "()"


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


def imported_meaning(node: ast.Import | ast.ImportFrom, name: str) -> str:
    """
    Args:
        node: An import.
        name: One of the names it takes.

    Returns:
        The name where it stands in `builtins`, `builtins` for that module
        itself, FOREIGN for anything else.
    """
    if isinstance(node, ast.Import):
        return name if name == BUILTINS else FOREIGN
    return name if node.module == BUILTINS and not node.level else FOREIGN


def bound_meanings(tree: ast.Module) -> dict:
    """
    Args:
        tree: A parsed module.

    Returns:
        What each name bound at module level stands for: its
        imported_meaning(), FOREIGN for one the module defines. An
        `import m` is left out, its name stands for itself.
    """
    nodes = statements(tree.body)
    meanings = dict.fromkeys(defined_names(nodes), FOREIGN)
    imports = [node for node in nodes if isinstance(node, (ast.Import, ast.ImportFrom))]
    taken = [(node, alias) for node in imports for alias in node.names if alias.asname or isinstance(node, ast.ImportFrom)]
    meanings.update((alias.asname or alias.name, imported_meaning(node, alias.name)) for node, alias in taken)
    return meanings


def meant_name(node: ast.expr, meanings: dict) -> str:
    """
    Args:
        node: An expression that names a class or function.
        meanings: What the names of the module stand for, see bound_meanings().

    Returns:
        `KeyError` for Python's own, in whatever way it is written, and a
        name with a dot or FOREIGN for any other. No recursion, so a chain
        of any length is read.
    """
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    head = node.id if isinstance(node, ast.Name) else FOREIGN
    parts.append(meanings[head] if head in meanings else head)
    return ".".join(reversed(parts)).removeprefix(f"{BUILTINS}.")


def caught_errors(clause: ast.ExceptHandler, meanings: dict) -> set:
    """
    Args:
        clause: An `except` clause.
        meanings: What the names of the module stand for, see bound_meanings().

    Returns:
        The names of the errors it catches; a bare one catches BaseException.
    """
    if clause.type is None:
        return {"BaseException"}
    named = clause.type.elts if isinstance(clause.type, ast.Tuple) else [clause.type]
    return {meant_name(node, meanings) for node in named}


def last_blocks(statement: ast.stmt) -> list:
    """
    Args:
        statement: A statement.

    Returns:
        The blocks one of which runs last in it: none for one that leaves its
        own block at once, an empty one where the next statement can follow.
    """
    match statement:
        case ast.Return() | ast.Raise() | ast.Continue() | ast.Break():
            return []
        case ast.If():
            return [statement.body, statement.orelse]
        case ast.With() | ast.AsyncWith():
            return [statement.body]
        case ast.Match(cases=[*_, ast.match_case(pattern=ast.MatchAs(pattern=None), guard=None)]):
            return [case.body for case in statement.cases]
        case ast.Try() | ast.TryStar():
            return [statement.orelse or statement.body, *(clause.body for clause in statement.handlers)]
    return [[]]


def always_leaves(body: list) -> bool:
    """
    Args:
        body: The statements of a block.

    Returns:
        Whether the last one always leaves the block, by itself or at the end
        of each way through it. No recursion, so a long `elif` chain is read.
    """
    pending = [body]
    while pending:
        block = pending.pop()
        if not block:
            return False
        pending += last_blocks(block[-1])
    return True


def suppressible(node: ast.Try | ast.TryStar) -> bool:
    """
    Args:
        node: A `try` without `else` whose clauses only pass.

    Returns:
        Whether `with contextlib.suppress(...)` could replace it as it stands:
        one clause, no `finally`, one statement that holds no other. The
        search ends at the second one, or nested ones would be read again
        and again.
    """
    if len(node.handlers) > 1 or node.finalbody:
        return False
    held = (inner for statement in node.body for inner in ast.walk(statement) if isinstance(inner, ast.stmt))
    return len(list(itertools.islice(held, 2))) == 1


def refusals(asked: ast.expr | None, meanings: dict) -> set:
    """
    Args:
        asked: The expression a statement evaluates or deletes, or None.
        meanings: What the names of the module stand for, see bound_meanings().

    Returns:
        The errors it raises where what it asks for is not there, none where
        it asks for nothing.
    """
    match asked:
        case ast.Subscript():
            return {"KeyError", "IndexError", "LookupError"}
        case ast.Attribute():
            return {"AttributeError"}
        case ast.Call(func=ast.Attribute(attr="encode" | "decode" as codec)):
            return {f"Unicode{codec.title()}Error"}
        case ast.Call(func=ast.Name() as function) if meant_name(function, meanings) in {"getattr", "setattr", "delattr"}:
            return {"AttributeError"}
    return set()


def expected_errors(body: list, meanings: dict) -> set:
    """
    Args:
        body: The statements of a `try`.
        meanings: What the names of the module stand for, see bound_meanings().

    Returns:
        The errors that answer no where the body is a single question whether
        something is there, none for any other body.
    """
    match body:
        case [ast.Expr(value=ast.Name())]:
            return {"NameError"}
        case [ast.Delete(targets=[asked])]:
            return refusals(asked, meanings)
        case [ast.Expr(value=asked) | ast.Assign(value=asked) | ast.AnnAssign(value=asked) | ast.AugAssign(value=asked)]:
            return refusals(asked, meanings)
    return set()


def swallows(clause: ast.ExceptHandler, expected: set, meanings: dict) -> bool:
    """
    Args:
        clause: An `except` clause.
        expected: The errors its `try` asks for, see expected_errors().
        meanings: What the names of the module stand for, see bound_meanings().

    Returns:
        Whether it only passes on an error beyond the expected ones. The end
        of an iterator is no error, and ruff's S110 owns the single `pass` on
        every Exception.
    """
    if not all(isinstance(statement, ast.Pass) for statement in clause.body):
        return False
    caught = caught_errors(clause, meanings)
    if "StopIteration" in caught or (len(clause.body) == 1 and caught & {"Exception", "BaseException"}):
        return False
    return bool(caught - expected)


def goes_on(node: ast.AST) -> bool:
    """
    Args:
        node: Any node of a tree.

    Returns:
        Whether it is a `try` behind which the code goes on alike with and
        without the error, and no suppress() says the same shorter.
    """
    return isinstance(node, (ast.Try, ast.TryStar)) and not (node.orelse or always_leaves(node.body) or suppressible(node))


def typed_passes(text: str) -> list:
    """
    Args:
        text: Python source.

    Returns:
        The line of each `except` clause that names an error and only passes
        on it. None where the code after the `try` can tell that the error
        happened, where the `try` only asks whether something is there,
        where ruff's S110 reports it, and where suppress() could replace the
        `try`. A text without both words is not parsed.
    """
    tree = parsed(text.removeprefix("\ufeff")) if "except" in text and "pass" in text else None
    if tree is None:
        return []
    meanings = bound_meanings(tree)
    return sorted(
        clause.lineno
        for node in ast.walk(tree)
        if goes_on(node)
        for clause in node.handlers
        if swallows(clause, expected_errors(node.body, meanings), meanings)
    )
