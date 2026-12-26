from itertools import permutations

import pytest

from quality.adapters.pymodules import Index
from quality.adapters.textpresence import Tests
from tests.unit.support import Files, flagged_by

PATH = "tests/test_lint.py"
HEAD = "from pathlib import Path\n\nROOT = Path(__file__).parent\n\n\n"
TARGET = "def test_target():\n    value = {call}\n    assert 'hello' in (ROOT / 'out.txt').read_text()\n"


def chain(first, last):
    return "".join(f"def f{number}():\n    return f{number + 1}()\n\n\n" for number in range(first, last))


HELPERS = f"""{HEAD}{chain(1, 7)}def f7():
    return (ROOT / 'main.yml').read_text()


def even(count):
    if count:
        return odd(count - 1)
    return (ROOT / 'main.yml').read_text()


def odd(count):
    if count:
        return even(count - 1)
    return ''
"""
CALLS = {"tests/test_far.py": "f1()", "tests/test_near.py": "f5()", "tests/test_even.py": "even(2)", "tests/test_odd.py": "odd(3)"}


@pytest.mark.parametrize("order", list(permutations(CALLS)))
def test_the_order_of_the_files_changes_no_finding(order):
    files = {path: f"from tests.helpers import {call.partition('(')[0]}\n\n\ndef test_it():\n    assert 'state: present' in {call}\n" for path, call in CALLS.items()}
    program = Tests(Index(Files({**files, "tests/__init__.py": "", "tests/helpers.py": HELPERS})))
    assert {path: program.flagged(path) for path in order} == {**dict.fromkeys(CALLS, [4]), "tests/test_far.py": []}


READ = "    return (ROOT / 'main.yml').read_text()\n\n\n"
MUTUAL = {
    "a constant a helper builds": (f"def load():\n{READ}TEXT = load()\n", ["load()", "TEXT"]),
    "a constant read before its line": (
        f"def load():\n{READ}def late():\n    return TEXT\n\n\nFIRST = late()\nTEXT = load()\n",
        ["FIRST", "late()"],
    ),
    "helpers that check each other": (
        "def f0(x):\n    if x:\n        return f1(x)\n    return ''\n\n\n"
        "def f1(x):\n    assert 'q' in f3(1)\n    return x\n\n\n"
        f"def f2(x):\n    return f3(1)\n\n\ndef f3(x):\n    y = f1(1)\n{READ}",
        ["f0(1)", "f2(1)"],
    ),
}


@pytest.mark.parametrize(("helpers", "calls"), MUTUAL.values(), ids=MUTUAL)
def test_a_file_is_judged_as_if_it_were_the_only_one(helpers, calls):
    files = {
        f"tests/test_{number}.py": f"from tests.helpers import {call.partition('(')[0]}\n\n\ndef test_it():\n    assert 'x' in {call}\n"
        for number, call in enumerate(calls)
    }
    index = Index(Files({**files, "tests/__init__.py": "", "tests/helpers.py": HEAD + helpers}))
    alone = {path: Tests(index).flagged(path) for path in files}
    for order in permutations(files):
        program = Tests(index)
        assert {path: program.flagged(path) for path in order} == alone


@pytest.mark.parametrize("work", ["(ROOT / 'out.txt').write_text('hello')", "pass"])
@pytest.mark.parametrize("warm", ["", "def test_warm():\n    f6()\n    assert True\n\n\n"])
def test_what_lies_past_the_depth_bound_stays_unknown_when_another_test_reaches_it(work, warm):
    before = f"{HEAD}{chain(1, 6)}def f6():\n    {work}\n    return 1\n\n\n{warm}"
    text = before + TARGET.format(call="f1()")
    assert flagged_by(Tests, PATH, {PATH: text}) == [before.count("\n") + 1]


def test_a_cut_cached_while_its_writing_caller_was_open_is_analysed_again():
    text = (
        HEAD
        + "def f1():\n    (ROOT / 'out.txt').write_text('hello')\n    return f2()\n\n\n"
        + "def f2():\n    value = f1()\n    return f3()\n\n\n"
        + chain(3, 7)
        + "def f7():\n    return 1\n\n\n"
        + "def g():\n    return f2()\n\n\n"
        + "def test_seed():\n    value = f1()\n    assert value\n\n\n"
        + TARGET.format(call="g()")
    )
    assert flagged_by(Tests, PATH, {PATH: text}) == []


@pytest.mark.parametrize("work", ["(ROOT / 'out.txt').write_text('hello')", "pass"])
def test_what_lies_past_the_depth_bound_behind_a_cycle_stays_unknown(work):
    text = (
        HEAD
        + "def f1():\n    return f2()\n\n\n"
        + "def f2():\n    value = f1()\n    return f3()\n\n\n"
        + chain(3, 6)
        + f"def f6():\n    {work}\n    return 1\n\n\n"
        + "def test_seed():\n    value = f1()\n    assert value\n\n\n"
        + "def test_warm():\n    f6()\n    assert value\n\n\n"
        + TARGET.format(call="f1()")
    )
    assert flagged_by(Tests, PATH, {PATH: text}) == [42]


@pytest.mark.parametrize(("second", "flagged"), [("MANUAL.md", []), ("README.md", [20])])
def test_two_fixtures_hold_one_text_only_where_they_read_the_same(second, flagged):
    given = "@pytest.fixture\ndef {name}():\n    return load('{file}')\n\n\n"
    text = (
        HEAD
        + "def load(name):\n    return (ROOT / name).read_text()\n\n\n"
        + given.format(name="readme", file="README.md")
        + given.format(name="manual", file=second)
        + "def test_same(readme, manual):\n    assert readme.count('## Step') == manual.count('## Step')\n"
    )
    assert flagged_by(Tests, PATH, {PATH: text}) == flagged


@pytest.mark.parametrize(("read", "flagged"), [("(ROOT / 'a.txt').read_text()", [10]), ("str(1)", [])])
def test_a_module_name_bound_after_a_comprehension_stays_known(read, flagged):
    text = f"{HEAD.rstrip()}\nPARTS = [part for part in (1, 2)]\nTEXT = {read}\nSAME = TEXT\n\n\n\ndef test_a():\n    assert 'a' in SAME\n"
    assert flagged_by(Tests, PATH, {PATH: text}) == flagged


def test_classes_that_set_each_other_up_stay_within_the_work_a_file_may_take():
    count = 9
    calls = ["".join(f"        self.a{other} = C{other}.m()\n" for other in range(count) if other != number) for number in range(count)]
    classes = "".join(f"class C{number}:\n    def setUp(self):\n{body}\n    def m(self):\n        return 1\n\n\n" for number, body in enumerate(calls))
    assert flagged_by(Tests, PATH, {PATH: HEAD + classes + TARGET.format(call="C0.m()")}) == [(HEAD + classes).count("\n") + 1]
