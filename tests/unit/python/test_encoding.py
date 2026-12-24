import codecs
import re
import string
from encodings.aliases import aliases

import pytest
import yaml

from quality.generic.python.encoding import HOST_NAME_CODECS, misread
from quality.suppress import language_patterns
from tests.integration.support import RULES
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

PLAIN = "".join(first + second for first in string.printable for second in string.printable if (first + second).isprintable())
ACCENT = "X = '\N{LATIN SMALL LETTER E WITH ACUTE}'\n"


def keeps_plain_text(name: str) -> bool:
    """
    Args:
        name: A codec Python knows.

    Returns:
        Whether it reads printable ASCII as itself or Python refuses it for
        every source file.
    """
    codec = codecs.lookup(name).name
    if codec in HOST_NAME_CODECS:
        return False
    try:
        return PLAIN.encode("ascii").decode(name) == PLAIN
    except LookupError:
        return True
    except UnicodeError:
        return codec == "undefined"


def known(name: str) -> bool:
    try:
        return codecs.lookup(name) is not None
    except LookupError:
        return False


@pytest.mark.parametrize("spelling", ["# coding: {}", "# -*- coding: {} -*-", "# encoding={}"])
def test_the_directive_takes_the_codecs_that_keep_plain_text(spelling):
    raw = yaml.safe_load((RULES / "comments.yml").read_text(encoding="utf-8"))
    read = [re.compile(item["pattern"]) for item in language_patterns(raw, [], "python")["@positional"]]
    tight = [pattern for pattern in read if pattern.match("# coding: utf-8")]
    names = sorted(name for name in {*aliases, *aliases.values()} if known(name))
    wrong = [
        spelled
        for name in names
        for spelled in (name, name.replace("_", "-").upper())
        if any(pattern.match(spelling.format(spelled)) for pattern in tight) != keeps_plain_text(name)
    ]
    assert wrong == []


@pytest.mark.parametrize(
    ("data", "rows"),
    [
        (b"# coding: utf-7\nX = 1  # +AAo-Y = 2\n", [1]),
        (b"# coding: utf-7\r\nX = 1  # +AAo-Y = 2\r\n", [1]),
        (b"# coding: utf-7\rX = 1  # +AAo-Y = 2\r", [1]),
        (b"\x0c \t# x coding=utf-7\nX = 1  # +AAo-Y = 2\n", [1]),
        (b"# coding utf-7, coding: utf-7\nX = 1  # +AAo-Y = 2\n", [1]),
        (b"\t\n# coding: utf-7\nX = 1  # +AAo-Y = 2\n", [2]),
        (b"# coding: utf-7 +\nX = 1  # +AAo-Y = 2\n", [1]),
        (b"# coding: unicode_escape\nX = 1  # \\x0aY = 2 \\", [1]),
        (b"# coding: hz\nX = '~~'\n", [1]),
        (b"# coding: shift_jis_2004\nX = '\\\\'\n", [1]),
        (b"# coding: punycode\nX = 1\n-", [1]),
        (b"# coding: iso-8859-15\n" + ACCENT.encode(), [1]),
        (b"# coding: latin-1-unix\n" + ACCENT.encode("latin-1"), [1]),
        (b"# coding: utf-9\nX = 1\n", [1]),
        (b"# coding: " + b"x" * 100_000, [1]),
    ],
)
def test_a_file_python_reads_as_another_text_is_named_at_its_coding_line(data, rows):
    assert misread(data) == rows


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"# coding: utf-7",
        b"# coding: utf-7\nX = 1\n",
        b"X = 1\n# coding: utf-7\nX = 1  # +AAo-Y = 2\n",
        b"#\n#\n# coding: utf-7\nX = 1  # +AAo-Y = 2\n",
        b"# coding : utf-7\nX = 1  # +AAo-Y = 2\n",
        b"'coding: utf-7'\nX = 1  # +AAo-Y = 2\n",
        codecs.BOM_UTF8 + b"# coding: utf-7\nX = 1  # +AAo-Y = 2\n",
        b"# coding: UTF_8-unix\n" + ACCENT.encode(),
        b"# coding: utf-8\n" + ACCENT.encode("latin-1"),
        b"# coding: ascii\n" + ACCENT.encode(),
        b"# coding: latin-1\nX = 1\n",
        b"# coding: iso2022_jp\r\nX = 1\r\n",
        b"# coding: undefined\nX = 1\n",
        b"# coding: hex\n5820\n",
    ],
)
def test_a_file_python_reads_as_the_same_text_or_refuses_is_clean(data):
    assert misread(data) == []


def filled(codec: str, size: int) -> bytes:
    return f"# coding: {codec}\n".encode("ascii") + b"-" + b"A" * size


@pytest.mark.parametrize(("codec", "expected"), [("punycode", [1]), ("idna", [1]), ("utf-7", []), ("unicode_escape", []), ("cp1252", [])])
def test_the_time_grows_with_the_size_of_the_file(codec, expected):
    assert misread(filled(codec, 100)) == expected
    assert min(slowdowns(misread, 100_000, lambda size: filled(codec, size))) < SLOWDOWN_LIMIT
