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
    r"|[=!]==?|\.filter\("
)
TESTS = (
    re.compile(rf"\b(?:expect|assert|assert\.ok|invariant|if)[ \t]*\([ \t]*!?[ \t]*{NAME}"),
    re.compile(rf"(?:!|&&|\|\|)[ \t]*{NAME}"),
    re.compile(rf"{NAME}(?:\.length\b|[ \t]*(?:[=!]==?|&&|\|\||\?(?!\.)))"),
)


def unhandled_empty(text: str) -> list:
    """
    Args:
        text: JavaScript or TypeScript source.

    Returns:
        The line of each `const x = process.env.X || ""` whose empty value
        nothing handles: the statement has no second fallback, compares
        nothing and filters nothing, and the file never asks whether the
        name is empty.
    """
    if ENVIRONMENT not in text:
        return []
    found = [binding for binding in BINDING.finditer(text) if ENVIRONMENT in binding[2] and EMPTY_FALLBACK.search(binding[2]) and not HANDLED.search(binding[2])]
    tested = {probe[1] for pattern in TESTS for probe in pattern.finditer(text)} if found else set()
    rows, line, place = [], 1, 0
    for binding in found:
        line, place = line + text.count("\n", place, binding.start(1)), binding.start(1)
        if binding[1] not in tested:
            rows.append(line)
    return rows
