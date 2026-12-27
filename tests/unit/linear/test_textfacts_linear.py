import re

import pytest

from quality.adapters.textfacts import CANDIDATE, NESTED, Fact, proven, traceable
from quality.adapters.textpaths import Spelling
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

SIZE = 150
HELD = "a.yml"
READ = "read(a.yml)"
WORD = re.compile(r"\w+")
PATH = re.compile(r"(?<=read\()[^)]*")
LITERAL = re.compile(r"[\w./]*[./][\w./]*")
LIST = re.compile(r"\[[^\]]*\]")
LINE = re.compile(r"(?P<name>[\w ]+) = (?P<value>.*)")
CHECK = re.compile(r"check \w+")
CHECKED = re.compile(r"(?<=check )\w+")
CALL = re.compile(r"read\([^)]*\)")


def nodes(pattern, text: str) -> list:
    return [Fact(match.span(), 0, match.group(), None, None) for match in pattern.finditer(text)]


def bindings(text: str) -> list:
    return [Fact(match.span(), 0, "", match.span("name"), match.span("value")) for match in LINE.finditer(text)]


def matches(text: str) -> dict:
    checks = nodes(CHECK, text)
    held = {name for match in LINE.finditer(text) for name in match.group("name").split()}
    return {
        "bound": bindings(text),
        "name": [found for found in nodes(WORD, text) if found.text in held],
        "read": nodes(CALL, text),
        "file": nodes(PATH, text),
        "word": nodes(LITERAL, text),
        "list": nodes(LIST, text),
        "text": nodes(CHECKED, text),
        "test": checks,
        CANDIDATE: checks,
    }


def judged(source: tuple) -> list:
    found, text = source
    return proven(found, Spelling("tests/unit/a.js", text.encode(), {HELD}))


def source(text: str) -> tuple:
    return matches(text), text


def chained(size: int) -> str:
    return f"v0 = {READ}\n" + "".join(f"v{number + 1} = v{number}\n" for number in range(size)) + f"check v{size}\n"


def rebound(size: int) -> str:
    return f"v0 = {READ}\n" * size + "check v0\n" * size


def folded(size: int) -> str:
    return f"v0 = {READ}\n" + "".join(f"v{number + 1} = {f'v{number} ' * 20}\n" for number in range(size // 10)) + f"check v{size // 10}\n"


def circled(size: int) -> str:
    return f"v0 = {READ}\nw0 = w{size}\n" + "".join(f"w{number + 1} = w{number}\n" for number in range(size)) + "check v0\n" * size


def listed(size: int) -> str:
    return "v0 = [" + ", ".join([HELD] * size) + "]\nv1 = read(v0)\n" + "check v1\n" * size


def grown(size: int) -> str:
    return "v0 = .a\n" + "".join(f"v{number + 1} = v{number} v{number}\n" for number in range(size)) + f"w = read(v{size})\nv = {READ}\ncheck v\n"


def spread(size: int) -> str:
    names = [f"v{number}" for number in range(size)]
    return f"v = {READ}\n{' '.join(names)} = {' '.join(names)}\n" + "check v\n" * size


@pytest.mark.parametrize("build", [chained, rebound, folded, circled, listed, grown, spread])
def test_names_are_traced_in_linear_time(build):
    found = source(build(SIZE))
    assert judged(found) == found[0][CANDIDATE]
    assert slowdowns(judged, SIZE, lambda size: source(build(size)))[-1] < SLOWDOWN_LIMIT


def test_a_name_in_a_circle_proves_nothing():
    assert judged(source("a = b\nb = a\ncheck a\n")) == []


@pytest.mark.parametrize("text", [f"check a\na = {READ}\na = other\n", "check a\n", f"a = {READ}\nb = read(a) a\ncheck b\n"])
def test_a_name_with_two_kinds_of_values_or_an_untraced_one_proves_nothing(text):
    assert judged(source(text)) == []


@pytest.mark.parametrize(
    ("path", "held"),
    [
        ("a.yml", True),
        ("../../a.yml", True),
        ("x/../a.yml", True),
        ("[b.yml, a.yml]", True),
        ("b.yml", False),
        ("./a .yml", True),
        ("./dist, a.yml", False),
        ("./dist, .., a.yml", True),
        ("a.yml a.yml", False),
        ("[" + ", ".join(f"b{number}.yml" for number in range(200)) + "]", False),
    ],
)
def test_a_text_counts_only_where_the_repository_holds_its_file(path, held):
    assert bool(judged(source(f"y = read({path})\ncheck y\n"))) is held


@pytest.mark.parametrize(
    ("data", "traced"),
    [(b"(" * NESTED + b")" * NESTED, True), (b"(" * (NESTED + 1), False), (b"()" * NESTED, True), (b"x" * 10_000, True), (b"x" * 10_001, False), (b"", True)],
)
def test_a_file_of_long_lines_or_deep_brackets_is_not_traced(data, traced):
    assert traceable(data) == traced
