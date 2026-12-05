from pathlib import Path

import pytest

from quality.adapters.builtin import workflow_scripts
from quality.embedded.logic import logic_lines, shell_logic

FIXTURES = Path(__file__).parent / "fixtures" / "shell_logic"


@pytest.mark.parametrize(
    ("script", "expected"),
    [
        ("for f in *; do a; done\n", (0, "for")),
        ("case $x in a) b;; esac\n", (0, "case")),
        ("a | b\n", (0, "|")),
        ("a && b\n", (0, "&&")),
        ("a || b\n", (0, "||")),
        ('[[ "$x" =~ ^v ]]\n', (0, "[[")),
        ("echo 'a | b' \"c && d\"\n", None),
        ("echo done if for\n", None),
        ("# if a | b\n", None),
        ('v="$(git rev-parse HEAD)"\n', None),
        ('v="$(a | b)"\n', (0, "|")),
        ('v="`a && b`"\n', (0, "&&")),
        ("v=$(a | b)\n", (0, "|")),
        ("echo $(( a | b ))\n", None),
        ('echo "$(( a | b ))"\n', None),
        ("echo x >| f\n", None),
        ("echo $(date) if\n", None),
        ("echo `date` for\n", None),
        ("(make) if\n", None),
        ("v=`a | b`\n", (0, "|")),
    ],
    ids=[
        "for",
        "case",
        "pipe",
        "and",
        "or",
        "double-bracket",
        "quoted-operators",
        "keyword-as-argument",
        "comment",
        "quoted-substitution",
        "pipe-in-quoted-substitution",
        "backtick-in-quotes",
        "pipe-in-substitution",
        "arithmetic",
        "arithmetic-in-quotes",
        "clobber-redirect",
        "word-after-substitution",
        "word-after-backtick",
        "word-after-subshell",
        "pipe-in-backtick",
    ],
)
def test_shell_logic_finds_the_first_keyword_pipe_or_list_operator_of_a_line(script, expected):
    assert shell_logic(script) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("plain", None),
        ("if", (2, "if")),
        ("background", None),
        ("continued-command", (4, "if")),
        ("multi-line-quote", (2, "|")),
        ("heredoc-body", None),
        ("logic-after-heredoc", (4, "|")),
    ],
)
def test_shell_logic_counts_the_lines_of_a_script(name, expected):
    assert shell_logic((FIXTURES / f"{name}.sh").read_text(encoding="utf-8")) == expected


def test_a_literal_block_reports_the_logic_line_a_folded_one_its_header():
    data = (FIXTURES / "blocks.yml").read_bytes()
    assert logic_lines(data, workflow_scripts(data)) == [(8, "|"), (9, "&&"), (13, "|"), (16, "|"), (17, "|")]
