from pathlib import Path

import pytest

from quality.embedded.logic import logic_lines, shell_logic
from quality.embedded.workflow import shell_runs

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
        ("cat <<'EOF'\n EOF\na | b\nEOF\nmake\n", None),
        ("cat <<-EOF\n\tbody\n\tEOF\na | b\n", (3, "|")),
        ("v=$(a ||", (0, "||")),
        ("v=$(a |", (0, "|")),
        ('v="$(a |', (0, "|")),
        ("! [[ -f x ]]\n", (0, "[[")),
        ("! if x; then y; fi\n", (0, "if")),
        ("echo ! if\n", None),
        ("v=${x:-$(a | b)}\n", (0, "|")),
        ("v=${x:-$((a | b))}\n", None),
        ("((printf a) && (printf b))\n", (0, "&&")),
        ("(( (a | b) * 2 ))\n", None),
        ("(( x = $(printf 1 | cat) ))\n", (0, "|")),
        ("v=${x:-'$(a | b)'}\n", None),
        ("v=${x:-\"$(a | b)\"}\n", (0, "|")),
        ("v=${x:-$'can\\'t'$(a | b)}\n", (0, "|")),
        ("v=${x:-$'$(a | b)'}\n", None),
        ("v=${x:-\"${y:-\"'$(printf expanded | cat)'\"}\"}\n", (0, "|")),
        ("v=${x:-\"${y}'$(printf expanded | cat)\"}\n", (0, "|")),
        ("v=${x:-\"${y:-'$(printf expanded | cat)'}\"}\n", (0, "|")),
        ("v=${x:-\"a}b\"} && c\n", (0, "&&")),
        ("v=${x:-\"${y:-$'$(printf expanded | cat)'}\"}\n", (0, "|")),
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
        "indented-word-in-heredoc-body",
        "tab-indented-closer-of-tab-stripping-heredoc",
        "or-at-end-of-unclosed-substitution",
        "pipe-at-end-of-unclosed-substitution",
        "pipe-at-end-of-unclosed-quoted-substitution",
        "negated-double-bracket",
        "negated-if",
        "negation-as-argument",
        "substitution-in-parameter-default",
        "arithmetic-in-parameter-default",
        "subshells-starting-with-double-parenthesis",
        "nested-group-in-arithmetic-command",
        "substitution-in-arithmetic-command",
        "single-quoted-substitution-in-parameter-default",
        "double-quoted-substitution-in-parameter-default",
        "substitution-after-ansi-c-quote-with-escaped-apostrophe",
        "ansi-c-quoted-substitution-in-parameter-default",
        "single-quoted-substitution-in-nested-double-quoted-default",
        "substitution-after-closed-parameter-in-double-quoted-default",
        "single-quote-in-parameter-inside-double-quoted-default",
        "logic-after-brace-in-double-quoted-default",
        "ansi-c-quote-in-parameter-inside-double-quoted-default",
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
        ("arithmetic-shift", (4, "|")),
        ("negated-if", (2, "if")),
    ],
)
def test_shell_logic_counts_the_lines_of_a_script(name, expected):
    assert shell_logic((FIXTURES / f"{name}.sh").read_text(encoding="utf-8")) == expected


def test_a_literal_block_reports_the_logic_line_a_folded_one_its_header_a_non_shell_step_nothing():
    data = (FIXTURES / "blocks.yml").read_bytes()
    assert logic_lines(shell_runs(data)) == [(8, "|"), (9, "&&"), (13, "|"), (16, "|"), (17, "|"), (22, "|"), (34, "|")]


@pytest.mark.parametrize(
    ("shell", "expected"),
    [
        ("${{ matrix.shell }}", [(6, "|")]),
        ("${{inputs.shell||'/bin/bash'}}", [(6, "|")]),
        ("pwsh -Command ${{ inputs.flag }}", []),
    ],
    ids=["spaced-expression", "path-in-expression", "expression-argument-of-pwsh"],
)
def test_a_shell_an_expression_picks_is_read(shell, expected):
    data = f"on: push\njobs:\n  a:\n    steps:\n      - shell: {shell}\n        run: make | cat\n".encode()
    assert logic_lines(shell_runs(data)) == expected


PWSH_JOB = "on: push\njobs:\n  a:\n    defaults:\n      run:\n        shell: pwsh\n"
BASH_JOB = "  b:\n    defaults:\n      run:\n        shell: bash\n"


@pytest.mark.parametrize(
    ("shared", "reference", "line"),
    [
        ("    steps: &steps\n      - run: make | cat\n", "    steps: *steps\n", 8),
        ("    steps:\n      - &step\n        run: make | cat\n", "    steps:\n      - *step\n", 9),
    ],
    ids=["step-list", "step"],
)
def test_a_step_a_pwsh_job_shares_with_a_bash_job_is_read_once(shared, reference, line):
    data = f"{PWSH_JOB}{shared}{BASH_JOB}{reference}".encode()
    assert logic_lines(shell_runs(data)) == [(line, "|")]
