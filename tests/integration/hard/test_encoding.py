import pytest

from tests.integration.hardening.decisions.support import places
from tests.integration.support import report

ENCODING_RULE = "security.python-encoding"
COMMENT_RULE = "clean.comment"
ACCENT = "\N{LATIN SMALL LETTER E WITH ACUTE}"
SHEBANG = b"#!/usr/bin/env python3\n"


@pytest.mark.parametrize("scan", ["--base", "--all"])
@pytest.mark.parametrize(
    ("data", "line"),
    [
        (b"# coding: utf-7\nX = 1  # +AAo-Y = 2\n", 1),
        (SHEBANG + b"# -*- coding: utf-7 -*-\nX = 1  # +AAo-Y = 2\n", 2),
        (b"# coding: unicode_escape\nX = 1  # \\x0aY = 2\n", 1),
        (b"\n# vim: set fileencoding=raw_unicode_escape :\nX = 1  # \\u000aY = 2\n", 2),
        (b"# coding: utf-7 +\nX = 1  # +AAo-Y = 2\n", 1),
        (f"# coding: latin-1\nX = '{ACCENT}'\n".encode("latin-1"), 1),
        (f"# coding: latin-1\nX = '{ACCENT}'\n".encode(), 1),
        (b"# coding: no-such-codec\nX = 1\n", 1),
    ],
    ids=["utf-7", "second-line", "escape", "raw-escape", "behind-the-line", "latin-1", "utf-8-as-latin-1", "unknown"],
)
def test_a_file_python_reads_as_another_text_is_a_finding_on_its_coding_line(target, scan, data, line):
    target.write("seed.py", "x = 1\n")
    target.start_feature("base")
    (target.path / "a.py").write_bytes(data)
    target.commit()
    result = target.judge("base", "--json") if scan == "--base" else target.check(scan, "--json")
    assert result.returncode == 1
    assert places(report(result), ENCODING_RULE) == [("a.py", line)]


@pytest.mark.parametrize(
    "data",
    [
        f"# -*- coding: utf-8 -*-\nX = '{ACCENT}'\n".encode(),
        f"\N{ZERO WIDTH NO-BREAK SPACE}# coding: utf-8\nX = '{ACCENT}'\n".encode(),
        b"# coding: us-ascii\nX = 1\n",
        b"# -*- coding: latin-1 -*-\nX = 1\n",
        b"# coding: euc-jp\nX = 1\n",
        b"# coding: rot13\nX = 1\n",
    ],
    ids=["utf-8", "byte-order-mark", "ascii", "latin-1", "euc-jp", "refused-by-python"],
)
def test_a_file_python_reads_as_the_same_text_or_not_at_all_is_clean(target, data):
    target.write("seed.py", "x = 1\n")
    target.commit()
    (target.path / "a.py").write_bytes(data)
    target.stage()
    document = report(target.check("--staged", "--json"))
    assert [places(document, rule) for rule in (ENCODING_RULE, COMMENT_RULE)] == [[], []]


def test_only_a_codec_that_keeps_plain_text_is_a_directive_behind_code(target):
    target.write("seed.py", "x = 1\n")
    target.commit()
    target.write("a.py", "X = 1\n# coding: utf-7\n")
    target.write("b.py", "X = 1\n# coding: cp1252\n")
    target.write("c.rb", "X = 1\n# encoding: utf-7\n")
    target.stage()
    assert places(report(target.check("--staged", "--json")), COMMENT_RULE) == [("a.py", 2)]
