import pytest

from quality import QualityError
from quality.adapters import pycalls
from quality.adapters.textpresence import Tests
from tests.unit.linear.test_taint_linear import GROWTH_LIMIT, PATH, judge, numbered
from tests.unit.support import flagged_by
from tests.unit.test_shell_linear import lines_run

LAYERS = range(1, 7)


def layered(size: int) -> str:
    width = int(size**0.5)
    calls = {layer: "".join(f"    f{layer + 1}_{number}()\n" for number in range(width)) for layer in LAYERS}
    helpers = "".join(f"def f{layer}_{number}():\n{calls[layer]}" for layer in LAYERS for number in range(width))
    return helpers + numbered(width, "def f7_#():\n    pass\n") + "def test_a():\n    f1_0()\n"


def repeated_calls(size: int) -> str:
    helpers = "".join(f"def f{layer}():\n" + f"    f{layer + 1}()\n" * size for layer in range(1, 5))
    return helpers + "def f5():\n" + "    assert 'a' in __file__\n" * size + "def test_a():\n    f1()\n"


def unfilled_parameters(size: int) -> str:
    names = [f"a{number}" for number in range(size)]
    return f"def f({', '.join(f'{name}=1' for name in names)}):\n    return [{', '.join(names)}]\n\n\ndef test_a():\n" + "    f()\n" * size


def called_methods(size: int) -> str:
    return "class TestA:\n" + numbered(size, "    def m#(self):\n        pass\n") + "    def test_a(self):\n" + f"        self.m{size - 1}()\n" * size


def skipped_past(size: int) -> str:
    return "def test_a():\n    for i in y:\n" + "        if a:\n            continue\n" * size + "        b = 1\n" * size


def filled_in_turn(size: int) -> str:
    names = ", ".join(f"a{number}=1" for number in range(size))
    return f"def f({names}):\n    pass\n\n\ndef test_a():\n" + numbered(size, "    f(a#=__file__)\n")


@pytest.mark.parametrize(
    ("build", "size"),
    [(layered, 16), (repeated_calls, 5), (unfilled_parameters, 50), (called_methods, 50), (skipped_past, 50)],
)
def test_four_times_the_helpers_and_calls_cost_less_than_eight_times_the_work(build, size):
    assert lines_run(judge(Tests, build(4 * size))) < GROWTH_LIMIT * lines_run(judge(Tests, build(size)))


def test_a_helper_called_in_ever_new_ways_ends_the_run_and_names_it(monkeypatch):
    monkeypatch.setattr(pycalls, "FREE_NODES", 1)
    assert flagged_by(Tests, PATH, {PATH: filled_in_turn(4)}) == []
    with pytest.raises(QualityError, match=f"{PATH}: f and the helpers around it"):
        flagged_by(Tests, PATH, {PATH: filled_in_turn(200)})
