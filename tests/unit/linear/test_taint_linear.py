import pytest

from quality.adapters.pymodules import Index
from quality.adapters.textpresence import Tests
from quality.adapters.valuepinning import Pins
from tests.unit.support import Files, flagged_by
from tests.unit.test_shell_linear import (
    CPU_FLOOR,
    TIMED_GROWTH_LIMIT,
    cpu_seconds,
    lines_run,
)

SIZE = 25
GROWTH_LIMIT = 8
PATH = "tests/test_a.py"
READ = "from pathlib import Path\n\nTEXT = (Path(__file__).parent / 'a.txt').read_text()\n"


def numbered(size: int, line: str) -> str:
    return "".join(line.replace("#", str(number)) for number in range(size))


def none_comparisons(size: int) -> str:
    return "def test_a():\n    end = None\n    if " + " or ".join(["end is None"] * size) + ":\n" + "        end = 1\n" * size


def sentinels_and_refills(size: int) -> str:
    names = [f"end{number}" for number in range(size)]
    packed = f"        {', '.join(names)} = {', '.join(['1'] * size)}\n"
    return "def test_a():\n" + numbered(size, "    end# = None\n") + f"    if {' or '.join(f'{name} is None' for name in names)}:\n" + packed


def helpers_under_test(size: int) -> str:
    return "def test_a():\n    end = None\n    if end is None:\n        end = 1\n" + numbered(size, "        a# = 1\n        if a#:\n            pass\n")


def fixtures(size: int) -> str:
    return "import pytest\n" + numbered(size, "@pytest.fixture\ndef f#():\n    pass\n\n\ndef test_#(f#):\n    pass\n\n\n")


def class_attributes(size: int) -> str:
    values = ", ".join(f"self.A{number}" for number in range(size))
    return "class TestA:\n" + numbered(size, "    A# = #\n") + f"    def test_a(self):\n        assert data == [{values}]\n"


def one_large_constant(size: int) -> str:
    return f"ALL = [{', '.join(['1'] * size)}]\n\n\ndef test_a():\n" + "    assert data == ALL\n" * size


def comprehensions(size: int) -> str:
    return numbered(size, "A# = #\n") + "def test_a():\n" + "    [i for i in y]\n" * size


def methods_of_a_class(size: int) -> str:
    return numbered(size, "A# = #\n") + "class TestA:\n" + numbered(size, "    def test_#(self):\n        pass\n")


def nested_functions(size: int) -> str:
    return numbered(size, "A# = #\n") + "def test_a():\n" + numbered(size, "    b# = #\n    def c#():\n        pass\n")


def judge(kind, text: str):
    program = kind(Index(Files({PATH: text})))
    program.index.module(PATH)
    return lambda: program.flagged(PATH)


@pytest.mark.parametrize("kind", [Tests, Pins])
@pytest.mark.parametrize("build", [none_comparisons, sentinels_and_refills, helpers_under_test, fixtures, class_attributes, one_large_constant])
def test_four_times_the_test_module_costs_less_than_eight_times_the_work(kind, build):
    assert lines_run(judge(kind, build(4 * SIZE))) < GROWTH_LIMIT * lines_run(judge(kind, build(SIZE)))


@pytest.mark.parametrize("build", [comprehensions, methods_of_a_class, nested_functions])
def test_a_body_costs_what_it_binds_and_not_the_names_around_it(build):
    small = cpu_seconds(lambda: judge(Tests, build(1500))())
    assert cpu_seconds(lambda: judge(Tests, build(6000))()) < max(small, CPU_FLOOR) * TIMED_GROWTH_LIMIT


@pytest.mark.parametrize(
    ("body", "hit"),
    [
        ("    assert 'a' in TEXT\n", True),
        ("    [TEXT for TEXT in (1, 2)]\n    assert 'a' in TEXT\n", True),
        ("    found = [TEXT for part in (1, 2)]\n    assert 'a' in found[0]\n", True),
        ("    TEXT = 1\n    assert TEXT\n", False),
        ("    def inner():\n        assert 'a' in TEXT\n    inner()\n", True),
    ],
)
def test_a_name_bound_inside_hides_the_one_around_it_only_there(body, hit):
    text = f"{READ}\n\ndef test_a():\n{body}\n\ndef test_b():\n    assert 'b' in TEXT\n"
    lines = flagged_by(Tests, PATH, {PATH: text})
    assert len(lines) == 1 + hit


def test_the_fixture_nearest_to_the_test_is_the_one_it_takes():
    fixture = "from pathlib import Path\n\nimport pytest\n\n\n@pytest.fixture\ndef text():\n    return {}\n"
    read = "Path('a.txt').read_text()"
    test = "def test_a(text):\n    assert 'a' in text\n"
    near, far = "tests/conftest.py", "conftest.py"
    assert flagged_by(Tests, PATH, {PATH: test, near: fixture.format(read), far: fixture.format("1")}) == [1]
    assert flagged_by(Tests, PATH, {PATH: test, near: fixture.format("1"), far: fixture.format(read)}) == []
