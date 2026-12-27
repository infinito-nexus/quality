import gc

from quality.adapters.pymodules import Index
from quality.adapters.textpresence import Tests
from tests.unit.linear.test_taint_linear import PATH, numbered
from tests.unit.support import Files
from tests.unit.test_shell_linear import lines_run

SIZE = 40


def kept(text: str) -> int:
    """
    Args:
        text: Source of a test module.

    Returns:
        How many entries the summaries of its functions hold once it is
        judged, those of an object that several summaries share once.
    """
    program = Tests(Index(Files({PATH: text})))
    program.flagged(PATH)
    found, waiting, entries = set(), [program.summaries], 0
    while waiting:
        held = waiting.pop()
        if id(held) not in found and not isinstance(held, type):
            found.add(id(held))
            below = gc.get_referents(held)
            entries += len(below)
            waiting += below
    return entries


def shared(helpers: int) -> str:
    return numbered(helpers, "def helper#():\n    pass\n") + "def shared():\n" + numbered(helpers, "    helper#()\n")


def called_by_many(callers: int, helpers: int) -> str:
    return shared(helpers) + numbered(callers, "def caller#():\n    shared()\n") + "def test_a():\n" + numbered(callers, "    caller#()\n")


def called_again(times: int, helpers: int) -> str:
    """
    Args:
        times: How often a function calls another one.
        helpers: How many functions that one goes through.

    Returns:
        A test module that reads the first one twice, first where the calls
        go too deep to follow it to its end.
    """
    outer = "".join(f"def outer{depth}():\n    {called}()\n" for depth, called in enumerate(("again", "outer0", "outer1", "outer2")))
    again = "def between():\n    shared()\ndef again():\n" + "    between()\n" * times
    return shared(helpers) + again + outer + "def test_a():\n    outer3()\n    again()\n"


def test_twice_the_callers_and_helpers_keep_at_most_twice_the_entries():
    assert kept(called_by_many(2 * SIZE, 2 * SIZE)) <= 2 * kept(called_by_many(SIZE, SIZE))


def test_a_caller_keeps_as_much_whatever_number_of_helpers_the_function_it_calls_has():
    few, many = (kept(called_by_many(2 * SIZE, helpers)) - kept(called_by_many(SIZE, helpers)) for helpers in (SIZE, 4 * SIZE))
    assert few == many


def test_a_function_that_calls_another_one_often_asks_it_once_what_it_goes_through():
    few, many = (lines_run(lambda: Tests(Index(Files({PATH: called_again(size, size)}))).flagged(PATH)) for size in (SIZE, 4 * SIZE))
    assert many < 6 * few
