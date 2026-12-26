import pytest
import yaml

from quality.adapters.ruff import imports_of
from quality.declared.dockerlines import instructions
from quality.legal.checks import manifest_license
from quality.uniqueyaml import load_unique, load_yaml
from tests.unit.settings.support import Held
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns


def docker_lines(text: str) -> list:
    return instructions(text, text)


BUILDS = {
    "continued lines": (docker_lines, lambda size: "RUN a" + " \\\n b" * size),
    "comments between them": (docker_lines, lambda size: "RUN a" + " \\\n# why" * size),
    "imports": (imports_of, lambda size: b"import a\n" * size),
    "imports in one line": (imports_of, lambda size: b"import a;" * size),
    "names of one import": (imports_of, lambda size: b"from a import (\n" + b" b,\n" * size + b")\n"),
}


@pytest.mark.parametrize("name", BUILDS)
def test_a_reader_takes_linear_time(name):
    read, build = BUILDS[name]
    assert min(slowdowns(read, 4_000, build)) < SLOWDOWN_LIMIT


@pytest.mark.parametrize("load", [load_yaml, load_unique])
@pytest.mark.parametrize("form", [b"%s", b"%s.5", b"!!int {=: '%s'}"], ids=["int", "float", "map"])
def test_a_long_number_to_the_base_60_is_refused_with_its_line(load, form):
    assert load(b"x: " + form % b"1:30")["x"] in (90, 90.5)
    with pytest.raises(yaml.YAMLError, match="the number in line 2 is longer than 1000 characters"):
        load(b"# kept\nx: " + form % (b"1" + b":1" * 500))


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("y = 'ä'; import a; z = 'ä'\n", {"a"}),
        ("y = 'ä'; from a import (  \n b,\r c); z = 'ä'\r\n", {"a", "a.b", "a.c"}),
        ("from a import ( # ä\n b)\n", None),
        ("from a import (\n b, # ä\n c)\n", None),
        ("import a, ä\n", None),
    ],
)
def test_only_an_import_with_another_letter_in_its_own_text_is_left_open(text, names):
    assert imports_of(text.encode()) == names


@pytest.mark.parametrize(("path", "content"), [("package.json", b'{"license":' + b"[" * 100_000), ("Cargo.toml", b"license = " + b"[" * 100_000)])
def test_a_manifest_nested_without_measure_declares_no_licence(path, content):
    assert manifest_license(Held(path, content), path, ["license"]) is None


def test_an_instruction_keeps_its_offsets_across_continued_lines():
    text = "FROM a:1 \\\n# why\n AS b\n# end\nFROM b \\"
    assert docker_lines(text) == [(1, "FROM a:1          AS b", 0), (5, "FROM b   ", 29)]
