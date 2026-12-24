import ast

from quality.generic.python.bindings import BUILTINS
from quality.generic.python.replaced import Builtins
from quality.generic.python.scopes import Place, Reader, Scope


class Origins:
    """
    Args:
        tree: Tree of a module.
        names: The names to follow, see bindings.contested().
        wanted: Full dotted names of the functions whose calls count.
        offers: See bindings.offered().

    Attributes:
        calls: Each call of the file with its place.
    """

    def __init__(self, tree: ast.Module, names, wanted, offers: dict):
        self.reader = Reader(tree, names, wanted, offers)
        self.builtins = Builtins(tree, self.reader, offers)
        self.calls = self.reader.calls
        self.found = {}

    def of(self, name: str | None, place: Place) -> set:
        """
        Args:
            name: The name a call starts with, None for none.
            place: Where the call stands.

        Returns:
            The dotted names of what it may stand for there: each import of
            the scope that binds it, wherever in that scope, and the builtin
            of that name while the module has not replaced it.
        """
        if name not in self.reader.names or self.hidden(name, place):
            return set()
        origins, asked, taken = self.behind(name, place.scope)
        module = self.reader.module.origins(name) if asked else set()
        own = {f"{BUILTINS}.{name}"} if asked and self.builtins.left(name, place, taken) else set()
        return origins | module | own

    def hidden(self, name: str, place: Place) -> bool:
        return name not in self.reader.declared and any(name in block for block in place.hidden)

    def behind(self, name: str, start: Scope) -> tuple:
        """
        Args:
            name: A followed name.
            start: The scope that reads it.

        Returns:
            The imports of the scopes that bind it for that one, whether the
            module is asked for it, and whether a default took it when its
            function was defined, as in `def f(eval=eval)`.
        """
        way, scope = [], start
        while scope is not None and (name, scope) not in self.found:
            way.append(scope)
            scope = scope.above(name)
        for inner in reversed(way):
            outer = inner.above(name)
            origins, asked, taken = (set(), inner.asks_module(name), False) if outer is None else self.found[name, outer]
            asked = asked or (inner.is_class() and name in inner.bound)
            self.found[name, inner] = origins | inner.origins(name), asked, taken or name in inner.passed
        return self.found[name, start]
