import ast
from types import SimpleNamespace

from quality.adapters import pybookkeeping
from quality.adapters.pybookkeeping import skip_steps
from quality.adapters.pychecks import Analyzer
from quality.adapters.pylabels import PRESENT, TAGS

CURSOR = (
    "def scan(lines):\n"
    "    index = 0\n"
    "    start = {before}\n"
    "    while index < len(lines):\n"
    "        if not lines[index]:\n"
    "            index += 1\n"
    "            continue\n"
    "        index += 1\n"
    "    return {after}\n"
)
NEXT_ROUND = (
    "def scan(groups):\n"
    "    index = 0\n"
    "    for lines in groups:\n"
    "        start = index\n"
    "        index = 0\n"
    "        while index < len(lines):\n"
    "            if not lines[index]:\n"
    "                index += 1\n"
    "                continue\n"
    "            index += 1\n"
    "    return start\n"
)
NESTED = (
    "def scan(lines):\n"
    "    index = 0\n"
    "    while index < len(lines):\n"
    "        if lines[index]:\n"
    "            if not lines[index].strip():\n"
    "                index += 1\n"
    "                continue\n"
    "            index += 1\n"
    "            continue\n"
    "        index += 1\n"
    "    return 0\n"
)


def body(source: str) -> list:
    return ast.parse(source).body[0].body


def test_a_cursor_read_above_its_while_keeps_its_skip_step():
    unread = len(skip_steps(body(CURSOR.format(before="0", after="start"))))
    assert unread
    assert len(skip_steps(body(CURSOR.format(before="index", after="start")))) == unread
    assert skip_steps(body(CURSOR.format(before="0", after="index"))) == frozenset()


def test_a_cursor_read_by_the_next_round_of_an_outer_loop_loses_its_skip_step():
    assert skip_steps(body(NEXT_ROUND)) == frozenset()
    assert skip_steps(body(NEXT_ROUND.replace("start = index", "start = 0")))


def test_a_skip_step_after_an_exiting_if_drops_the_tag_of_its_own_if():
    statements = body(NESTED)
    analyzer = Analyzer(None, None, {}, {})
    analyzer.root = statements
    outer = statements[1].body[0]
    step = outer.body[1]
    for condition, enclosing in ((frozenset(), True), (frozenset({PRESENT}), True), (frozenset(), False)):
        analyzer.conds.push(condition, enclosing)
    around = list(analyzer.conds.stack)
    analyzer.stmt_AugAssign(step)
    assert analyzer.env["index"] & TAGS == frozenset()
    assert analyzer.conds.stack == around
    analyzer.conds.stack.pop()
    analyzer.stmt_AugAssign(step)
    assert analyzer.env["index"] & TAGS == frozenset()
    analyzer.stmt_AugAssign(statements[1].body[1])
    assert PRESENT in analyzer.env["index"]


class Walked:
    visited = 0

    def __getattr__(self, name):
        return getattr(ast, name)

    def walk(self, node):
        for item in ast.walk(node):
            Walked.visited += 1
            yield item

    def iter_child_nodes(self, node):
        for item in ast.iter_child_nodes(node):
            Walked.visited += 1
            yield item


def walked_by(monkeypatch, run) -> int:
    monkeypatch.setattr(pybookkeeping, "ast", Walked())
    Walked.visited = 0
    run()
    return Walked.visited


def analyzer_over(statements: list) -> Analyzer:
    module = SimpleNamespace(test=True, imports={}, path="m.py")
    tool = Analyzer(SimpleNamespace(resolve=lambda *_: None), SimpleNamespace(module=module), {}, {})
    tool.root = statements
    return tool


def test_many_while_loops_cost_the_body_size_once(monkeypatch):
    loops = 150
    source = "def test_x():\n    i = 0\n    n = 10\n" + "    while i < n:\n        a[i]\n" * loops + "    i += 1\n"
    statements = body(source)
    size = sum(1 for statement in statements for _ in ast.walk(statement))
    tool = analyzer_over(statements)
    assert walked_by(monkeypatch, lambda: tool.skip_step(statements[-1])) <= 10 * size


def test_many_sentinel_ifs_cost_the_body_size_once(monkeypatch):
    checks = 150
    source = "def f():\n    end = None\n" + "    if end is None:\n        end = 1\n" * checks
    statements = body(source)
    size = sum(1 for statement in statements for _ in ast.walk(statement))
    tool = analyzer_over(statements)
    assert walked_by(monkeypatch, lambda: tool.block(statements)) <= 10 * size
