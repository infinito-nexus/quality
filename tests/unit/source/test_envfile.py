import pytest

from quality.generic.source.envfile import broken_lines, comment_gaps, unsorted_keys

WIDTH = 40


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A=1\n\n# note\nB=\nC='x # y'\nexport D=\"#fff\"\n", []),
        ("A: 1\n", [1]),
        ("A\n", [1]),
        ("just words\n", [1]),
        ("A = 1\nB= 1\nC =1\n", [1, 2, 3]),
        ("A= \n", []),
        ("1A=1\nA-B=1\nA B=1\n=1\n", [1, 2, 3, 4]),
        ("discovery.type=single-node\n", []),
        ("A=1 # why\nB=a#b\nC='a' # b\n", [1, 2, 3]),
        ("A=it's # b\n", []),
        ('KEY="first\nsecond line\nlast"\nB: 1\n', [4]),
        ('KEY="open\nB: 1\n', [2]),
        ("A={{ b }}\n", []),
        ("A=1\r\nB: 1\r\n", [2]),
    ],
    ids=["clean", "mapping", "bare", "words", "blanks", "empty", "keys", "dotted", "hash", "apostrophe", "multi-line", "unclosed", "braces", "crlf"],
)
def test_broken_lines_of_a_plain_file(text, expected):
    assert broken_lines(text, False) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("{% if a %}\nA={{ b | default('#') }}\n{% endif %}\n{# note\n: more #}\n", []),
        ("{{ lookup('flags', a) }}\n", []),
        ("{{ name }}=1\nPRE_{{ name }}=1\n", []),
        ('A: "{{ b }}"\n', [1]),
        ("A: {{ b }}\n", [1]),
        ("{% if a %}A=1{% endif %}\n{{ a }} b\n", []),
        ("A= {{ b }}\nA = 1\n", []),
        ("A={{ b }} # why\n", [1]),
        ("A='{{ b }}#{{ c }}'\n", []),
    ],
    ids=["tags", "whole-line", "dynamic-key", "quoted-mapping", "mapping", "inline", "padded", "comment", "quoted-hash"],
)
def test_broken_lines_of_a_template(text, expected):
    assert broken_lines(text, True) == expected


@pytest.mark.parametrize(
    ("text", "template", "expected"),
    [
        ("A=1\nB=1\nB_C=1\n", False, []),
        ("A=1\nC=1\nB=1\nD=1\n", False, [3]),
        ("B=1\n{% if a %}\nA=1\n{% endif %}\n", True, []),
        ("B=1\nA={{ b }}\n", True, [2]),
        ("# B=1\nA=1\n", False, []),
        ("C=1\nA=1\nB=1\n", False, [2, 3]),
        ("C=1\nB={% b %}\n", False, [2]),
        ("A=1\nexport B=2\nC=3\nexport  A=4\n", False, [4]),
    ],
    ids=["sorted", "behind", "statement", "expression", "comment", "two-behind", "statement-in-a-plain-file", "export"],
)
def test_unsorted_keys(text, template, expected):
    assert unsorted_keys(text, template) == expected


@pytest.mark.parametrize(
    ("text", "documented", "expected"),
    [
        ("# one\nA=1\n", True, []),
        ("A=1\n", True, [1]),
        ("A=1\n", False, []),
        ("# one\n# two\nA=1\n", False, [3]),
        ("# file\n# header\n\n# one\nA=1\n", True, []),
        ("# one\n# nocheck: some-rule\nA=1\n", True, []),
        ("# nocheck: some-rule\nA=1\n", True, [2]),
        ("  # one\nA=1\n", False, [1]),
        (f"#{'x' * WIDTH}\nA=1\n", False, [1]),
        (f"# nocheck: {'x' * WIDTH}\nA=1\n", False, []),
    ],
    ids=["one", "missing", "optional", "two", "header", "waiver", "waiver-alone", "indented", "long", "long-waiver"],
)
def test_comment_gaps(text, documented, expected):
    assert comment_gaps(text, False, documented, WIDTH) == expected
