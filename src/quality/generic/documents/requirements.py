import itertools
import re

from quality.generic.markdown import prose_lines

SECTION = re.compile(r"##[ \t]+acceptance criteria\b", re.IGNORECASE)
SECTION_END = re.compile(r"##?[ \t]")
BOX = re.compile(r"[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+\[[ xX]\][ \t]+\S")
BROKEN_BOX = re.compile("[ \t]*(?:[-*+]|\\d{1,9}[.)])[ \t]*\\[[ \txX~\u2611\u2705\u2713\u2714\u2717\u2718-]{0,3}\\](?![(\\[:])")


def criteria_lines(text: str) -> list:
    """
    Args:
        text: A requirement document.

    Returns:
        (line number, line) of its section "Acceptance Criteria".
    """
    lines = prose_lines(text)
    start = next((index for index, (_, line) in enumerate(lines, start=1) if SECTION.match(line)), len(lines))
    return list(itertools.takewhile(lambda row: not SECTION_END.match(row[1]), lines[start:]))


def stateless(text: str) -> list:
    """
    Args:
        text: A requirement document.

    Returns:
        The line of each acceptance criterion whose box Markdown does not
        know, such as `[]` or `[-]`, so that its state cannot be read. None
        as the one line stands for a document without any box in a section
        "Acceptance Criteria".
    """
    lines = criteria_lines(text)
    boxed = any(BOX.match(line) for _, line in lines)
    broken = [number for number, line in lines if BROKEN_BOX.match(line) and not BOX.match(line)]
    return broken or ([] if boxed else [None])
