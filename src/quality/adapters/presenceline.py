import ast

from quality.adapters.presenceflow import (
    derived_names,
    executed,
    generated_lines,
    patched_lines,
    reads_patched,
)
from quality.adapters.pychecks import POSITIVE, Analyzer, classify
from quality.adapters.pymodules import Module
from quality.adapters.textpresence import Tests, judged, tests

REGEX_ASSERTS = ("assertRegex", "assertRegexpMatches")
REGEX_CALLS = ("search", "match", "fullmatch")
NEGATIVE_ASSERTS = ("assertFalse", "assertIsNone", "assertNotRegex")


def statement_lists(function) -> list:
    """
    Args:
        function: A test function definition.

    Returns:
        Every list of statements nested in it, its own body included.
    """
    found = []
    for node in ast.walk(function):
        for field in ("body", "orelse", "finalbody"):
            block = getattr(node, field, None)
            if isinstance(block, list) and block and isinstance(block[0], ast.stmt):
                found.append(block)
    return found


def contains_test(test):
    """
    Args:
        test: An expression.

    Returns:
        The (needle, haystack) source texts of an `x in y`, else None.
    """
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.In):
        return ast.unparse(test.left), ast.unparse(test.comparators[0])
    return None


def method_call(statement):
    """
    Args:
        statement: One statement.

    Returns:
        Its call where it is an expression statement calling a method, else None.
    """
    value = getattr(statement, "value", None)
    if isinstance(statement, ast.Expr) and isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute):
        return value
    return None


def membership(statement):
    """
    Args:
        statement: One statement.

    Returns:
        The (needle, haystack) source texts of an `assertIn(x, y)`, an
        `assertTrue(x in y)` or an `assert x in y` statement, else None.
    """
    if isinstance(statement, ast.Assert):
        return contains_test(statement.test)
    call = method_call(statement)
    if call is None:
        return None
    if call.func.attr == "assertIn" and len(call.args) >= 2:
        return ast.unparse(call.args[0]), ast.unparse(call.args[1])
    if call.func.attr == "assertTrue" and call.args:
        return contains_test(call.args[0])
    return None


def replaces(node, needle: str, haystack: str) -> bool:
    """
    Returns:
        True where the node calls `haystack.replace(needle, ...)`.
    """
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "replace" and node.args):
        return False
    return ast.unparse(node.func.value) == haystack and ast.unparse(node.args[0]) == needle


def mutated_after(statement, needle: str, haystack: str) -> bool:
    """
    Args:
        statement: The statement right after a membership assertion.
        needle: Source text of the asserted needle.
        haystack: Source text of the asserted haystack.

    Returns:
        True where it calls `haystack.replace(needle, ...)` and uses the
        result; a replace whose result is discarded changes nothing.
    """
    nodes = executed(statement)
    discarded = {id(node.value) for node in nodes if isinstance(node, ast.Expr)}
    return any(replaces(node, needle, haystack) and id(node) not in discarded for node in nodes)


def regex_call(node) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in REGEX_CALLS


def regex_calls(function) -> set:
    return {id(node) for node in ast.walk(function) if regex_call(node)}


def regex_value(node, regexed: set) -> bool:
    return regex_call(node) or (isinstance(node, ast.Name) and node.id in regexed)


def presence_form(statement, regexed: set) -> bool:
    """
    Args:
        statement: One statement.
        regexed: Names assigned from a regex search or match.

    Returns:
        True where it is one of the forms the rule names: a membership
        check, `assertRegex`, or an assertion holding a regex search or
        match.
    """
    if membership(statement) is not None:
        return True
    call = method_call(statement)
    if call is not None and call.func.attr in REGEX_ASSERTS:
        return True
    asserting = isinstance(statement, ast.Assert) or (call is not None and call.func.attr.startswith("assert"))
    return asserting and any(regex_value(node, regexed) for node in ast.walk(statement))


def form_lines(function) -> set:
    """
    Args:
        function: A test function definition.

    Returns:
        The line of each statement in it that presence_form() accepts, a
        name assigned from a regex call counting as that call.
    """
    regexed = derived_names(function, regex_calls(function))
    return {node.lineno for node in ast.walk(function) if isinstance(node, ast.stmt) and presence_form(node, regexed)}


def negative(statement) -> bool:
    """
    Args:
        statement: One statement.

    Returns:
        True where it asserts an absence: `assert not x` other than
        `assert not x is None`, `assert x is None`, `assertFalse`,
        `assertIsNone` or `assertNotRegex`.
    """
    if isinstance(statement, ast.Assert):
        test = statement.test
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            return not is_none(test.operand)
        return is_none(test)
    call = method_call(statement)
    return call is not None and call.func.attr in NEGATIVE_ASSERTS


def is_none(node) -> bool:
    """
    Args:
        node: An expression.

    Returns:
        True where it is a comparison `x is None`.
    """
    return isinstance(node, ast.Compare) and isinstance(node.ops[0], ast.Is) and isinstance(node.comparators[0], ast.Constant) and node.comparators[0].value is None


def negative_lines(function) -> set:
    """
    Args:
        function: A test function definition.

    Returns:
        The line of each statement in it that negative() accepts.
    """
    return {node.lineno for node in ast.walk(function) if isinstance(node, ast.stmt) and negative(node)}


def guards(function) -> set:
    """
    Args:
        function: A test function definition.

    Returns:
        The line of each membership assertion directly followed by a used
        replace of the needle in the same haystack, the precondition guard
        of a mutation control.
    """
    found = set()
    for block in statement_lists(function):
        for current, following in zip(block, block[1:]):
            asserted = membership(current)
            if asserted is not None and mutated_after(following, *asserted):
                found.add(current.lineno)
    return found


class Lines(Analyzer):
    """
    Args:
        setup: The Analyzer constructor arguments, passed through as they are.
    """

    def __init__(self, *setup):
        super().__init__(*setup)
        self.at = 0
        self.lines = []

    def record(self, check) -> None:
        super().record(check)
        self.lines.append((self.at, classify(frozenset(check))))

    def stmt_Assert(self, node):
        self.at = node.lineno
        super().stmt_Assert(node)

    def statement_call(self, call) -> None:
        self.at = call.lineno
        super().statement_call(call)


class Presence(Tests):
    def lines(self, module: Module, cls, function) -> list:
        """
        Returns:
            The line of each positive presence assertion of the test that is
            no precondition guard; nothing for a test the older rule reports
            on its def line, nothing for one whose patch replaces a read, and
            nothing for an assertion on a path the test writes.
        """
        if reads_patched(function) or self.hit(module, cls, function):
            return []
        analyzer = Lines(self, *self.setting(module, cls, function))
        analyzer.block(function.body)
        positive = {line for line, verdict in analyzer.lines if verdict == POSITIVE}
        if not positive:
            return []
        skipped = guards(function) | generated_lines(function) | patched_lines(function) | negative_lines(function)
        return sorted((positive & form_lines(function)) - skipped)

    def flagged(self, path: str) -> list:
        """
        Args:
            path: A test file of the snapshot.

        Returns:
            The line of each presence assertion of its tests.
        """
        module = self.index.module(path)
        if module is None:
            return []
        return [line for cls, function in tests(module) for line in self.lines(module, cls, function)]


presence_assertion = judged(Presence)
