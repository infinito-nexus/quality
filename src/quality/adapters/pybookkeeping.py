import ast
from collections import Counter
from functools import cached_property, partial

from quality.adapters.pylabels import is_name

LOOPS = (ast.While, ast.For, ast.AsyncFor)


def sentinels(statements: list) -> frozenset:
    """
    Args:
        statements: A function body.

    Returns:
        The names it sets to None, as `end = None` before the branches
        that may set it, so `end is None` asks whether a branch ran.
    """
    return frozenset(name for statement in statements for node in ast.walk(statement) for name in reset_names(node))


def reset_names(node) -> list:
    """
    Args:
        node: Any node of a function body.

    Returns:
        The plain names it assigns None to, none where it is no such
        assignment.
    """
    if not isinstance(node, (ast.Assign, ast.AnnAssign)) or not isinstance(node.value, ast.Constant) or node.value.value is not None:
        return []
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    return [target.id for target in targets if isinstance(target, ast.Name)]


def none_test(side, empty, operator) -> bool:
    """
    Args:
        side: One side of a comparison.
        empty: The empty literal on its other side.
        operator: The comparison operator.

    Returns:
        True for `side is None` or `side is not None` on a plain name.
    """
    identity = isinstance(operator, (ast.Is, ast.IsNot))
    return identity and isinstance(side, ast.Name) and isinstance(empty, ast.Constant) and empty.value is None


def none_compare(node, name: str) -> bool:
    """
    Args:
        node: Any node.
        name: A plain name.

    Returns:
        True for exactly `name is None` or `name is not None`.
    """
    if not isinstance(node, ast.Compare) or len(node.ops) != 1:
        return False
    return is_name(node.left, (name,)) and none_test(node.left, node.comparators[0], node.ops[0])


def counted(node) -> bool:
    """
    Args:
        node: An augmented assignment.

    Returns:
        True where it steps a number by a literal integer, as `index += 1`
        does.
    """
    step = node.value
    integer = isinstance(step, ast.Constant) and isinstance(step.value, int) and not isinstance(step.value, bool)
    return isinstance(node.op, (ast.Add, ast.Sub)) and integer


def loads(statements: list) -> list:
    """
    Args:
        statements: A function body or a part of one.

    Returns:
        Every plain name it reads.
    """
    return [node for statement in statements for node in ast.walk(statement) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)]


def names_in(node) -> set:
    return {item.id for item in ast.walk(node) if isinstance(item, ast.Name)}


def skip_steps(statements: list) -> frozenset:
    """
    Args:
        statements: A function body.

    Returns:
        The ids of the integer steps of a `while` loop's cursor standing
        directly in the body of an `if` that ends in `continue`, as
        `index += 1` before it, which skip past a line whatever it holds.
        A cursor is a name the loop's test reads, its body indexes with,
        as `lines[index]`, and nothing after the loop reads.
    """
    return Body(statements).steps


class Body:
    """
    Args:
        statements: A function body. Every whole-body fact is computed once,
            on first use, and answers each loop and each sentinel `if` of the
            body from that.
    """

    def __init__(self, statements: list):
        self.statements = statements
        self.enclosing = {}
        self.inside = {}
        self.inner = {}

    @cached_property
    def loads(self) -> list:
        return loads(self.statements)

    @cached_property
    def last(self) -> dict:
        return last_lines(self.loads)

    @cached_property
    def parents(self) -> dict:
        return parent_map(self.statements)

    @cached_property
    def unguarded(self) -> dict:
        return self.last_where(guarded)

    @cached_property
    def unmessaged(self) -> dict:
        return self.last_where(messaged)

    def last_where(self, test) -> dict:
        return last_lines(node for node in self.loads if not test(self.parents, node))

    @cached_property
    def nest(self) -> dict:
        found, pending = {}, [(statement, ()) for statement in self.statements]
        while pending:
            node, held = pending.pop()
            if isinstance(node, LOOPS):
                found[id(node)] = held
                held = (*held, node)
            pending.extend((child, held) for child in ast.iter_child_nodes(node))
        return found

    @cached_property
    def steps(self) -> frozenset:
        return frozenset(id(item) for loop in loops(self.statements) for item in cursor_steps(loop, partial(self.read_beyond, loop)))

    def read_beyond(self, loop, name: str) -> bool:
        """
        Args:
            loop: A `while` loop in the body.
            name: A plain name.

        Returns:
            True where the body reads the name below the loop's body, its
            `else` included, or anywhere in a loop around it, whose next
            round reads it after this loop ran; a read above it cannot see a
            step.
        """
        if read_below(self.last, name, loop.body[-1].end_lineno):
            return True
        own = self.counts(self.inner, id(loop), [loop.test, *loop.body])[name]
        return any(self.counts(self.inside, id(outer), [outer])[name] > own for outer in self.nest[id(loop)])

    def counts(self, cache: dict, key: int, parts: list) -> Counter:
        if key not in cache:
            cache[key] = Counter(node.id for part in parts for node in loads([part]))
        return cache[key]

    def read_after(self, line: int, names: set) -> set:
        """
        Args:
            line: The last line of a block in the body.
            names: Names to look for.

        Returns:
            Those of them the body reads below that line.
        """
        return {name for name in names if read_below(self.last, name, line)}


def last_lines(nodes) -> dict:
    """
    Args:
        nodes: Name loads.

    Returns:
        Per name the last line that reads it.
    """
    return {node.id: node.lineno for node in sorted(nodes, key=lambda node: node.lineno)}


def read_below(last: dict, name: str, line: int) -> bool:
    return name in last and last[name] > line


def loops(statements: list) -> list:
    """
    Args:
        statements: A function body.

    Returns:
        Every `while` loop in it, nested ones included.
    """
    return [node for statement in statements for node in ast.walk(statement) if isinstance(node, ast.While)]


def cursors(loop, outside) -> tuple:
    """
    Args:
        loop: A `while` loop.
        outside: Tells whether a name is read after the loop, see
            Body.read_beyond().

    Returns:
        The names its test reads and its body indexes with, as `index` in
        `lines[index]`, that nothing outside reads.
    """
    indexes = {node.slice.id for node in ast.walk(loop) if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Name)}
    return tuple(name for name in names_in(loop.test) & indexes if not outside(name))


def skip_bodies(loop) -> list:
    """
    Args:
        loop: A `while` loop.

    Returns:
        The bodies of its own `if`s that end in `continue`, those of a
        nested `while` left to that loop.
    """
    return [node.body for node in own_nodes(loop.body) if isinstance(node, ast.If) and isinstance(node.body[-1], ast.Continue)]


def cursor_steps(loop, outside) -> list:
    """
    Args:
        loop: A `while` loop.
        outside: Tells whether a name is read after the loop, see
            Body.read_beyond().

    Returns:
        The integer steps of its cursors standing directly in the body of
        an `if` in the loop that ends in `continue`.
    """
    names = cursors(loop, outside)
    return [item for body in skip_bodies(loop) for item in body if stepped(item, names)]


def stepped(node, names: tuple) -> bool:
    return isinstance(node, ast.AugAssign) and counted(node) and is_name(node.target, names)


def own_nodes(statements: list) -> list:
    """
    Args:
        statements: A loop body.

    Returns:
        Its nodes, without those of a nested loop, whose `continue` is its
        own.
    """
    found, pending = [], [statement for statement in statements if not isinstance(statement, LOOPS)]
    while pending:
        node = pending.pop()
        found.append(node)
        pending.extend(child for child in ast.iter_child_nodes(node) if not isinstance(child, LOOPS))
    return found


def refills(body: list, name: str, index: Body) -> bool:
    """
    Args:
        body: Body of an `if`.
        name: A sentinel its test checks for None.
        index: The function body holding the `if`.

    Returns:
        True where the body, through nested `if`s, fills the sentinel and
        otherwise only fresh helpers a nested `if` test reads and nothing
        below reads, and below the body the sentinel is read only against
        None and its labels only in message f-strings, so the test only
        decides whether a later alternative may fill it.
    """
    nodes = [node for statement in body for node in ast.walk(statement) if isinstance(node, ast.stmt)]
    if not all(isinstance(node, (ast.Assign, ast.If, ast.Pass)) for node in nodes):
        return False
    line = body[-1].end_lineno
    filled = [node for node in nodes if isinstance(node, ast.Assign)]
    if not assigns_only(filled, name, tested_names(nodes) - index.read_after(line, tested_names(nodes))):
        return False
    return quiet_below(index, line, name, labels_of(filled, name))


def tested_names(nodes: list) -> set:
    return {item for node in nodes if isinstance(node, ast.If) for item in names_in(node.test)}


def assigns_only(filled: list, name: str, tested: set) -> bool:
    """
    Args:
        filled: The assignments of a refill body.
        name: The sentinel.
        tested: Helper names a nested `if` test reads and nothing below.

    Returns:
        True where one of them fills the sentinel and each fills it or a
        fresh helper.
    """
    refilled = any(fills(node, name) for node in filled)
    return refilled and all(fills(node, name) or helps(node, tested) for node in filled)


def labels_of(filled: list, name: str) -> set:
    return {item.id for node in filled for target in node.targets if isinstance(target, ast.Tuple) for item in target.elts if not is_name(item, (name,))}


def quiet_below(index: Body, line: int, name: str, labels: set) -> bool:
    """
    Args:
        index: The function body.
        line: The last line of a refill body in it.
        name: The sentinel.
        labels: Names the refill packs beside it.

    Returns:
        True where below that line the sentinel is read only in a None
        test or as the value `(x if x is not None else y) + 1` picks for
        arithmetic, and each label only inside a message f-string passed
        to a call, as `found.append(f"{rel}: {shape}")`, so neither decides
        a finding.
    """
    return not read_below(index.unguarded, name, line) and not any(read_below(index.unmessaged, label, line) for label in labels)


def parent_map(statements: list) -> dict:
    return {id(child): node for statement in statements for node in ast.walk(statement) for child in ast.iter_child_nodes(node)}


def guarded(parents: dict, node) -> bool:
    parent = parents.get(id(node))
    if isinstance(parent, ast.Compare):
        return parent.left is node and none_compare(parent, node.id)
    if isinstance(parent, ast.IfExp) and node in (parent.body, parent.orelse):
        return none_compare(parent.test, node.id) and isinstance(parents.get(id(parent)), ast.BinOp)
    return False


def messaged(parents: dict, node) -> bool:
    value = parents.get(id(node))
    text = parents.get(id(value))
    worded = isinstance(value, ast.FormattedValue) and isinstance(text, ast.JoinedStr) and any(isinstance(part, ast.Constant) for part in text.values)
    return worded and isinstance(parents.get(id(text)), ast.Call)


def fills(node, name: str) -> bool:
    """
    Args:
        node: An assignment.
        name: A plain name.

    Returns:
        True where every target is that name, or a tuple holding it whose
        other names take a text label, as `end, shape = index, "-c"` does.
    """
    return all(is_name(target, (name,)) or packs(target, node.value, name) for target in node.targets)


def helps(node, tested: set) -> bool:
    """
    Args:
        node: An assignment.
        tested: Names a nested `if` test reads.

    Returns:
        True where every target is one of those names and the value reads
        none of them, as `close` before `if close is not None` is.
    """
    names = tuple(target.id for target in node.targets if is_name(target, tuple(tested)))
    fresh = not any(is_name(item, names) for item in ast.walk(node.value))
    return len(names) == len(node.targets) and fresh


def packs(target, value, name: str) -> bool:
    if not isinstance(target, ast.Tuple) or not isinstance(value, ast.Tuple) or len(target.elts) != len(value.elts):
        return False
    pairs = list(zip(target.elts, value.elts))
    return any(is_name(item, (name,)) for item, _ in pairs) and all(packed(item, given, name) for item, given in pairs)


def packed(item, given, name: str) -> bool:
    return is_name(item, (name,)) or (isinstance(item, ast.Name) and label(given))


def label(node) -> bool:
    return isinstance(node, ast.JoinedStr) or (isinstance(node, ast.Constant) and isinstance(node.value, str))
