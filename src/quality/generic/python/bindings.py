import ast
import collections

IMPORTS = (ast.Import, ast.ImportFrom)
DECLARATIONS = (ast.Global, ast.Nonlocal)
NAMED = {
    "FunctionDef": "name",
    "AsyncFunctionDef": "name",
    "ClassDef": "name",
    "ExceptHandler": "name",
    "MatchAs": "name",
    "MatchStar": "name",
    "MatchMapping": "rest",
    "TypeVar": "name",
    "ParamSpec": "name",
    "TypeVarTuple": "name",
    "arg": "arg",
}
ASSIGNED = {"Assign": "targets", "AnnAssign": "target", "TypeAlias": "name"}
EVERYTHING = "*"
BUILTINS = "builtins"


def offered(wanted) -> dict:
    """
    Args:
        wanted: Full dotted names of functions.

    Returns:
        Per module of them the names it offers, which a star import binds.
    """
    found = {}
    for name in wanted:
        module, _, last = name.rpartition(".")
        found.setdefault(module, set()).add(last)
    return found


def imported(node, offers: dict) -> dict:
    """
    Args:
        node: An import statement.
        offers: See offered().

    Returns:
        Each name it binds with the dotted name it stands for; one of a
        relative import starts with a dot.
    """
    if isinstance(node, ast.Import):
        return {alias.asname or alias.name.split(".")[0]: alias.name if alias.asname else alias.name.split(".")[0] for alias in node.names}
    module = "." * node.level + (node.module or "")
    found = {}
    for alias in node.names:
        names = offers.get(module, ()) if alias.name == EVERYTHING else (alias.name,)
        found.update({(alias.asname or name): f"{module}.{name}" for name in names})
    return found


def bound_names(node, offers: dict) -> list:
    """
    Args:
        node: Any node of a syntax tree.
        offers: See offered().

    Returns:
        The names the node itself binds, deletes or declares, those of the
        nodes below it left out.
    """
    if isinstance(node, ast.Name):
        return [] if isinstance(node.ctx, ast.Load) else [node.id]
    if isinstance(node, IMPORTS):
        return list(imported(node, offers))
    if isinstance(node, DECLARATIONS):
        return node.names
    field = NAMED.get(type(node).__name__)
    name = None if field is None else getattr(node, field)
    return [] if name is None else [name]


def targeted(target) -> set:
    """
    Args:
        target: What an assignment, a loop, a `with` or a call binds.

    Returns:
        The names it gives a value, none for one stored under a name, such as
        `rows[0]`.
    """
    found, pending = set(), [target]
    while pending:
        item = pending.pop()
        if isinstance(item, (ast.Tuple, ast.List)):
            pending += item.elts
        elif isinstance(item, ast.Starred):
            pending.append(item.value)
        elif isinstance(item, (ast.Name, ast.arg)):
            found.add(item.id if isinstance(item, ast.Name) else item.arg)
    return found


def assigned(node: ast.stmt) -> list:
    """
    Args:
        node: A statement.

    Returns:
        The targets it gives a new value, none for one that gives none.
    """
    field = ASSIGNED.get(type(node).__name__)
    if field is None or node.value is None:
        return []
    found = getattr(node, field)
    return found if isinstance(found, list) else [found]


def parameters(function) -> list:
    given = function.args
    single = [item for item in (given.vararg, given.kwarg) if item is not None]
    return [*given.posonlyargs, *given.args, *given.kwonlyargs, *single]


def defaults(function) -> list:
    """
    Args:
        function: A function definition or a lambda.

    Returns:
        Each parameter with a default and that default.
    """
    given = function.args
    positional = [*given.posonlyargs, *given.args]
    pairs = zip(positional[len(positional) - len(given.defaults) :], given.defaults, strict=True)
    return [*pairs, *((item, value) for item, value in zip(given.kwonlyargs, given.kw_defaults, strict=True) if value is not None)]


def annotations(function) -> list:
    given = [*(item.annotation for item in parameters(function)), getattr(function, "returns", None)]
    return [item for item in given if item is not None]


def mentions(value: ast.AST, name: str) -> bool:
    return any(isinstance(node, ast.Name) and node.id == name for node in ast.walk(value))


def leads(origin: str, wanted) -> bool:
    return any(name == origin or name.startswith(f"{origin}.") for name in wanted)


def contested(tree: ast.Module, wanted, offers: dict) -> frozenset:
    """
    Args:
        tree: Tree of a module.
        wanted: Full dotted names of functions.
        offers: See offered().

    Returns:
        The names that may stand for one of them or its module and that ruff
        cannot resolve: bound more than once in the file, by a star import,
        or, for a builtin, bound at all.
    """
    times = collections.Counter(offers.get(BUILTINS, ()))
    leading = set(times)
    for node in ast.walk(tree):
        times.update(bound_names(node, offers))
        if isinstance(node, IMPORTS):
            meant = [name for name, origin in imported(node, offers).items() if leads(origin, wanted)]
            leading.update(meant)
            times.update(meant if node.names[0].name == EVERYTHING else ())
    return frozenset(name for name in leading if times[name] > 1)
