import bisect
import re
from itertools import accumulate

EXPRESSION = re.compile(r"\$\{\{([^}]*+(?:\}(?!\})[^}]*+)*+)")
CONDITION = re.compile(r"([ \t]*(?:-[ \t]+)?)if:")
INPUT = re.compile(r"(?<![\w.-])(secrets|vars)(?:\.([A-Za-z_]\w*)|\[[ \t]*'([A-Za-z_]\w*)'[ \t]*\])")
WORD = re.compile(r"\w+")
COMMENT = "#"


def documented(text: str) -> frozenset:
    return frozenset(WORD.findall(text))


def conditions(lines: list) -> list:
    """
    Args:
        lines: The lines of a workflow, a comment line empty.

    Returns:
        (row, text) per line of an `if:`, those below it that are empty or
        indented deeper than its key included.
    """
    found = []
    depth = None
    for row, line in enumerate(lines, start=1):
        key = CONDITION.match(line)
        depth = len(key[1]) if key else depth
        if key is None and depth is not None and line.strip() and len(line) - len(line.lstrip()) <= depth:
            depth = None
        found += [] if depth is None else [(row, line)]
    return found


def read_inputs(lines: list) -> set:
    """
    Args:
        lines: As for conditions().

    Returns:
        (row, kind, name) per secret or variable that a `${{ }}` or an
        `if:` reads, each of which may span several lines.
    """
    text = "\n".join(lines)
    ends = list(accumulate(len(line) + 1 for line in lines))
    found = {(row, read[1], read[2] or read[3]) for row, line in conditions(lines) for read in INPUT.finditer(line)}
    for expression in EXPRESSION.finditer(text):
        for read in INPUT.finditer(text, *expression.span(1)):
            found.add((bisect.bisect_right(ends, read.start()) + 1, read[1], read[2] or read[3]))
    return found


def undocumented(text: str, pages: dict, provided: frozenset) -> list:
    """
    Args:
        text: Content of a workflow.
        pages: `secrets` and `vars` to the documented() names of their
            page; one without a page is not judged.
        provided: The secrets GitHub sets itself.

    Returns:
        Each line on which an expression or an `if:` reads a secret or a
        variable its page does not name. A comment line reads nothing.
    """
    lines = ["" if line.lstrip().startswith(COMMENT) else line for line in text.split("\n")]
    return sorted({row for row, kind, name in read_inputs(lines) if kind in pages and name not in pages[kind] and name not in provided})
