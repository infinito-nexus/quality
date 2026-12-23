import re

EXPRESSION = re.compile(r"\$\{\{([^}]*)|^\s*(?:-\s+)?if:(.*)")
INPUT = re.compile(r"(?<![\w.-])(secrets|vars)\.([A-Za-z_]\w*)")
WORD = re.compile(r"\w+")
COMMENT = "#"


def documented(text: str) -> frozenset:
    return frozenset(WORD.findall(text))


def undocumented(text: str, pages: dict, provided: frozenset) -> list:
    """
    Args:
        text: Content of a workflow.
        pages: `secrets` and `vars` to the documented() names of their
            page; one without a page is not judged.
        provided: The secrets GitHub sets itself.

    Returns:
        The line of each expression or `if:` that reads a secret or a
        variable its page does not name. A comment line reads nothing.
    """
    rows = []
    for row, line in enumerate(text.split("\n"), start=1):
        if line.lstrip().startswith(COMMENT):
            continue
        read = {found for parts in EXPRESSION.findall(line) for part in parts for found in INPUT.findall(part)}
        if any(kind in pages and name not in pages[kind] and name not in provided for kind, name in read):
            rows.append(row)
    return rows
