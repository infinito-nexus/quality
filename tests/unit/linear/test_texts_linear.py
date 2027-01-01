import math

import pytest

from quality.adapters.uxrules import raw_values, vague_messages
from quality.db import masked_tail
from quality.generic.markdown import unlinked_paths
from quality.generic.source.make.guide import spanned
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

TREE = ({"docs/README.md"}, {"docs"})


def growing_runs(size: int) -> str:
    return "x".join("`" * length for length in range(1, math.isqrt(2 * size)))


def named(text: str) -> list:
    return unlinked_paths(text, "", TREE, ["README.md"])


def commands(text: str) -> list:
    return spanned(dict(enumerate(text.split("\n"), 1)), text.count("\n") + 1)


def test_a_folder_named_in_backticks_is_found():
    assert named("see `docs/`\n[`docs/`](docs/)\n``docs/`` and `` `docs/` ``\n") == [1, 3]


def test_a_command_in_a_span_knows_its_line():
    assert commands("a\n`b c`\n`d\ne` `f`\n") == [(1, "b c"), (2, "d e"), (3, "f")]


@pytest.mark.parametrize(
    ("read", "size", "build"),
    [
        (named, 20_000, growing_runs),
        (commands, 500, lambda size: "`make a`\n" * size),
        (raw_values, 500, lambda size: ".a{color:#fff}\n" * size),
        (masked_tail, 20, lambda size: b"token" * size),
    ],
    ids=["backticks", "commands", "style-sheet", "tool-output"],
)
def test_a_text_is_read_in_linear_time(read, size, build):
    assert min(slowdowns(read, size, build)) < SLOWDOWN_LIMIT


def test_a_program_nested_deeper_than_the_parser_reads_holds_no_message():
    assert vague_messages("x = " + "-" * 8000 + "1") == []
