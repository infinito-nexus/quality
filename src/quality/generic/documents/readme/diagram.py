import re
from collections.abc import Iterator

LANGUAGE = "mermaid"
QUOTE = '"'
FRAME = re.compile(r"\bsubgraph[ \t]+([\w.-]+)")
CHART = re.compile(r"(?:flowchart|graph)\b[^;]*;?[ \t]*")
WORDLESS = re.compile(r"(?:subgraph|end|style|classDef|class|linkStyle|click|direction|accTitle|accDescr)\b|%%")
TOKEN = re.compile(
    r"\"[^\"]*\""
    r"|\|[^|]*\|"
    r"|(?P<open>[\[({])"
    r"|(?P<close>[\])}])"
    r"|:::[\w-]+"
    r"|(?P<edge>[<xo]?(?:-{2,}|={2,}|-\.+-?|~{3,})(?:>|[xo](?=\s))?|(?<!\.)\.+-(?:>|[xo](?=\s))?)"
    r"|(?P<name>\w+(?:[.-]\w+)*)(?P<arrow>@(?=[<xo]?[-=~]))?"
    r"|(?P<next>;[ \t]*)"
)
HALVES = ("--", "==", "-.")


def boxes(lines: list) -> int:
    """
    Args:
        lines: The lines of a Mermaid diagram.

    Returns:
        How many boxes a flowchart draws, each counted once, the frame around
        a group left out, also where an arrow leads to it. Other kinds of
        diagrams have no boxes to count.
    """
    stated = [line.strip() for line in whole_labels(lines) if line.strip()]
    start = next((index for index, line in enumerate(stated) if CHART.match(line)), None)
    if start is None:
        return 0
    drawn = [CHART.sub("", stated[start], count=1), *stated[start + 1 :]]
    frames = {frame[1] for line in drawn for frame in FRAME.finditer(line)}
    return len(set().union(*map(named, drawn)) - frames)


def whole_labels(lines: list) -> list:
    """
    Args:
        lines: The lines of a Mermaid diagram.

    Returns:
        They, a label in quotes that runs over several of them on one line.
    """
    joined = []
    opened = False
    for line in lines:
        if opened:
            joined[-1].append(line)
        else:
            joined.append([line])
        opened ^= line.count(QUOTE) % 2 == 1
    return [" ".join(parts) for parts in joined]


def outside(line: str) -> Iterator[re.Match]:
    """
    Args:
        line: One line of a flowchart.

    Yields:
        Each match of TOKEN that stands in no bracket.
    """
    depth = 0
    for token in TOKEN.finditer(line):
        if token["open"] or token["close"]:
            depth = max(depth + (1 if token["open"] else -1), 0)
        elif not depth:
            yield token


def named(line: str) -> set:
    """
    Args:
        line: One line of a flowchart.

    Returns:
        The names of the boxes in it. What stands in brackets, in quotes, on
        an arrow or between its two halves is a label, and a statement on
        colours, groups or clicks draws none.
    """
    names = set()
    labelled = False
    drawn = not WORDLESS.match(line)
    for token in outside(line):
        if token["next"]:
            drawn = not WORDLESS.match(line, token.end())
        elif token["edge"]:
            labelled = not labelled and token["edge"].lstrip("<xo") in HALVES
        elif token["name"] and drawn and not labelled and not token["arrow"]:
            names.add(token["name"])
    return names
