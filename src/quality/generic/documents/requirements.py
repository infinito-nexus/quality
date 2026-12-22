import re

from quality.generic.markdown import prose_lines

SECTION = re.compile(r"##[ \t]+acceptance criteria\b", re.IGNORECASE)
SECTION_END = re.compile(r"##?[ \t]")
BOX = re.compile(r"[ \t]*[-*+][ \t]+\[[ xX]\][ \t]+\S")
BROKEN_BOX = re.compile("[ \t]*[-*+][ \t]*\\[[ \txX~\u2611\u2705\u2713\u2714\u2717\u2718-]{0,3}\\](?![(\\[:])")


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
    broken = []
    inside = boxed = False
    for number, line in prose_lines(text):
        if inside and SECTION_END.match(line):
            break
        inside = inside or SECTION.match(line) is not None
        if inside and BOX.match(line):
            boxed = True
        elif inside and BROKEN_BOX.match(line):
            broken.append(number)
    return broken or ([] if boxed else [None])
