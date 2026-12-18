import ast
from types import SimpleNamespace

import pytest

from quality.adapters.pychecks import Analyzer
from quality.adapters.pytaint import OTHER

MARK = "marker"


class Program:
    def resolve(self, _analyzer, _node):
        return None


class Counting(Analyzer):
    names = 0

    def expr_Name(self, node):
        Counting.names += 1
        return super().expr_Name(node)


def analyzer(env: dict) -> Counting:
    module = SimpleNamespace(test=True, imports={}, path="m.py")
    return Counting(Program(), SimpleNamespace(module=module), env, {})


def chain(depth: int) -> ast.expr:
    return ast.parse("x" + ".post()" * depth, mode="eval").body


def test_a_request_chain_evaluates_its_receiver_once():
    Counting.names = 0
    found = analyzer({"x": frozenset({MARK})}).taint(chain(14))
    assert found == OTHER
    assert Counting.names == 1


def test_nested_arguments_evaluate_each_name_once():
    node = ast.parse("decode(decode(decode(decode(decode(decode(decode(decode(decode(decode(x))))))))))", mode="eval").body
    Counting.names = 0
    found = analyzer({"x": frozenset({MARK})}).taint(node)
    assert found == frozenset({MARK})
    assert Counting.names == 1


def test_a_binding_between_two_evaluations_is_seen():
    tool = analyzer({"x": frozenset()})
    name = ast.parse("x", mode="eval").body
    assert tool.taint(name) == frozenset()
    tool.bind(ast.Name(id="x"), frozenset({MARK}))
    assert tool.taint(name) == frozenset({MARK})


@pytest.mark.parametrize("depth", [6, 14])
def test_a_sibling_comprehension_does_not_make_nested_arguments_evaluate_twice(depth):
    source = "x"
    for _ in range(depth):
        source = f"loads({source}, [i for i in y])"
    Counting.names = 0
    analyzer({"x": frozenset(), "y": frozenset()}).taint(ast.parse(source, mode="eval").body)
    assert Counting.names <= 4 * depth + 4


@pytest.mark.parametrize(
    "source",
    [
        "{'ignored': isinstance((x := data), str), **dict(text=x)}",
        "[isinstance((x := data), str), *list(x)]",
    ],
    ids=["dict unpacking", "list unpacking"],
)
def test_an_unpacked_call_sees_a_name_a_walrus_binds_before_it(source):
    found = analyzer({"x": frozenset(), "data": frozenset({MARK}), "str": frozenset()}).taint(ast.parse(source, mode="eval").body)
    assert MARK in found


@pytest.mark.parametrize("depth", [6, 14])
def test_nested_str_calls_between_comprehensions_evaluate_each_name_a_bounded_number_of_times(depth):
    source = "x"
    for _ in range(depth):
        source = f"((str({source}) + [i for i in y]) == str([j for j in y]))"
    Counting.names = 0
    analyzer({"x": frozenset(), "y": frozenset()}).taint(ast.parse(source, mode="eval").body)
    assert Counting.names <= 8 * depth + 8
