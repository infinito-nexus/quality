import pytest

from quality.declared.dockerlines import instructions
from quality.kinds import mask_jinja
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

SIZE = 5_000


def openings(text: str) -> list:
    """
    Args:
        text: A Dockerfile.

    Returns:
        The line of each FROM read as an instruction.
    """
    return [row for row, line, _offset in instructions(text, text) if line.lstrip().upper().startswith("FROM ")]


@pytest.mark.parametrize(
    "opened",
    [
        "RUN echo 'a << b'",
        "RUN echo \"a <<EOF b\"",
        "RUN echo a\\ <<EOF",
        "RUN cat <<<TEXT",
        "RUN cat <<< TEXT",
        "RUN cat<<EOF",
        'RUN ["sh", "-c", "cat <<EOF >x"]',
        "RUN echo it's <<EOF",
        "RUN cat <<- EOF",
        "RUN echo $((8 <<- 1))",
        "RUN true <<''",
        'RUN true <<-""',
    ],
    ids=["quoted", "double-quoted", "escaped-blank", "here-string", "here-string-apart", "inside-a-word", "json", "open-quote", "dash-apart", "a-shift", "empty-delimiter", "empty-delimiter-with-tabs"],
)
def test_a_text_that_opens_no_heredoc_hides_no_later_from(opened):
    assert openings(f"FROM a:1\n{opened}\nFROM b:1\n") == [1, 3]


@pytest.mark.parametrize(
    ("opened", "end"),
    [
        ("RUN <<EOF", "EOF"),
        ("RUN cat 3<<-'EOF' >x", "\tEOF"),
        ("RUN <<\\EOF", "EOF"),
        ("RUN <<E'O'\"F\"", "EOF"),
        ("COPY <<'a b' /x", "a b"),
        ("RUN echo 'it is' && cat <<EOF", "EOF"),
        ('RUN <<"E\\$F\\G"', "E$F\\G"),
        ("RUN <<A\\\\\\", "A\\"),
        ("RUN <<--EOF", "-EOF"),
        ("RUN true \\\n\n && cat <<EOF", "EOF"),
    ],
    ids=["plain", "tabs", "escaped", "partly-quoted", "with-a-blank", "behind-a-quote", "escaped-in-quotes", "escape-at-the-end", "two-dashes", "behind-an-empty-line"],
)
def test_a_heredoc_ends_where_docker_ends_it(opened, end):
    text = f"FROM a:1\n{opened}\nFROM body:1\n{end}\nFROM b:1\n"
    assert openings(text) == [1, text.count("\n")]


@pytest.mark.parametrize(
    ("before", "expected"),
    [
        ("RUN a \\\\\n", [2]),
        ("RUN a \\\\\\\n", [2]),
        ("RUN a \\\n\n  b\n", [4]),
        ("RUN a \\\n \t\n# c\n\n  b\n", [6]),
        ("RUN a \\ \t\n", []),
        ("RUN a \\\r\n", []),
        ("RUN a \\ b\n", [2]),
    ],
    ids=["two", "three", "empty-line", "empty-lines-and-comment", "blanks-behind", "CRLF", "inside"],
)
def test_one_backslash_at_the_end_continues_a_line(before, expected):
    assert openings(f"{before}FROM b:1\n") == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("# escape=`\nRUN dir c:\\\nFROM b:1\n", [3]),
        ("# syntax=docker/dockerfile:1\n#Escape = ` \r\nRUN a `\nFROM b:1\n", []),
        ("# a comment\n# escape=`\nRUN dir c:\\\nFROM b:1\n", []),
        ("\n# escape=`\nRUN a `\nFROM b:1\n", [4]),
        ("# escape=\\\nRUN a \\\nFROM b:1\n", []),
    ],
    ids=["backtick", "behind-another-directive", "behind-a-comment", "behind-an-empty-line", "backslash"],
)
def test_the_escape_directive_names_what_continues_a_line(text, expected):
    assert openings(text) == expected


def test_a_from_continued_under_the_directive_keeps_its_image():
    text = "# escape=`\nFROM `\n  b:1"
    [(row, line, offset)] = instructions(text, text)
    assert (row, line.split(), text[offset + line.index("b:1") :]) == (2, ["FROM", "b:1"], "b:1")


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("{{ packages }}", [3]),
        ("{{ packages\n}}", [4]),
        ("{% if a %}", []),
        ("{# why #}", []),
        ("{# {{ old }} #}", []),
        ("{% set a = {'b': {'c': 1}} %}", []),
    ],
    ids=["output", "output-on-two-lines", "statement", "comment", "output-in-a-comment", "braces-in-a-statement"],
)
def test_a_line_a_template_fills_ends_an_instruction(line, expected):
    text = f"RUN a \\\n{line}\nFROM b:1\n"
    assert [row for row, found, _offset in instructions(mask_jinja(text), text) if found.startswith("FROM")] == expected


@pytest.mark.parametrize(
    "piece",
    ["'", '"', "\\", "\\\"", "\"'", "<<", " <<a", " <<'a'", "\\\n", "\\\n\n", "# escape= ", " ", "`", "a", "\\a"],
)
@pytest.mark.parametrize("shape", ["RUN {}", 'RUN "{}', "RUN <<{}", "# escape={}x\nRUN a", "{}"])
def test_a_hostile_dockerfile_takes_linear_time(shape, piece):
    assert min(slowdowns(openings, SIZE, lambda size: shape.format(piece * size))) < SLOWDOWN_LIMIT


@pytest.mark.parametrize(
    "build",
    [
        lambda size: "RUN" + " <<a" * size + "\n" + "a\n" * size,
        lambda size: "RUN a" + " \\\n{{ b }}{# {{ c }} #}" * size,
        lambda size: "RUN {{" + "\n" * size + "}}",
    ],
    ids=["closed-heredocs", "outputs", "one-long-output"],
)
def test_many_heredocs_and_outputs_take_linear_time(build):
    assert min(slowdowns(lambda text: instructions(mask_jinja(text), text), SIZE, build)) < SLOWDOWN_LIMIT
