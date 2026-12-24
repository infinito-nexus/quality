import ast
from collections import Counter
from dataclasses import dataclass

from quality.adapters.pylabels import EQUALS, SELF, call_name

SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
READS = (ast.Starred, ast.Compare, ast.BinOp)
RENDERS = ("render", "template")
BUILTINS = frozenset({"str", "len", "sorted", "list", "dict", "set", "tuple"})
NAMING = {
    ast.arg: "arg",
    ast.FunctionDef: "name",
    ast.AsyncFunctionDef: "name",
    ast.ClassDef: "name",
    ast.ExceptHandler: "name",
    ast.MatchAs: "name",
    ast.MatchStar: "name",
    ast.MatchMapping: "rest",
}


@dataclass(frozen=True)
class Bindings:
    """
    Args:
        times: Name to how often the body binds it in any way.
        values: Name to the expression a plain assignment gives it.
        exposed: Name to the reads of it that may change its value or give it
            a second name, None for a constant that a function gives out.
    """

    times: Counter
    values: dict
    exposed: dict

    def kept(self, node, value) -> bool:
        """
        Args:
            node: A name that is read.
            value: What it is bound to.

        Returns:
            Whether it holds the value there, whatever else the body does.
        """
        safe = isinstance(value, ast.Constant) or all(read is node for read in self.exposed.get(node.id, ()))
        return value is not None and self.times[node.id] == 1 and safe


NOTHING = Bindings(Counter(), {}, {})


def bound_names(node) -> list:
    if isinstance(node, ast.Name):
        return [] if isinstance(node.ctx, ast.Load) else [node.id]
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return [(alias.asname or alias.name).split(".")[0] for alias in node.names]
    if isinstance(node, (ast.Global, ast.Nonlocal)):
        return node.names * 2
    name = getattr(node, NAMING[type(node)]) if type(node) in NAMING else None
    return [name] if name else []


def reading(child, call) -> bool:
    """
    Returns:
        Whether a call only reads a part of it, the object of a method or an
        argument.
    """
    if child is call.func:
        return call_name(child) in RENDERS
    return call_name(call.func) in EQUALS or (isinstance(call.func, ast.Name) and call.func.id in BUILTINS)


def holds(child, node) -> bool:
    """
    Returns:
        Whether an expression still holds the value itself that its part holds.
    """
    if isinstance(node, (ast.Subscript, ast.Attribute)):
        return child is node.value and isinstance(node.ctx, ast.Load)
    return isinstance(node, (ast.List, ast.Tuple)) or (isinstance(node, ast.keyword) and node.arg is not None)


def harmless(node, parents: dict) -> bool:
    """
    Args:
        node: A name that is read.
        parents: Node to the node around it.

    Returns:
        Whether nothing can change its value there: it is compared, copied by
        `*` or `**`, or read by a call known to change nothing.
    """
    child, node = node, parents[node]
    while holds(child, node):
        child, node = node, parents[node]
    if isinstance(node, ast.Call):
        return reading(child, node)
    if isinstance(node, ast.Dict):
        return any(key is None and value is child for key, value in zip(node.keys, node.values))
    return isinstance(node, (*READS, ast.keyword))


def read_names(nodes: list) -> list:
    return [node for node in nodes if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)]


def scoped(body) -> list:
    """
    Returns:
        The nodes of a function or module outside the functions, classes and
        lambdas in it.
    """
    found, pending = [], list(body.body)
    while pending:
        node = pending.pop()
        found.append(node)
        pending += () if isinstance(node, SCOPES) else ast.iter_child_nodes(node)
    return found


def plain_values(body) -> dict:
    plain = [node for node in scoped(body) if isinstance(node, ast.Assign) and len(node.targets) == 1]
    return {node.targets[0].id: node.value for node in plain if isinstance(node.targets[0], ast.Name)}


def bindings(body) -> Bindings:
    """
    Args:
        body: A function or the tree of a module, whose functions count as
            part of it.

    Returns:
        What it binds.
    """
    nodes = list(ast.walk(body))
    parents = {child: node for node in nodes for child in ast.iter_child_nodes(node)}
    times = Counter(name for node in nodes if node is not body for name in bound_names(node))
    exposed = {}
    for node in read_names(nodes):
        if not harmless(node, parents):
            given = isinstance(body, ast.Module) and isinstance(parents[node], ast.Return)
            exposed.setdefault(node.id, []).append(None if given else node)
    return Bindings(times, plain_values(body), exposed)


def answer(function):
    """
    Returns:
        The value of the one return statement of a function that is no
        generator, or None.
    """
    ends = [node for node in scoped(function) if isinstance(node, (ast.Return, ast.Yield, ast.YieldFrom))]
    return ends[0].value if len(ends) == 1 and isinstance(ends[0], ast.Return) else None


def positions(function, method: bool) -> list:
    names = [item.arg for item in [*function.args.posonlyargs, *function.args.args]]
    return names[1:] if method and names and names[0] in SELF else names


def mapping(spread: list, keywords: list):
    """
    Args:
        spread: Expressions of mappings.
        keywords: The keywords of a call.

    Returns:
        The dict literal in which the keywords come after the mappings, as
        `{**spread, **keywords}`.
    """
    keys = [None if item.arg is None else ast.Constant(value=item.arg) for item in keywords]
    return ast.Dict(keys=[*(None for _ in spread), *keys], values=[*spread, *(item.value for item in keywords)])


def unclear(keywords: list, missing: set) -> bool:
    """
    Returns:
        Whether an unpacked mapping among the keywords may fill one of the
        missing parameters.
    """
    return bool(missing) and any(item.arg is None for item in keywords)


def handed(call, function, method: bool) -> dict:
    """
    Args:
        call: The call.
        function: The function it calls.
        method: Whether it is called through self or cls.

    Returns:
        Parameter to its argument; the `**values` parameter to a mapping
        written out with the keywords it takes up, unless one of an unpacked
        mapping may fill another parameter.
    """
    names = positions(function, method)
    known = {item.arg for item in [*function.args.args, *function.args.kwonlyargs]} - {*SELF}
    found = {} if any(isinstance(item, ast.Starred) for item in call.args) else dict(zip(names, call.args))
    found.update({item.arg: item.value for item in call.keywords if item.arg in known})
    rest = [item for item in call.keywords if item.arg not in known]
    if function.args.kwarg is None or unclear(rest, {*names, *known} - {*found}):
        return found
    return {**found, function.args.kwarg.arg: mapping([], rest)}
