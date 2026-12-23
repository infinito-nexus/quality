import ast
from collections import Counter

from quality.adapters.pychecks import Analyzer
from quality.adapters.pylabels import DATA, MUTATORS, ORIGINS, SELF, TEMP_ONLY, is_name
from quality.adapters.pymodules import Module, assigned_names
from quality.adapters.pyprogram import parameters
from quality.adapters.textpresence import Tests, judged

WRITERS = frozenset({"write_text", "write_bytes"})
COLLECTIONS = (ast.List, ast.Tuple, ast.Set)
BUILDERS = ("sorted", "set", "frozenset", "tuple", "list")
EQUALITIES = (ast.Eq, ast.Is)


def blank(value) -> bool:
    return value is None or isinstance(value, bool) or value in (0, "", b"")


def elements(node) -> list | None:
    """
    Returns:
        The items of a collection literal, or of one a sequence builtin such
        as sorted takes; None for anything else.
    """
    if isinstance(node, COLLECTIONS):
        return node.elts
    if isinstance(node, ast.Dict):
        return None if None in node.keys else [*node.keys, *node.values]
    if isinstance(node, ast.Call) and is_name(node.func, BUILDERS) and len(node.args) == 1 and not node.keywords:
        return elements(node.args[0])
    return None


def literal(node, known) -> bool:
    """
    Args:
        node: An expression.
        known: Tells whether a name or attribute in it is a constant.

    Returns:
        True where it is built of literals and such constants alone.
    """
    if isinstance(node, (ast.Name, ast.Attribute)):
        return known(node)
    if isinstance(node, ast.UnaryOp):
        return isinstance(node.operand, ast.Constant)
    items = elements(node)
    return isinstance(node, ast.Constant) or (items is not None and all(literal(item, known) for item in items))


def pure(node) -> bool:
    return literal(node, lambda _: False)


def filled(node) -> bool:
    """
    Returns:
        True where a literal states a value: no empty collection, None,
        bool, zero or empty string, which an invariant such as "no
        offenders" compares with.
    """
    if isinstance(node, ast.Constant):
        return not blank(node.value)
    if isinstance(node, ast.UnaryOp):
        return filled(node.operand)
    return bool(elements(node))


def single_value(statements: list, name: str):
    """
    Returns:
        The value of the one assignment of the name among the statements
        where it is a literal; None where there is none, more, or another.
    """
    values = [
        node.value
        for node in statements
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None and assigned_names(node) == {name}
    ]
    return values[0] if len(values) == 1 and pure(values[0]) else None


def local_literals(function) -> dict:
    """
    Returns:
        Each name the test binds, its parameters included, to the literal
        it holds, or None where it is bound otherwise, more than once, or
        changed in place afterwards.
    """
    stores = Counter(node.id for node in ast.walk(function) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store))
    assigned = {}
    for node in ast.walk(function):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            for name in assigned_names(node):
                assigned.setdefault(name, []).append(node)
    found = dict.fromkeys(parameters(function))
    found.update({name: single_value(assigned.get(name, []), name) if count == 1 else None for name, count in stores.items()})
    found.update(dict.fromkeys(mutated(function)))
    return found


def mutated(function) -> set:
    """
    Returns:
        The names a mutator method such as append, an item store or an item
        delete changes in place.
    """
    found = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in MUTATORS:
            found.add(node.func.value)
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, (ast.Store, ast.Del)):
            found.add(node.value)
    return {node.id for node in found if isinstance(node, ast.Name)}


def rebound(cls) -> frozenset:
    """
    Args:
        cls: Class definition of a test.

    Returns:
        The attributes any of its methods assigns or deletes through self or
        cls, so the class literal is not what the test reads.
    """
    return frozenset(
        node.attr
        for node in ast.walk(cls)
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)) and is_name(node.value, SELF)
    )


def class_literals(cls) -> dict:
    """
    Args:
        cls: Class definition.

    Returns:
        Each attribute one statement of its body alone assigns, to the
        literal it holds.
    """
    values = {}
    for node in cls.body:
        names = assigned_names(node) if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None else ()
        if len(names) == 1:
            values.setdefault(*names, []).append(node.value)
    return {name: found[0] for name, found in values.items() if len(found) == 1 and pure(found[0])}


class Pinning(Analyzer):
    """
    Args:
        program: Resolves calls, module constants and class attributes.
        setting: Scope, name taints and attribute taints of the test body.
        literals: What local_literals() returns for the test.
    """

    def __init__(self, program, setting: tuple, literals: dict):
        super().__init__(program, *setting)
        self.literals = literals
        self.pinning = False
        self.every = 0

    def stmt_Assert(self, node):
        test = node.test
        if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], EQUALITIES):
            self.pinning |= self.pinned(test.left, test.comparators[0])
        super().stmt_Assert(node)

    def form_equal(self, args):
        self.pinning |= self.pinned(args[0], args[1])
        return super().form_equal(args)

    def statement_call(self, call) -> None:
        func = call.func
        if isinstance(func, ast.Attribute) and func.attr in WRITERS and isinstance(func.value, ast.Name):
            self.env[func.value.id] = (self.taint(func.value) - ORIGINS) | TEMP_ONLY
            self.memo.clear()
        super().statement_call(call)

    def stmt_For(self, node):
        every = DATA in self.taint(node.iter)
        self.every += every
        super().stmt_For(node)
        self.every -= every

    stmt_AsyncFor = stmt_For

    def pinned(self, left, right) -> bool:
        """
        Args:
            left: One side of an equality assertion.
            right: The other side.

        Returns:
            Whether one side holds data read from the repository and the other
            a constant; False inside a loop over such data, where the assertion
            states a rule for every entry.
        """
        if self.every:
            return False
        return any(self.constant(written) and DATA in self.taint(read) for read, written in ((left, right), (right, left)))

    def constant(self, node) -> bool:
        if isinstance(node, (ast.Name, ast.Attribute)):
            value = self.resolved(node)
            return value is not None and self.program.states(value)
        return literal(node, self.known) and filled(node)

    def known(self, node) -> bool:
        return self.resolved(node) is not None

    def resolved(self, node):
        """
        Returns:
            The literal a name or attribute holds: a local of the test, a
            constant of its module or one it imports, or a class attribute;
            None for anything else.
        """
        if isinstance(node, ast.Name):
            return self.literals[node.id] if node.id in self.literals else self.module_constant(self.scope.module, node.id)
        owner = node.value.id if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) else None
        if owner is not None and (owner in SELF or owner not in self.literals):
            return self.member_constant(owner, node.attr)
        return None

    def module_constant(self, module: Module, name: str):
        found = self.program.index.lookup(module, name, 0)
        if found is None or found[0] != "constant":
            return None
        held, key = found[1], found[2]
        if key not in held.constants:
            held.constants[key] = single_value(held.assigned[key], key)
        return held.constants[key]

    def member_constant(self, owner: str, attr: str):
        if owner in SELF:
            cls = self.scope.cls
            return None if cls is None or attr in self.program.rebound(cls) else self.program.literals(cls).get(attr)
        found = self.program.index.lookup(self.scope.module, owner, 0)
        if found is not None and found[0] == "class":
            return self.program.literals(found[2]).get(attr)
        return self.module_constant(found[1], attr) if found is not None and found[0] == "module" else None


class Pins(Tests):
    def __init__(self, index):
        super().__init__(index)
        self.facts = {}

    def fact(self, of, node):
        """
        Args:
            of: Function of a syntax node.
            node: The node, which the index keeps as long as this program.

        Returns:
            What the function gives for it, computed once.
        """
        key = (of, id(node))
        if key not in self.facts:
            self.facts[key] = of(node)
        return self.facts[key]

    def rebound(self, cls) -> frozenset:
        return self.fact(rebound, cls)

    def literals(self, cls) -> dict:
        return self.fact(class_literals, cls)

    def states(self, value) -> bool:
        return self.fact(filled, value)

    def hit(self, module: Module, cls, function) -> bool:
        """
        Returns:
            True where the test asserts that data read from a repository
            path equals a literal, a constant or a collection of them.
        """
        analyzer = Pinning(self, self.setting(module, cls, function), local_literals(function))
        analyzer.block(function.body)
        return analyzer.pinning


value_pinning = judged(Pins)
