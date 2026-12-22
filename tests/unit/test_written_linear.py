import ast
from functools import partial

import pytest

from quality.embedded.written.javascript import javascript_written
from quality.embedded.written.python import python_written
from tests.unit.test_shell_linear import CPU_FLOOR, TIMED_GROWTH_LIMIT, cpu_seconds

GROWTH = 4
LONG_PATH = " + ".join(["'a'"] * 500)


def lines(line: str):
    return lambda size: "".join(line.format(index=index, last=index - 1) for index in range(1, size))


def names(line: str):
    return lambda size: "n0 = 'x.sh'\n" + lines(line)(size) + f"open(n{size - 1}, 'w').write('x')\n"


JAVASCRIPT = {
    "unclosed-calls": (1000, lambda size: "writeFile(" * size),
    "nested-calls": (1000, lambda size: "writeFile(" * size + ", 'b')" * size),
    "nested-options": (1000, lambda size: "writeFile('a', 'b', { mode: " * size + "})" * size),
    "nested-callbacks": (1000, lambda size: "writeFile('a', 'b', () => {" * size + "})" * size),
    "nested-chmods": (1000, lambda size: "writeFile('a', 'b');" + "chmod(" * size + ", 7)" * size),
    "unclosed-comments": (4000, lambda size: "writeFile(); " + "/* " * size),
    "escaped-backticks": (4000, lambda size: "writeFile(); " + "\\` " * size),
    "escaped-quotes": (4000, lambda size: "writeFile(); " + "\\' " * size),
    "dotted-receiver": (4000, lambda size: "a." * size + "writeFile()"),
    "annotations": (4000, lambda size: "writeFile(); " + "const a : b " * size),
    "template-parts": (4000, lambda size: "writeFile('a', `" + "${ " * size + "`)"),
    "one-long-constant": (250, lambda size: "const a = '" + "x\\n" * size * 10 + "';\n" + "writeFile('a', a);\n" * size),
    "repeated-declarations": (4000, lambda size: "writeFile(); " + "const a = " * size),
    "repeated-blocks": (1000, lambda size: "writeFile(" + "a, " * size + ") " + "{} " * size),
    "nested-arrows": (1000, lambda size: "writeFile(); " + "a => " * size),
    "nested-functions": (1000, lambda size: "writeFile(); " + "const a = () => { " * size + "}" * size),
    "nested-arguments": (1000, lambda size: "writeFile(); " + "const a = join(() => { " * size + "})" * size),
    "nested-loops": (1000, lambda size: "writeFile(); " + "for (const a of b) { " * size),
    "nested-paths": (250, lambda size: "writeFile(join(" * size + f"[{'a, ' * size}]" + "), 'b')" * size),
    "stray-brackets": (4000, lambda size: "writeFile(); " + "( ] " * size),
    "open-classes": (4000, lambda size: "writeFile(); = " + "/[" * size),
    "marks": (4000, lambda size: "writeFile(); " + "+" * size),
}
PYTHON = {
    "doubled-names": (9, names("n{index} = n{last} + n{last}\n")),
    "aliased-names": (500, names("n{index} = n{last}\n")),
    "writes-to-one-name": (250, lambda size: f"p = {LONG_PATH}\n" + "open(p, 'w').write('x')\n" * size),
    "writes-to-one-handle": (250, lambda size: f"with open({LONG_PATH}) as f:\n" + "    f.write('x')\n" * size),
    "writes-of-one-text": (250, lambda size: "a = '" + "x\\n" * size * 10 + "'\n" + "p.write_text(a)\n" * size),
    "functions-under-many-names": (500, lambda size: lines("n{index} = 1\n")(size) + "def f():\n    pass\n" * size),
    "handles-of-one-block": (
        250,
        lambda size: "with " + ", ".join(f"open('a') as f{index}" for index in range(size)) + ":\n" + "    f0.write('x')\n" * size,
    ),
    "one-long-path": (1000, lambda size: "(" + " / ".join(["a"] * size) + ").write_text('x')\n"),
    "chained-writes": (100, lambda size: "p" + ".write_text(data='x')" * size + "\n"),
    "chained-targets": (500, lambda size: " = ".join(f"n{index}" for index in range(size)) + " = 'x'\n"),
    "nested-lambdas": (100, lambda size: "lambda a: " * size + "a.write('x')\n"),
}


def grows_linearly(run, small: int, build) -> bool:
    """
    Args:
        run: Function of one source text.
        small: Size of the smaller source.
        build: Function of a size, making the source.

    Returns:
        Whether four times the size takes less than eight times the CPU time.
    """
    first, second = (cpu_seconds(partial(run, build(size))) for size in (small, small * GROWTH))
    return second < max(first, CPU_FLOOR) * TIMED_GROWTH_LIMIT


@pytest.mark.parametrize("shape", JAVASCRIPT)
def test_javascript_writes_are_read_in_linear_time(shape):
    assert grows_linearly(javascript_written, *JAVASCRIPT[shape])


@pytest.mark.parametrize("shape", PYTHON)
def test_python_writes_are_read_in_linear_time(shape):
    assert grows_linearly(lambda source: python_written(ast.parse(source)), *PYTHON[shape])
