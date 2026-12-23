import ast

from quality.adapters.pybookkeeping import Body, none_test, sentinels
from quality.adapters.pycalls import Calls
from quality.adapters.pylabels import (
    CARRIED,
    CROSS,
    EMPTY,
    KEYED,
    NAMED,
    ORDERED,
    ORIGINS,
    OTHER,
    OWN_FILE,
    PATH,
    PATH_ATTRS,
    PATHS,
    PLANTED,
    PRESENT,
    PUNCTUATION,
    REAL_ONLY,
    SELF,
    SEQUENCE_NODES,
    SET_OPERATORS,
    STATUS_ONLY,
    STRUCT,
    TAGS,
    TEMP,
    TEMP_NAME,
    TEMP_ONLY,
    TEXT,
    WAIVER,
    bound,
    climbed,
    contained,
    empty_literal,
    flip,
    is_name,
    key_like,
    scalar_leaf,
    sequences,
    texts,
    trivial,
    waived,
)


class Names(dict):
    """
    Args:
        below: The names around a body and what each holds. They stay as they
            are: what the body binds is held here and read first, so a body
            costs what it binds, not what surrounds it.
    """

    def __init__(self, below: dict):
        super().__init__()
        self.below = below

    def __missing__(self, name: str):
        return self.below[name]

    def __contains__(self, name: str) -> bool:
        return super().__contains__(name) or name in self.below

    def get(self, name: str, absent):
        return self[name] if name in self else absent


class Undo:
    """
    Attributes:
        log: Each store since the outermost expression began, as the mapping,
            the key, whether it held the key and what it held.
    """

    def __init__(self):
        self.log = []

    def store(self, held: dict, key, value) -> None:
        present = key in held
        self.log.append((held, key, present, held[key] if present else None))
        held[key] = value

    def back(self, mark: int) -> None:
        """
        Args:
            mark: Length of the log at the point to go back to.
        """
        while len(self.log) > mark:
            held, key, present, value = self.log.pop()
            if present:
                held[key] = value
            else:
                del held[key]


def crossed(first, second) -> frozenset:
    return frozenset({CROSS}) if texts(first) and texts(second) and not texts(first) & texts(second) else EMPTY


def worded(items: list) -> bool:
    return any((isinstance(item, ast.Constant) and isinstance(item.value, str) and not trivial(item)) or (isinstance(item, ast.JoinedStr) and worded(item.values)) for item in items)


def named_value(values: list, taints: list) -> bool:
    return any(isinstance(item, ast.FormattedValue) and NAMED in found and not texts(found) for item, found in zip(values, taints))


def mixed(base, literal: bool) -> frozenset:
    """
    Args:
        base: Taint of what an f-string starts with, or a list or dict
            literal unpacks.
        literal: Whether a literal with a word stands beside it: for an
            f-string one ending a line, since a message names a line
            without one, or a constant of the code beside such a line.

    Returns:
        PLANTED where read text as it was read, with no presence tag as a
        list of findings has, gets a literal with a word added, as when a
        test appends a line to a read file before it checks it.
    """
    return frozenset({PLANTED}) if literal and texts(base) and not base & TAGS else EMPTY


class Expressions(Calls):
    def taint(self, node) -> frozenset:
        """
        Args:
            node: An expression, or None.

        Returns:
            Its taint, evaluated once per outermost call: the memo falls on
            the next binding, which changes what a name holds, and on exit.
        """
        handler = getattr(self, f"expr_{type(node).__name__}", None)
        if handler is None or node is None:
            return EMPTY
        key = id(node)
        if key in self.memo:
            return self.memo[key]
        self.depth += 1
        try:
            found = self.memo[key] = frozenset(handler(node))
        finally:
            self.depth -= 1
            if not self.depth:
                self.memo.clear()
                self.supplied.clear()
                self.undo.log.clear()
        return found

    def union(self, nodes) -> frozenset:
        return frozenset().union(*(self.taint(node) for node in nodes))

    def text_label(self, node) -> frozenset:
        return frozenset({f"{TEXT}{self.scope.module.path}:{node.lineno}:{node.col_offset}"})

    def expr_Name(self, node):
        if node.id == "__file__":
            return PATHS | ({OWN_FILE} if self.scope.module.test else REAL_ONLY)
        found = self.env.get(node.id, None)
        if found is None:
            found = self.program.global_taint(self.scope.module, node.id)
        return found | (TEMP_ONLY if TEMP_NAME.match(node.id) else EMPTY)

    def expr_Attribute(self, node):
        temp = TEMP_ONLY if TEMP_NAME.match(node.attr) else EMPTY
        if is_name(node.value, SELF):
            return self.own.get(node.attr, frozenset()) | self.attrs.get(node.attr, frozenset()) | temp
        if isinstance(node.value, ast.Name) and node.value.id not in self.env:
            member = self.program.member_taint(self.scope.module, node.value.id, node.attr)
            if member is not None:
                return member
        base = self.taint(node.value)
        if node.attr in PATH_ATTRS and base & {PATH, TEMP}:
            return PATHS | climbed(base & CARRIED, node.attr)
        return base - STATUS_ONLY

    def expr_BinOp(self, node):
        left, right = self.taint(node.left), self.taint(node.right)
        joined = crossed(left, right) if isinstance(node.op, SET_OPERATORS) else EMPTY
        return left | right | joined | self.planted(node, left, right)

    def planted(self, node, left, right) -> frozenset:
        if not isinstance(node.op, ast.Add) or bool(texts(left)) == bool(texts(right)):
            return EMPTY
        other = node.right if texts(left) else node.left
        number = isinstance(other, ast.Constant) and not isinstance(other.value, str)
        return EMPTY if number or trivial(other) else frozenset({PLANTED})

    def expr_Constant(self, node):
        if not isinstance(node.value, str) or not node.value:
            return EMPTY
        if trivial(node):
            return frozenset({PUNCTUATION})
        if WAIVER.search(node.value):
            return EMPTY
        return frozenset({NAMED, KEYED}) if key_like(node) else frozenset({NAMED})

    def expr_BoolOp(self, node):
        exempting = not all(waived(value) for value in node.values)
        return frozenset().union(*(self.taint(value) - (TAGS if exempting and waived(value) else EMPTY) for value in node.values))

    def expr_UnaryOp(self, node):
        inner = self.taint(node.operand)
        return flip(inner) if isinstance(node.op, ast.Not) else inner

    def expr_IfExp(self, node):
        return self.union((node.test, node.body, node.orelse))

    def expr_JoinedStr(self, node):
        taints = [self.taint(item) for item in node.values]
        base = taints[0] if node.values and isinstance(node.values[0], ast.FormattedValue) else EMPTY
        lines = [item for item in node.values[1:] if isinstance(item, ast.Constant) and "\n" in str(item.value)]
        named = bool(lines) and named_value(node.values[1:], taints[1:])
        return (frozenset().union(*taints) - {PUNCTUATION}) | mixed(base, worded(lines) or named)

    def expr_FormattedValue(self, node):
        return self.taint(node.value)

    def expr_Subscript(self, node):
        return self.taint(node.value) - TAGS - STATUS_ONLY

    def expr_Starred(self, node):
        return self.taint(node.value)

    def expr_Await(self, node):
        return self.taint(node.value)

    def expr_Tuple(self, node):
        return self.union(node.elts)

    expr_Set = expr_Tuple

    def expr_List(self, node):
        taints = [self.taint(item) for item in node.elts]
        base = frozenset().union(*(found for item, found in zip(node.elts, taints) if isinstance(item, ast.Starred)))
        return frozenset().union(*taints) | mixed(base, worded(node.elts))

    def expr_Dict(self, node):
        pairs = [(key, self.taint(key), self.taint(value)) for key, value in zip(node.keys, node.values)]
        base = frozenset().union(*(found for key, _, found in pairs if key is None))
        return frozenset().union(*(taint for _, first, second in pairs for taint in (first, second))) | mixed(base, worded(node.values))

    def expr_NamedExpr(self, node):
        found = self.taint(node.value)
        self.bind(node.target, found)
        return found

    def expr_Yield(self, node):
        self.ret |= self.taint(node.value)
        return EMPTY

    expr_YieldFrom = expr_Yield

    def expr_Compare(self, node):
        if len(node.ops) != 1:
            return self.order(node.left, node.comparators[-1], False)
        left, operator, right = node.left, node.ops[0], node.comparators[0]
        if isinstance(operator, (ast.In, ast.NotIn)):
            found = self.member(left, right)
            return flip(found) if isinstance(operator, ast.NotIn) else found
        return self.comparison(left, operator, right)

    def member(self, needle, hay) -> frozenset:
        """
        Args:
            needle: What is looked for.
            hay: Where it is looked for.

        Returns:
            The taint of the containment; no presence tag where a key-like
            literal is looked for in parsed data, which checks a key, or
            where the parsed data is a sequence, whose element is compared.
        """
        looked = self.taint(needle)
        found = contained(looked, self.taint(hay))
        keyed = KEYED in looked and not texts(looked)
        return found - TAGS if STRUCT in found and (keyed or self.sequence(hay)) else found

    def sequence(self, node) -> bool:
        if self.listed is None:
            self.listed = sequences(self.root or [])
        return isinstance(node, SEQUENCE_NODES) or ast.unparse(node) in self.listed

    def index(self) -> Body:
        if self.indexed is None:
            self.indexed = Body(self.root or [])
        return self.indexed

    def sentinel(self, side, empty, operator) -> bool:
        """
        Args:
            side: One side of a comparison.
            empty: The empty literal on its other side.
            operator: The comparison operator.

        Returns:
            True where the test of an `if` whose body only refills it checks
            a name the function sets to None for None, a sentinel whose
            presence tags state which branch set it, not what a text holds.
        """
        if self.fills is None or not none_test(side, empty, operator):
            return False
        if self.reset is None:
            self.reset = sentinels(self.root or [])
        return side.id in self.reset and side.id in self.index().refilled(self.fills)

    def comparison(self, left, operator, right) -> frozenset:
        if empty_literal(right) or empty_literal(left):
            side, empty = (left, right) if empty_literal(right) else (right, left)
            value = self.taint(side)
            if (STRUCT in value and scalar_leaf(side, empty)) or self.sentinel(side, empty, operator):
                return value - TAGS
            return flip(value) if isinstance(operator, (ast.Eq, ast.Is, ast.LtE, ast.Lt)) else value
        negated = isinstance(operator, (ast.NotEq, ast.IsNot))
        found = self.order(left, right, negated or isinstance(operator, (ast.Eq, ast.Is)))
        return flip(found) if negated else found

    def order(self, left, right, equality: bool) -> frozenset:
        """
        Args:
            left: One side of the comparison.
            right: The other side.
            equality: True for == and !=, which state what the text holds.

        Returns:
            The taint of both sides, CROSS where they come from different
            reads or the other side is data of the code, and a presence tag
            for an equality on read text; none for one on parsed data, which
            checks the structure.
        """
        first, second = self.taint(left), self.taint(right)
        found = first | second | ({STRUCT} if self.stringified(left) or self.stringified(right) else EMPTY)
        if STRUCT in found and not equality:
            return found - TAGS | {ORDERED}
        if STRUCT in found or (not equality and (bound(left, first, second) or bound(right, second, first))):
            return found - TAGS
        if not texts(found):
            return found
        return frozenset(found | crossed(first, second) | self.one_sided(((left, first), (right, second)), equality, found))

    def stringified(self, node) -> bool:
        """
        Args:
            node: One side of a comparison.

        Returns:
            True where it turns parsed data into a string, as
            `str(sso.get('flavor') or '').strip()`, so the comparison checks
            that value, not a text.
        """
        return any(isinstance(item, ast.Call) and is_name(item.func, ("str",)) and item.args and self.structured(item) for item in ast.walk(node))

    def structured(self, call) -> bool:
        """
        Args:
            call: A `str(...)` call with an argument.

        Returns:
            True where its first argument holds parsed data, evaluated once
            per outermost taint() while no binding has changed what a name
            holds, as arguments() does, so nested calls are not evaluated
            again by every enclosing comparison.
        """
        key = ("str", id(call))
        cached = self.supplied.get(key)
        if cached is not None and cached[0] == self.bound:
            return cached[1]
        found = STRUCT in self.taint(call.args[0])
        if self.depth:
            self.undo.store(self.supplied, key, (self.bound, found))
        return found

    def one_sided(self, sides, equality: bool, found) -> frozenset:
        """
        Args:
            sides: Each side of a comparison on read text with its taint.
            equality: True for == and !=.
            found: Taint of both sides.

        Returns:
            Nothing where both sides are read text, else OTHER where the
            other side is data of the code, and a presence tag for an
            equality without one.
        """
        (left, first), (right, second) = sides
        if texts(first) and texts(second):
            return EMPTY
        code = OTHER if self.code_data(right if texts(first) else left) else EMPTY
        return code | (frozenset({PRESENT}) if equality and not found & TAGS else EMPTY)

    def code_data(self, node) -> bool:
        return any(
            isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name) and self.program.foreign(self.scope.module, item.value.id)
            for item in ast.walk(node)
        )

    def comprehension(self, node, elements) -> frozenset:
        mark, bound = len(self.undo.log), self.bound
        labels, tags = set(), EMPTY
        for generator in node.generators:
            labels |= self.taint(generator.iter) - TAGS
            self.iterate(generator.target, generator.iter)
            for condition in generator.ifs:
                found = self.taint(condition)
                labels |= found - TAGS - ORIGINS
                tags = found & TAGS or tags
        found = self.union(elements)
        self.undo.back(mark)
        self.bound = bound
        self.memo.clear()
        return frozenset(labels | found | tags)

    def expr_ListComp(self, node):
        return self.comprehension(node, [node.elt])

    expr_SetComp = expr_ListComp
    expr_GeneratorExp = expr_ListComp

    def expr_DictComp(self, node):
        return self.comprehension(node, [node.key, node.value])

    def expr_Call(self, node):
        if isinstance(node.func, ast.Name) and node.func.id in self.local:
            return self.local_call(node)
        target = self.program.resolve(self, node)
        if target is not None:
            return self.program.invoke(self, node, target, False)
        return self.builtin(node)

    def local_call(self, node) -> frozenset:
        inner = self.local[node.func.id]
        self.checks += inner.checks
        return inner.ret | self.arguments(node)
