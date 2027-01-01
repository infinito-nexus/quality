import contextlib
import sys

import pytest

from quality.adapters.pymodules import Index
from quality.adapters.pyrings import Rings
from quality.adapters.textpresence import Tests
from tests.unit.support import Files
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

RING = 50
ROUNDS = 4
READ = "(Path(__file__).parent / 'm.yml').read_text()"
ONE, TWO = "tests/test_one.py", "tests/test_two.py"


class Counted(Tests):
    """
    Attributes:
        worked_out: How often the constants of a module or the attributes of
            a class were worked out.
    """

    def __init__(self, index: Index):
        super().__init__(index)
        self.worked_out = 0

    def assigned(self, module) -> dict:
        self.worked_out += 1
        return super().assigned(module)

    def collect_attrs(self, module, cls) -> dict:
        self.worked_out += 1
        return super().collect_attrs(module, cls)


def in_both_orders(files: dict) -> list:
    found = []
    for order in (list(files), list(reversed(files))):
        program = Tests(Index(Files(files)))
        found.append({path: program.flagged(path) for path in order})
    return found


def asserting(name: str) -> str:
    return f"\n\ndef test_it():\n    assert 'x' in {name}\n"


def test_constants_two_modules_take_from_each_other_are_judged_alike_in_both_orders():
    files = {
        ONE: f"from pathlib import Path\n\nfrom tests.test_two import B\n\nA = {READ}\nC = B\n{asserting('C')}",
        TWO: f"from tests.test_one import A\n\nB = A\n{asserting('B')}",
    }
    assert in_both_orders(files) == [{ONE: [9], TWO: [6]}] * 2


def test_a_set_up_that_calls_a_derived_class_is_judged_alike_in_both_orders():
    base = f"class TestBase(unittest.TestCase):\n    def setUp(self):\n        self.text = {READ}\n        self.shown = TestDerived.show(self)\n\n    def test_shown(self):\n        assert 'x' in self.shown\n"
    derived = "class TestDerived(TestBase):\n    def show(self):\n        return self.text\n\n    def test_text(self):\n        assert 'x' in self.text\n"
    files = {
        ONE: f"import unittest\nfrom pathlib import Path\n\nfrom tests.test_two import TestDerived\n\n\n{base}",
        TWO: f"from tests.test_one import TestBase\n\n\n{derived}",
    }
    assert in_both_orders(files) == [{ONE: [12], TWO: [8]}] * 2


def test_support_methods_that_call_each_other_are_judged_alike_in_both_orders():
    view = "from pathlib import Path\n\nimport ka\nimport kb\n\nVIEW = (Path(__file__).parent / 'view.js').read_text()\n\n\n"
    files = {
        ONE: f"{view}def test_it():\n    assert 'x' in ka.A.go(None, VIEW)\n",
        TWO: f"{view}def test_it():\n    assert 'x' in kb.B.go(None, VIEW)\n",
        "tests/ka.py": "import subprocess\n\nimport kb\n\n\nclass A:\n    def go(self, x):\n        kb.B.go(self, x)\n        subprocess.run(['true'])\n        return x\n",
        "tests/kb.py": "import ka\n\n\nclass B:\n    def go(self, x):\n        return ka.A.go(self, x)\n",
    }
    assert in_both_orders(files) == [dict.fromkeys(files, [])] * 2


def test_a_value_that_takes_itself_back_is_judged_alike_in_both_orders():
    files = {
        ONE: f"from pathlib import Path\n\nfrom tests.test_two import SAME\n\nA = {READ}\nB = A + SAME\n\n\ndef test_it():\n    assert B\n",
        TWO: "from tests.test_one import A, B\n\nSAME = A == B\n\n\ndef test_it():\n    assert SAME\n",
    }
    first, second = in_both_orders(files)
    assert first == second


def test_a_module_that_binds_an_imported_name_again_still_reads_the_imported_value():
    files = {
        ONE: f"from tests.test_two import TEXT\n\nX = 'a'\nTEXT = TEXT.strip()\n{asserting('TEXT')}",
        TWO: f"from pathlib import Path\n\nfrom tests.test_one import X\n\nY = X\nTEXT = {READ}\n{asserting('TEXT')}",
    }
    assert in_both_orders(files) == [{ONE: [7], TWO: [9]}] * 2


@pytest.mark.parametrize("step", (1, RING - 1))
def test_a_ring_of_modules_is_judged_whole_and_in_linear_time(step):
    paths = [f"tests/test_{number}.py" for number in range(RING)]
    files = {}
    for number, path in enumerate(paths):
        after = (number + step) % RING
        value = f"A_{after}" if number else READ
        files[path] = f"from pathlib import Path\n\nfrom tests.test_{after} import A_{after}\n\nA_{number} = {value}\nSEEN = A_{after}\n{asserting('SEEN')}"
    program = Counted(Index(Files(files)))
    assert {path: program.flagged(path) for path in paths} == dict.fromkeys(paths, [9])
    assert program.worked_out <= ROUNDS * RING


def test_modules_that_take_values_from_both_neighbours_are_judged_in_linear_time():
    paths = [f"tests/test_{number}.py" for number in range(RING)]
    files = {}
    for number, path in enumerate(paths):
        after, before = (number + 1) % RING, (number - 1) % RING
        value = f"A_{before}" if number else READ
        files[path] = f"from pathlib import Path\n\nfrom tests.test_{after} import B_{after}\nfrom tests.test_{before} import A_{before}\n\nB_{number} = B_{after}\nA_{number} = {value}\n{asserting(f'A_{number}')}"
    program = Counted(Index(Files(files)))
    assert {path: program.flagged(path) for path in paths} == dict.fromkeys(paths, [10])
    assert program.worked_out <= ROUNDS * RING


def test_a_ring_of_classes_is_judged_whole_and_in_linear_time():
    text = "from pathlib import Path\n"
    for number in range(RING):
        after = f"Test{(number + 1) % RING}"
        value = f"{after}.give(self)" if number else READ
        text += f"\n\nclass Test{number}:\n    def setup_method(self):\n        self.text = {value}\n        self.seen = {after}.give(self)\n\n    def give(self):\n        return self.text\n\n    def test_it(self):\n        assert 'x' in self.seen\n"
    program = Counted(Index(Files({ONE: text})))
    assert len(program.flagged(ONE)) == RING
    assert program.worked_out <= ROUNDS * RING + 1


@pytest.mark.parametrize("first", ("one", "two"))
def test_values_that_contradict_each_other_come_to_rest(first):
    rings, held = Rings(), {}

    def value(name: str) -> dict:
        return rings.once(held, name, build[name])

    build = {
        "one": lambda: {"x": frozenset() if value("two").get("x") else frozenset({"read"})},
        "two": lambda: dict(value("one")),
    }
    value(first)
    assert held == dict.fromkeys(("one", "two"), {"x": frozenset({"read"})})


def test_a_file_read_far_below_other_calls_is_read_or_refused_but_never_taken_for_empty():
    index = Index(Files({ONE: "A = 1\n"}))
    found = []

    def below(calls: int) -> None:
        if calls:
            below(calls - 1)
        else:
            found.append(index.module(ONE))

    for calls in range(sys.getrecursionlimit()):
        index.parsed.clear()
        with contextlib.suppress(RecursionError):
            below(calls)
    assert None not in found


def with_helpers(size: int) -> dict:
    """
    Args:
        size: How many small helpers two functions that call each other ask.

    Returns:
        The path of a test file to its source.
    """
    helpers = "".join(f"def help_{number}(x):\n    return x\n\n\n" for number in range(size))
    calls = "".join(f"    help_{number}(x)\n" for number in range(size))
    ring = f"def ask(x):\n    answer(x)\n{calls * 2}    return x\n\n\ndef answer(x):\n    return ask(x)\n"
    return {ONE: f"{helpers}{ring}\n\ndef test_it():\n    ask(1)\n    answer(1)\n    assert 'x' in answer('y')\n"}


def test_kept_answers_of_many_small_helpers_are_asked_in_linear_time():
    assert min(slowdowns(lambda files: Tests(Index(Files(files))).flagged(ONE), 300, with_helpers)) < SLOWDOWN_LIMIT
