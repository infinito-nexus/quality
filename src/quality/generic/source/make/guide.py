import bisect
import re

from quality.embedded.markup import code_spans
from quality.generic.markdown import LINE_BREAK, QUOTE_MARKS, prose_lines

TICK = "`"
FENCE_MARKS = "`~"
SHELL_BLOCKS = frozenset({"", "bash", "console", "sh", "shell", "shell-session", "zsh"})
PROMPT = re.compile(r"^\$\s+")
LINE_END = re.compile("\n")
PLACEHOLDER = re.compile(r"(?<!<)<\w(?:[^<>\n]*\w)?>|(?<!\$)\{[^\s{},]*,[^\s{}]*\}")
ANY_NAME = "*"


def spanned(prose: dict, count: int) -> list:
    """
    Args:
        prose: Line number to line of every line outside a code block.
        count: Lines of the document.

    Returns:
        (lines before it, text) of each code span.
    """
    text = "\n".join(prose.get(number, "") for number in range(1, count + 1))
    ends = [found.end() for found in LINE_END.finditer(text)]
    return [(bisect.bisect_right(ends, start), text[start:end].strip(TICK).replace("\n", " ")) for start, end in code_spans(text)]


def shell_blocks(lines: list, prose: dict) -> list:
    """
    Args:
        lines: Every line of the document.
        prose: As for spanned().

    Returns:
        (lines before it, text) of each code block that names a shell or no
        language, the `$` of a prompt dropped.
    """
    found, language = [], None
    for number, line in enumerate(lines, start=1):
        shown = line.lstrip(QUOTE_MARKS).rstrip()
        if number in prose:
            language = None
        elif language is None:
            language = shown.lstrip("-*+.)0123456789 ").strip(FENCE_MARKS).strip().partition(" ")[0].lower()
            found += [(number, [])] if language in SHELL_BLOCKS else []
        elif not shown.strip(FENCE_MARKS) and shown:
            language = None
        elif language in SHELL_BLOCKS:
            found[-1][1].append(PROMPT.sub("", shown))
    return [(first, "\n".join(block)) for first, block in found]


def guide_gaps(calls, text: str) -> list:
    """
    Args:
        calls: The Calls of the makefiles a `make` may read where the
            document lies.
        text: A Markdown document that tells its reader what to run.

    Returns:
        The line of each make goal in a code span or a shell block that no
        makefile defines. `<name>` and `{a,b}` stand for a name the reader
        fills in, so a goal that holds one is not judged.
    """
    lines = LINE_BREAK.split(text)
    prose = dict(prose_lines(text))
    scripts = spanned(prose, len(lines)) + shell_blocks(lines, prose)
    return [before + line for before, script in scripts for line in calls.gaps(PLACEHOLDER.sub(ANY_NAME, script))]
