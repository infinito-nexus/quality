import ast

import pytest

from quality.adapters.pymodules import Index
from quality.adapters.textpresence import Tests
from quality.adapters.valuepinning import Pins
from tests.unit.support import Files, flagged_by
from tests.unit.test_shell_linear import lines_run
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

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


def values_of_a_module_mark(size: int) -> str:
    return f"pytestmark = pytest.mark.parametrize('page', [{', '.join(['1'] * size)}])\n" + numbered(size, "def test_#(page):\n    pass\n")


def values_of_a_class_mark(size: int) -> str:
    return f"@pytest.mark.parametrize('page', [{', '.join(['1'] * size)}])\nclass TestA:\n" + numbered(size, "    def test_#(self, page):\n        pass\n")


def marks_of_a_class(size: int) -> str:
    listed = ", ".join(f"pytest.mark.parametrize('a{number}', [1])" for number in range(size))
    return f"class TestA:\n    pytestmark = [{listed}]\n" + numbered(size, "    def test_#(self, page):\n        pass\n")


def parameters_under_bases(size: int) -> str:
    named = numbered(size, "class A#:\n    pass\n")
    return named + f"class TestA({', '.join(f'A{number}' for number in range(size))}):\n    def test_a(self, {', '.join(f'a{number}' for number in range(size))}):\n        pass\n"


def chained_classes(size: int) -> str:
    return "class Test0:\n    pass\n" + "".join(f"class Test{number}(Test{number - 1}):\n    def test_a(self, page):\n        pass\n" for number in range(1, size))


def unknown_methods(size: int) -> str:
    return "class TestA:\n" + numbered(size, "    a# = b.c\n") + "    def test_a(self):\n" + numbered(size, "        self.z#()\n")


def imported_fixture(size: int) -> dict:
    held = f"@pytest.fixture(params=[{', '.join(['1'] * size)}])\ndef page():\n    return 1\n"
    return {"tests/pages.py": held, PATH: "from tests.pages import page\n\n\n" + numbered(size, "def test_#(page):\n    assert 'a' in page\n")}


def judge(kind, text: str):
    return judge_files(kind, {PATH: text})


def judge_files(kind, files: dict):
    program = kind(Index(Files(files)))
    program.index.module(PATH)
    return lambda: program.flagged(PATH)


GIVEN = (values_of_a_module_mark, values_of_a_class_mark, marks_of_a_class, parameters_under_bases, chained_classes)


@pytest.mark.parametrize("kind", [Tests, Pins])
@pytest.mark.parametrize("build", [none_comparisons, sentinels_and_refills, helpers_under_test, fixtures, class_attributes, one_large_constant, unknown_methods, *GIVEN])
def test_four_times_the_test_module_costs_less_than_eight_times_the_work(kind, build):
    assert lines_run(judge(kind, build(4 * SIZE))) < GROWTH_LIMIT * lines_run(judge(kind, build(SIZE)))


@pytest.mark.parametrize("kind", [Tests, Pins])
def test_an_imported_fixture_is_read_once_for_all_its_tests(kind, monkeypatch):
    read = []
    unparse = ast.unparse
    monkeypatch.setattr(ast, "unparse", lambda node: read.append(node) or unparse(node))
    judge_files(kind, imported_fixture(SIZE))()
    few = len(read)
    judge_files(kind, imported_fixture(4 * SIZE))()
    assert len(read) == 2 * few > 0


def kept_fixtures(size: int) -> int:
    text = "class Test0:\n    pass\n" + "".join(f"class Test{number}(Test{number - 1}):\n    @pytest.fixture\n    def f{number}(self):\n        pass\n    def test_a(self, page):\n        pass\n" for number in range(1, size))
    program = Tests(Index(Files({PATH: text})))
    program.flagged(PATH)
    return sum(map(len, program.own_fixtures.values()))


def kept_modules(depth: int) -> int:
    path = f"tests/{'d/' * depth}test_a.py"
    text = numbered(SIZE, "import absent#\n") + "def test_a():\n" + numbered(SIZE, "    absent#.Case.go()\n")
    program = Tests(Index(Files({path: text})))
    program.flagged(path)
    return len(program.index.parsed)


def test_a_module_that_is_not_there_leaves_nothing_behind_in_any_folder():
    assert kept_modules(4 * SIZE) == kept_modules(1)


def test_a_chain_of_classes_keeps_each_fixture_once():
    assert 0 < kept_fixtures(4 * SIZE) < GROWTH_LIMIT * kept_fixtures(SIZE)


@pytest.mark.parametrize("build", [comprehensions, methods_of_a_class, nested_functions])
def test_a_body_costs_what_it_binds_and_not_the_names_around_it(build):
    assert min(slowdowns(lambda text: judge(Tests, text)(), 400, build)) < SLOWDOWN_LIMIT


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


def test_a_test_takes_the_fixture_of_the_nearest_class_above_it():
    fixture = "    @pytest.fixture\n    def text(self):\n        return {}\n"
    read = "Path('a.txt').read_text()"
    chain = "import pytest\nfrom pathlib import Path\n\n\nclass Far:\n{}\n\nclass Near(Far):\n{}\n\nclass TestA(Near):\n    def test_a(self, text):\n        assert 'a' in text\n"
    assert len(flagged_by(Tests, PATH, {PATH: chain.format(fixture.format("1"), fixture.format(read))})) == 1
    assert flagged_by(Tests, PATH, {PATH: chain.format(fixture.format(read), fixture.format("1"))}) == []
    assert len(flagged_by(Tests, PATH, {PATH: chain.format(fixture.format(read), "    pass\n")})) == 1


def test_the_fixture_nearest_to_the_test_is_the_one_it_takes():
    fixture = "from pathlib import Path\n\nimport pytest\n\n\n@pytest.fixture\ndef text():\n    return {}\n"
    read = "Path('a.txt').read_text()"
    test = "def test_a(text):\n    assert 'a' in text\n"
    near, far = "tests/conftest.py", "conftest.py"
    assert flagged_by(Tests, PATH, {PATH: test, near: fixture.format(read), far: fixture.format("1")}) == [1]
    assert flagged_by(Tests, PATH, {PATH: test, near: fixture.format("1"), far: fixture.format(read)}) == []
