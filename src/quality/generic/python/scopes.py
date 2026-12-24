import ast
import bisect
import dataclasses

from quality.generic.python.bindings import (
    IMPORTS,
    annotations,
    bound_names,
    defaults,
    imported,
    leads,
    parameters,
    targeted,
)

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)
LOOPS = (ast.For, ast.AsyncFor)
CONTEXTS = (ast.With, ast.AsyncWith)
ALIAS = "TypeAlias"


def beside(node, nodes: list) -> list:
    taken = {id(item) for item in nodes}
    return [item for item in ast.iter_child_nodes(node) if id(item) not in taken]


@dataclasses.dataclass(eq=False)
class Scope:
    """
    Attributes:
        node: The module, class, function, lambda or comprehension.
        parent: The scope around it, None for the module.
        typed: Whether it holds only type parameters, or a type alias.
        bound: Followed names it binds.
        imports: Per name the dotted names its imports bind it to.
        shared: Names it declares `global`.
        borrowed: Names it declares `nonlocal`.
        passed: Names it also takes from the scope around it: a parameter
            whose default reads its own name, as in `def f(os=os)`.
        freed: Names it deletes, also at the end of an `except ... as`.
    """

    node: ast.AST
    parent: "Scope | None"
    typed: bool
    bound: set = dataclasses.field(default_factory=set)
    imports: dict = dataclasses.field(default_factory=dict)
    shared: set = dataclasses.field(default_factory=set)
    borrowed: set = dataclasses.field(default_factory=set)
    passed: set = dataclasses.field(default_factory=set)
    freed: set = dataclasses.field(default_factory=set)

    def is_class(self) -> bool:
        return isinstance(self.node, ast.ClassDef) and not self.typed

    def asks_module(self, name: str) -> bool:
        return self.parent is None or name in self.shared

    def above(self, name: str) -> "Scope | None":
        """
        Args:
            name: A followed name.

        Returns:
            The scope Python asks next for the name when this one reads it,
            None where the answer is found here or in the module. A class
            answers its own body, its type parameters and what its body hands
            on by a default, no function in it.
        """
        settled = name in self.bound - self.passed and not self.is_class() and not self.typed
        if settled or self.asks_module(name):
            return None
        outer = self.parent
        while outer.is_class() and not self.typed and name not in self.passed:
            outer = outer.parent
        return outer

    def origins(self, name: str) -> set:
        return self.imports[name] if name in self.imports else set()

    def declare(self, node, names: set) -> None:
        """
        Args:
            node: A node that binds, deletes or declares names.
            names: The followed ones of them.
        """
        if isinstance(node, ast.Global):
            self.shared |= names
        elif isinstance(node, ast.Nonlocal):
            self.borrowed |= names
        else:
            self.bound |= names
        if isinstance(node, ast.ExceptHandler) or isinstance(getattr(node, "ctx", None), ast.Del):
            self.freed |= names

    def give(self, other: "Scope", name: str) -> None:
        """
        Args:
            other: The scope a declaration of this one names.
            name: The declared name.
        """
        other.bound.add(name)
        other.imports.setdefault(name, set()).update(self.imports.pop(name, ()))
        other.freed |= self.freed & {name}


@dataclasses.dataclass(frozen=True)
class Place:
    """
    Attributes:
        scope: The scope a node belongs to.
        row: Position of its statement in the module.
        hidden: Per loop, `with` or `except` around it in the same scope the
            names that block binds first and never again.
    """

    scope: Scope
    row: int
    hidden: tuple


class Reader:
    """
    Args:
        tree: Tree of a module.
        names: The names to follow, see bindings.contested().
        wanted: Full dotted names of the functions whose calls count.
        offers: See bindings.offered().

    Attributes:
        module: The scope of the module.
        declared: Names a `global` or `nonlocal` of the module names.
        calls: Each call with its place.
    """

    def __init__(self, tree: ast.Module, names, wanted, offers: dict):
        self.names = names
        self.wanted = wanted
        self.offers = offers
        self.module = Scope(tree, None, False)
        self.scopes = [self.module]
        self.read = positions(tree, names)
        self.calls = []
        pending = [(node, Place(self.module, row, ())) for row, node in enumerate(tree.body)]
        while pending:
            node, place = pending.pop()
            pending += self.parts(node, place)
        self.declared = {name for scope in self.scopes for name in scope.shared | scope.borrowed}
        self.settle()

    def settle(self) -> None:
        declared = [(scope, name) for scope in self.scopes for name in scope.shared | scope.borrowed]
        for scope, name in declared:
            scope.bound.discard(name)
        for scope, name in declared:
            home = None if name in scope.shared else scope.parent
            while home is not None and (name not in home.bound or home.is_class()):
                home = home.parent
            scope.give(home or self.module, name)

    def bind(self, node, place: Place) -> None:
        names = self.names & set(bound_names(node, self.offers))
        if not names:
            return
        for block in place.hidden:
            block -= names
        place.scope.declare(node, names)
        for name, origin in imported(node, self.offers).items() if isinstance(node, IMPORTS) else ():
            if name in names and leads(origin, self.wanted):
                place.scope.imports.setdefault(name, set()).add(origin)

    def inside(self, node, place: Place, typed: bool) -> Place:
        scope = Scope(node, place.scope, typed)
        self.scopes.append(scope)
        return Place(scope, place.row, ())

    def parts(self, node, place: Place) -> list:
        """
        Args:
            node: A node of the tree.
            place: Its place.

        Returns:
            The nodes below it, each with its place.
        """
        self.bind(node, place)
        if isinstance(node, ast.Call):
            self.calls.append((node, place))
        for kinds, handle in PARTS:
            if isinstance(node, kinds):
                return handle(self, node, place)
        if type(node).__name__ == ALIAS:
            inner = self.inside(node, place, True)
            return [(node.name, place), *((item, inner) for item in [*node.type_params, node.value])]
        return [(item, place) for item in ast.iter_child_nodes(node)]

    def walrus(self, node: ast.NamedExpr, place: Place) -> list:
        scope = place.scope
        while isinstance(scope.node, COMPREHENSIONS):
            scope = scope.parent
        return [(node.target, dataclasses.replace(place, scope=scope)), (node.value, place)]

    def block(self, node, place: Place) -> list:
        """
        Args:
            node: A loop, a `with` or an `except`.
            place: Its place.

        Returns:
            The nodes below it, each with its place: its body knows the names
            the head binds to something it does not read from them.
        """
        names = self.names & {node.name} if isinstance(node, ast.ExceptHandler) else self.told_apart(heads(node))[0]
        inner = dataclasses.replace(place, hidden=(*place.hidden, set(names))) if names else place
        return [*((item, inner) for item in node.body), *((item, place) for item in beside(node, node.body))]

    def reads(self, value: ast.expr, name: str) -> bool:
        rows = self.read[name]
        first = bisect.bisect_left(rows, (value.lineno, value.col_offset))
        return first < len(rows) and rows[first] < (value.end_lineno, value.end_col_offset)

    def told_apart(self, pairs: list) -> tuple:
        """
        Args:
            pairs: Targets, each with the value it is bound to.

        Returns:
            The followed names they bind to something else, and those a value
            reads itself, as in `for os in [os]`.
        """
        met = [(self.names & targeted(target), value) for target, value in pairs]
        kept = {name for names, value in met for name in names if self.reads(value, name)}
        return set().union(*(names for names, _ in met)) - kept, kept

    def generic(self, node, place: Place) -> tuple:
        """
        Args:
            node: A function, a lambda or a class.
            place: Its place.

        Returns:
            Its type parameters and the place they and its body stand in, a
            scope between the two others.
        """
        found = getattr(node, "type_params", [])
        return found, self.inside(node, place, True) if found else place

    def class_body(self, node: ast.ClassDef, place: Place) -> list:
        generic, between = self.generic(node, place)
        inner = self.inside(node, between, False)
        rest = beside(node, [*node.body, *generic])
        return [*((item, inner) for item in node.body), *((item, between) for item in generic), *((item, place) for item in rest)]

    def function(self, node, place: Place) -> list:
        generic, between = self.generic(node, place)
        inner = self.inside(node, between, False)
        for item in parameters(node):
            self.bind(item, inner)
        given = defaults(node)
        inner.scope.passed |= self.told_apart(given)[1]
        body = [node.body] if isinstance(node, ast.Lambda) else node.body
        rest = [*getattr(node, "decorator_list", ()), *annotations(node), *(value for _, value in given)]
        return [*((item, inner) for item in body), *((item, between) for item in generic), *((item, place) for item in rest)]

    def comprehension(self, node, place: Place) -> list:
        inner = self.inside(node, place, False)
        inner.scope.passed |= self.told_apart([(part.target, part.iter) for part in node.generators])[1]
        first, *others = node.generators
        results = (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,)
        rest = [first.target, *first.ifs, *others, *results]
        return [(first.iter, place), *((item, inner) for item in rest)]


def positions(tree: ast.Module, names) -> dict:
    found = [node for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id in names]
    return {name: sorted((node.lineno, node.col_offset) for node in found if node.id == name) for name in names}


def heads(node) -> list:
    if isinstance(node, LOOPS):
        return [(node.target, node.iter)]
    return [(item.optional_vars, item.context_expr) for item in node.items if item.optional_vars is not None]


PARTS = (
    (FUNCTIONS, Reader.function),
    (ast.ClassDef, Reader.class_body),
    (COMPREHENSIONS, Reader.comprehension),
    (ast.NamedExpr, Reader.walrus),
    ((*LOOPS, *CONTEXTS, ast.ExceptHandler), Reader.block),
)
