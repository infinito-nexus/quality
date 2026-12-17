import re

REDIRECT = re.compile(rb"[0-9]*(?:&>>?|[<>]+&?[0-9-]*)")
GROUP = re.compile(rb"\$?\([^()]*\)|`[^`]*`")
PARENS = re.compile(rb"[()]")


def simple_command(tail: bytes) -> bytes:
    """
    Args:
        tail: The end of a view.

    Returns:
        The tail with redirections blanked and every group, `( )`, `$( )` or
        a pair of backticks, replaced by `_`, as replacing the innermost
        groups until none is left does, in time linear in the tail: only the
        first round can pair backticks, since a backtick it leaves has none
        after it, so every round after it closes parentheses alone and one
        pass over them does all of those rounds.
    """
    tail = GROUP.sub(b"_", REDIRECT.sub(b" ", tail))
    kept, position = [], 0
    for start, end in outer_groups(tail):
        kept += [tail[position:start], b"_"]
        position = end
    kept.append(tail[position:])
    return b"".join(kept)


def outer_groups(tail: bytes) -> list:
    """
    Args:
        tail: Text without a pair of backticks.

    Returns:
        (start, end) of every pair of parentheses no other pair holds, in
        order, with the `$` right before it.
    """
    opened, groups = [], []
    for paren in PARENS.finditer(tail):
        if paren.group() == b"(":
            opened.append(paren.start())
            continue
        if not opened:
            continue
        start = opened.pop()
        while groups and groups[-1][0] > start:
            groups.pop()
        groups.append((start - (tail[start - 1 : start] == b"$"), paren.end()))
    return groups
