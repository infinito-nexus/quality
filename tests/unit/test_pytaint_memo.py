import ast
from types import SimpleNamespace

from quality.adapters.pychecks import Analyzer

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
    return ast.parse("x" + ".a()" * depth, mode="eval").body


def test_a_receiver_chain_evaluates_each_name_once():
    Counting.names = 0
    found = analyzer({"x": frozenset({MARK})}).taint(chain(14))
    assert found == frozenset({MARK})
    assert Counting.names == 1


def test_nested_arguments_evaluate_each_name_once():
    node = ast.parse("decode(decode(decode(decode(decode(decode(decode(decode(decode(decode(x))))))))))", mode="eval").body
    Counting.names = 0
    analyzer({"x": frozenset({MARK})}).taint(node)
    assert Counting.names == 1


def test_a_binding_between_two_evaluations_is_seen():
    tool = analyzer({"x": frozenset()})
    name = ast.parse("x", mode="eval").body
    assert tool.taint(name) == frozenset()
    tool.bind(ast.Name(id="x"), frozenset({MARK}))
    assert tool.taint(name) == frozenset({MARK})
