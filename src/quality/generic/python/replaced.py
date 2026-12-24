import ast

from quality.generic.python.bindings import (
    BUILTINS,
    IMPORTS,
    assigned,
    bound_names,
    mentions,
    targeted,
)
from quality.generic.python.scopes import Place, Reader

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
TRIES = (ast.Try, ast.TryStar)
EXIT = ("sys", "exit")


def exits(tree: ast.Module, offers: dict) -> bool:
    """
    Args:
        tree: Tree of a module.
        offers: See bindings.offered().

    Returns:
        Whether `sys.exit` means that function everywhere in it: only a plain
        `import sys` binds the name, and nothing is stored under the other.
    """
    module, last = EXIT
    for node in ast.walk(tree):
        stored = isinstance(node, ast.Attribute) and node.attr == last and not isinstance(node.ctx, ast.Load)
        plain = isinstance(node, ast.Import) and all(alias.asname != module for alias in node.names)
        if stored or (module in bound_names(node, offers) and not plain):
            return False
    return True


def branches(node) -> list:
    """
    Args:
        node: An `if` with its `elif` and `else`, or a `try`.

    Returns:
        The statements of each way through it, an empty list for a missing
        `else` of an `if`.
    """
    if not isinstance(node, ast.If):
        return [[*node.body, *node.orelse], *(item.body for item in node.handlers)]
    blocks = [node.body]
    while len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
        node = node.orelse[0]
        blocks.append(node.body)
    return [*blocks, node.orelse]


def applied(node) -> list:
    extra = [*node.bases, *(item.value for item in node.keywords)] if isinstance(node, ast.ClassDef) else []
    return [*node.decorator_list, *extra]


class Builtins:
    """
    Args:
        tree: Tree of a module.
        reader: What it binds and calls.
        offers: See bindings.offered().
    """

    def __init__(self, tree: ast.Module, reader: Reader, offers: dict):
        self.offers = offers
        self.names = reader.names & offers.get(BUILTINS, set())
        self.exits = bool(self.names) and exits(tree, offers)
        self.freed = reader.module.freed
        self.last = {name: next((row for row, node in enumerate(tree.body) if self.replaced_by(node, name)), None) for name in self.names}

    def replaced(self, body: list, name: str) -> bool:
        """
        Args:
            body: Statements that run one after the other.
            name: Name of a builtin.

        Returns:
            Whether the name stands for something else wherever the module
            goes on after them.
        """
        return any(self.replaced_by(node, name) for node in body)

    def replaced_by(self, node: ast.stmt, name: str) -> bool:
        if isinstance(node, (ast.If, *TRIES)):
            last = [] if isinstance(node, ast.If) else node.finalbody
            return self.replaced(last, name) or all(self.replaced(way, name) for way in branches(node))
        return self.rebinds(node, name) or self.leaves(node)

    def rebinds(self, node: ast.stmt, name: str) -> bool:
        if isinstance(node, IMPORTS):
            return name in bound_names(node, self.offers)
        if isinstance(node, (*FUNCTIONS, ast.ClassDef)):
            return node.name == name and not any(mentions(item, name) for item in applied(node))
        return any(name in targeted(target) for target in assigned(node)) and not mentions(node.value, name)

    def leaves(self, node: ast.stmt) -> bool:
        call = node.value if isinstance(node, ast.Expr) else None
        function = call.func if isinstance(call, ast.Call) else None
        ended = isinstance(function, ast.Attribute) and isinstance(function.value, ast.Name) and (function.value.id, function.attr) == EXIT
        return isinstance(node, ast.Raise) or (ended and self.exits)

    def left(self, name: str, place: Place, taken: bool) -> bool:
        """
        Args:
            name: A followed name.
            place: Where it is called and means what the module binds.
            taken: Whether a default took it when its function was defined.

        Returns:
            Whether a builtin may still stand behind the name there: until
            the module has replaced it, but not where a function of that name
            calls itself.
        """
        if name not in self.names:
            return False
        last = self.last[name]
        kept = last is None or place.row <= last
        return name in self.freed or (kept and (taken or not itself(name, place)))


def itself(name: str, place: Place) -> bool:
    scope, node = place.scope, None
    while scope.parent is not None:
        scope, node = scope.parent, scope.node
    return isinstance(node, FUNCTIONS) and node.name == name and not node.decorator_list
