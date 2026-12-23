import re

NAME = r"(?<![\w$.])([A-Za-z_$][\w$]*)"
BINDING = re.compile(rf"^[ \t]*(?:const|let|var)[ \t]+{NAME}[ \t]*(?::[^=\n]*)?=\s*([^\n]*)", re.M)
ENVIRONMENT = "process.env"
EITHER = r"(?:\|\||\?\?)"
EMPTY = r"(?:\"\"|''|``)"
EMPTY_FALLBACK = re.compile(rf"{EITHER}[ \t]*{EMPTY}")
HANDLED = re.compile(
    rf"{EITHER}[ \t]*{EMPTY}[ \t]*\)?[ \t]*{EITHER}"
    rf"|{EITHER}[ \t]*(?:\"[^\"\n]+\"|'[^'\n]+'|\{{\}}|\[\]|0|false|null)"
    r"|[=!]==?|\.(?:filter|includes|startsWith|endsWith|test)\(|\b(?:parseInt|parseFloat|Number|Boolean)\("
)
TESTS = (
    re.compile(rf"\b(?:expect|assert|assert\.ok|invariant|if)[ \t]*\(\s*!?\s*{NAME}"),
    re.compile(rf"(?:!|&&|\|\|)\s*{NAME}"),
    re.compile(rf"{NAME}(?:\.length\b|\s*(?:[=!]==?|&&|\|\||\?(?!\.)))"),
)


def falls_back(value: str) -> bool:
    """
    Args:
        value: The expression a variable gets.

    Returns:
        Whether it turns a missing environment variable into an empty text
        and handles that text no further.
    """
    return ENVIRONMENT in value and EMPTY_FALLBACK.search(value) is not None and HANDLED.search(value) is None


def unhandled_empty(text: str) -> list:
    """
    Args:
        text: JavaScript or TypeScript source.

    Returns:
        The line of each `const x = process.env.X || ""` whose empty value
        nothing handles: the statement has no second fallback, compares,
        filters, searches and converts nothing, and the file never asks whether the
        name is empty.
    """
    if ENVIRONMENT not in text:
        return []
    found = [binding for binding in BINDING.finditer(text) if falls_back(binding[2])]
    tested = {probe[1] for pattern in TESTS for probe in pattern.finditer(text)} if found else set()
    rows, line, place = [], 1, 0
    for binding in found:
        line, place = line + text.count("\n", place, binding.start(1)), binding.start(1)
        if binding[1] not in tested:
            rows.append(line)
    return rows
