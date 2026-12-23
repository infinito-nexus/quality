import pytest

from quality.adapters.textpresence import Tests
from tests.unit.support import flagged_by

PATH = "tests/test_lint.py"
HEAD = "from pathlib import Path\n\nROOT = Path(__file__).parent\n\n\n"
TARGET = "def test_target():\n    value = {call}\n    assert 'hello' in (ROOT / 'out.txt').read_text()\n"


def chain(first, last):
    return "".join(f"def f{number}():\n    return f{number + 1}()\n\n\n" for number in range(first, last))


def test_a_chain_cut_before_its_end_completed_later_is_analysed_again():
    text = (
        HEAD
        + chain(1, 6)
        + "def f6():\n    (ROOT / 'out.txt').write_text('hello')\n    return 1\n\n\n"
        + "def test_seed():\n    value = f1()\n    assert value\n\n\n"
        + "def test_warm():\n    f6()\n    assert True\n\n\n"
        + TARGET.format(call="f1()")
    )
    assert flagged_by(Tests, PATH, {PATH: text}) == []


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


@pytest.mark.parametrize(("work", "flagged"), [("(ROOT / 'out.txt').write_text('hello')", []), ("pass", [42])])
def test_a_cut_around_a_cycle_is_analysed_again_when_what_its_inner_helper_read_is_known(work, flagged):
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
    assert flagged_by(Tests, PATH, {PATH: text}) == flagged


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
