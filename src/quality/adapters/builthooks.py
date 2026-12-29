from bisect import bisect_right

from quality.adapters.jstokens import Tokens

HOOKS = frozenset({"before", "beforeAll", "beforeEach"})
RUNNERS = frozenset({"it", "test"})
WRITES = ("write", "copy", "compile", "exec", "spawn", "mkdtemp", "transform")
MAKES = ("build", "bundle", "generate", "emit")
PLACES = ("path", "dir", "file", "folder", "name", "url", "root")


def builds(word: str) -> bool:
    """
    Args:
        word: Name of a function.

    Returns:
        True where it says that the function writes, runs or builds, not
        where it says that it returns a place, as `buildPath` does.
    """
    lowered = word.lower()
    if any(verb in lowered for verb in WRITES):
        return True
    return any(verb in lowered for verb in MAKES) and not lowered.endswith(PLACES)


def opens_hook(tokens: Tokens, index: int) -> bool:
    """
    Returns:
        True where the token is a hook that runs before the tests of its
        group, bare or behind `test.` or `it.`, and its call begins.
    """
    if tokens.word(index) not in HOOKS or tokens.sign(index + 1) != "(":
        return False
    return tokens.sign(index - 1) != "." or tokens.word(index - 2) in RUNNERS


def runs(tokens: Tokens, index: int, hook: int) -> bool:
    """
    Returns:
        True where the word at the index builds and is called, or is what
        the hook that opens at `hook` is given to call.
    """
    given = index == hook + 2 and tokens.sign(index + 1) in {")", ","}
    return builds(tokens.word(index)) and (given or tokens.sign(index + 1) == "(")


def building_hooks(tokens: Tokens) -> set:
    """
    Args:
        tokens: A file.

    Returns:
        Index of each hook that writes or builds.
    """
    found = set()
    hooks = []
    depth = 0
    for index in range(len(tokens)):
        sign = tokens.sign(index)
        if opens_hook(tokens, index):
            hooks.append((index, depth))
        elif hooks and tokens.word(index) is not None and runs(tokens, index, hooks[-1][0]):
            found.add(hooks[-1][0])
        depth += (sign == "(") - (sign == ")")
        if hooks and sign == ")" and depth <= hooks[-1][1]:
            hooks.pop()
    return found


def built_groups(text: str) -> list:
    """
    Args:
        text: A JavaScript or TypeScript file.

    Returns:
        Start and end of each block one of whose hooks writes or builds, in
        order and without an overlap. The whole file is such a block for a
        hook in no other.
    """
    tokens = Tokens(text)
    hooks = building_hooks(tokens)
    blocks = [[0, False]]
    spans = []
    for index, token in enumerate(tokens.found):
        if index in hooks:
            blocks[-1][1] = True
        elif tokens.sign(index) == "{":
            blocks.append([token.start(), False])
        elif tokens.sign(index) == "}" and len(blocks) > 1:
            start, built = blocks.pop()
            spans += [(start, token.end())] if built else []
    spans += [(start, len(text)) for start, built in blocks if built]
    return merged(spans)


def merged(spans: list) -> list:
    found = []
    for start, end in sorted(spans):
        if found and start <= found[-1][1]:
            found[-1] = (found[-1][0], max(end, found[-1][1]))
        else:
            found.append((start, end))
    return found


def within(spans: list, place: int) -> bool:
    """
    Args:
        spans: Start and end of ranges, see built_groups().
        place: A place in the same text.

    Returns:
        True where one of the ranges holds the place.
    """
    index = bisect_right(spans, (place, float("inf"))) - 1
    return index >= 0 and place < spans[index][1]
