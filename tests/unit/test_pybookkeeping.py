import ast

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
    conditions = [(frozenset(), True), (frozenset({PRESENT}), True), (frozenset(), False)]
    analyzer.conds = list(conditions)
    analyzer.stmt_AugAssign(step)
    assert analyzer.env["index"] & TAGS == frozenset()
    assert analyzer.conds == conditions
    analyzer.conds = conditions[:2]
    analyzer.stmt_AugAssign(step)
    assert analyzer.env["index"] & TAGS == frozenset()
    analyzer.stmt_AugAssign(statements[1].body[1])
    assert PRESENT in analyzer.env["index"]
