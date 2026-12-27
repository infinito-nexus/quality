from quality.linearglob import (
    ANY,
    CLOSE,
    DOUBLE_STAR,
    OPEN,
    RECURSIVE,
    SEPARATOR,
    STAR,
    Charclass,
    Glob,
    GlobSpec,
)

LEVELS = f"{DOUBLE_STAR}{SEPARATOR}"
ESCAPE = "\\"
WILD = {"*": STAR, "?": ANY}


def member(pattern: str, index: int) -> tuple:
    """
    Args:
        pattern: A pattern.
        index: Index of the next character of a set in it.

    Returns:
        (character, index after it), a backslash before it left out; an
        empty character at the end of the pattern.
    """
    index += pattern[index : index + 1] == ESCAPE
    return pattern[index : index + 1], index + 1


def charset(pattern: str, index: int) -> tuple | None:
    """
    Args:
        pattern: A pattern.
        index: Index after the `[` of a set in it.

    Returns:
        (Charclass, index after its `]`), or None when the set never closes.
        Its first `]` closes it, also right after the `[`, and both ends of a
        range that runs backwards belong to it.
    """
    negate = pattern[index : index + 1] in ("!", "^")
    index += negate
    singles, ranges = "", []
    while index < len(pattern):
        if pattern[index] == CLOSE:
            return Charclass(negate, singles, tuple(ranges)), index + 1
        low, index = member(pattern, index)
        high = low
        if pattern[index : index + 1] == "-" and pattern[index + 1 : index + 2] != CLOSE:
            high, index = member(pattern, index + 1)
            ranges.append((low, high))
        if not low or not high:
            return None
        singles += low + high
    return None


def ruby_glob(pattern: str) -> Glob | None:
    """
    Args:
        pattern: A pattern of Ruby's File.fnmatch.

    Returns:
        What it selects with File::FNM_PATHNAME, for a path without a part
        that starts with a dot, or None when it selects nothing because a set
        in it never closes.
    """
    tokens, index = [SEPARATOR], 0
    while index < len(pattern):
        char = pattern[index]
        if char == OPEN:
            found = charset(pattern, index + 1)
            if found is None:
                return None
            token, index = found
        elif pattern.startswith(LEVELS, index) and tokens[-1] in (SEPARATOR, RECURSIVE):
            token, index = RECURSIVE, index + len(LEVELS)
        elif char in WILD:
            token, index = WILD[char], index + 1
        else:
            token, index = member(pattern, index)
        if token and (token not in (STAR, RECURSIVE) or tokens[-1] is not token):
            tokens.append(token)
    return Glob(False, False, tuple(tokens[1:]))


def ruby_spec(patterns: list) -> GlobSpec:
    return GlobSpec([glob for glob in map(ruby_glob, patterns) if glob])
