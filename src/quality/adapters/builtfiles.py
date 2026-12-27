import posixpath
import re
from bisect import bisect_right
from collections import Counter
from itertools import accumulate

from quality.adapters.jstokens import CLOSES, DECLARES, OPENS, READS, Tokens

HOOKS = frozenset({"before", "beforeAll", "beforeEach"})
RUNNERS = frozenset({"it", "test"})
WRITES = ("write", "copy", "compile", "exec", "spawn", "mkdtemp", "transform")
MAKES = ("build", "bundle", "generate", "emit")
PLACES = ("path", "dir", "file", "folder", "name", "url", "root")
JOINS = frozenset({"join", "resolve", "normalize", "require", "fileURLToPath", "URL"})
OWN_PLACES = frozenset({"__dirname", "__filename"})
MODULE_URL = ["import", "meta", "url"]
OUTPUT = re.compile(r"(?:out|output|dist|build)(?:Path|Dir|Folder)")
NO_NAME = re.compile(r"\s|://|\\")
COMBINES = frozenset("+&|?")
COMPARES = ("!", "<", ">")
PARTS = frozenset(",+")
EXTENSION = re.compile(r"[^./]\.[A-Za-z]\w{0,5}\Z")
FILLED = "${"
STAYS = frozenset({"", "."})
FOLDER = "folder"
FILE = "file"
UNKNOWN = ""


def reads_built(text: str, path: str, snapshot) -> bool:
    """
    Args:
        text: A JavaScript or TypeScript test, from its call to its end.
        path: The file that holds it.
        snapshot: Snapshot holding the file.

    Returns:
        True where the test itself reads files and the path of each read lies
        in a folder named like `outputPath` or ends in the name of a file no
        commit holds.
    """
    tokens = Tokens(text)
    folder = posixpath.dirname(path)
    variables = assigned(tokens)
    times = Counter(name for name, _value in variables)
    values = dict.fromkeys(times, UNKNOWN)
    for name, value in variables:
        if times[name] == 1:
            values[name] = made(tokens, value, folder, values, snapshot)
    paths = [tokens.expression(index + 2) for index in range(len(tokens)) if tokens.word(index) in READS and tokens.sign(index + 1) == "("]
    return bool(paths) and all(made(tokens, found, folder, values, snapshot) for found in paths)


def assigned(tokens: Tokens) -> list:
    """
    Args:
        tokens: A test.

    Returns:
        Name and Tokens.expression() of each variable it declares with a
        value, and the name alone again for each later assignment.
    """
    found = []
    for index in range(len(tokens)):
        if tokens.word(index) in DECLARES and tokens.word(index + 1) is not None:
            equals = index + 4 if tokens.sign(index + 2) == ":" else index + 2
            if tokens.sign(equals) == "=":
                found.append((tokens.word(index + 1), tokens.expression(equals + 1)))
        elif tokens.word(index) is not None and tokens.word(index - 1) not in DECLARES and assigns(tokens, index + 1):
            found.append((tokens.word(index), range(0)))
    return found


def assigns(tokens: Tokens, index: int) -> bool:
    while tokens.sign(index) in COMBINES:
        index += 1
    if tokens.sign(index) != "=" or tokens.sign(index + 1) == "=":
        return False
    return not tokens.text.endswith(COMPARES, 0, tokens.found[index].start())


def made(tokens: Tokens, value: range, folder: str, values: dict, snapshot) -> str:
    """
    Args:
        tokens: A test.
        value: The Tokens.expression() of a path in it.
        folder: The folder of the test.
        values: What this function said of each variable of the test.
        snapshot: Snapshot holding the tracked files.

    Returns:
        FOLDER where the path lies in a folder a build writes to, FILE where
        it ends in the name of a file no commit holds, else UNKNOWN, as for
        a path that depends on a condition or on what a function returns.
    """
    if any(chooses(tokens, index) for index in value):
        return UNKNOWN
    if below_built(tokens, value, values):
        return FOLDER
    return UNKNOWN if any(calls_unknown(tokens, index) for index in value) else ending(tokens, value, folder, values, snapshot)


def ending(tokens: Tokens, value: range, folder: str, values: dict, snapshot) -> str:
    """
    Args:
        tokens: A test.
        value: See made().
        folder: The folder of the test.
        values: See made().
        snapshot: Snapshot holding the tracked files.

    Returns:
        What made() says of the last part of the path.
    """
    parts = [index for index in value if tokens.sign(index) is None]
    if [tokens.word(index) for index in parts[-3:]] == MODULE_URL:
        parts = parts[:-3]
    if not parts:
        return UNKNOWN
    last = parts[-1]
    if tokens.name(last) is not None:
        return FILE if untracked(tokens, last, folder, snapshot) else UNKNOWN
    known = tokens.word(last) in values and tokens.sign(last - 1) != "."
    return values[tokens.word(last)] if known else UNKNOWN


def below_built(tokens: Tokens, value: range, values: dict) -> bool:
    """
    Args:
        tokens: A test.
        value: See made().
        values: See made().

    Returns:
        True where the path names a folder a build writes to and nothing
        behind it leaves or changes it. A folder that is only handed to a
        function does not count.
    """
    depth = 0
    handed = None
    for index in value:
        if handed is None and calls_unknown(tokens, index):
            handed = depth
        elif handed is None and built_folder(tokens, index, values):
            return kept(tokens, range(index + 1, value.stop)) and not replaced(tokens, value, index)
        depth += (tokens.sign(index) in OPENS) - (tokens.sign(index) in CLOSES)
        if depth == handed:
            handed = None
    return False


def replaced(tokens: Tokens, value: range, folder: int) -> bool:
    """
    Args:
        tokens: A test.
        value: See made().
        folder: Index of the folder the path names.

    Returns:
        True where a call of `resolve` around the folder is handed an
        absolute path behind it, which takes its place.
    """
    around = []
    for index in value:
        if tokens.sign(index) in OPENS:
            around.append(index)
        elif tokens.sign(index) in CLOSES and around:
            around.pop()
        elif index > folder and starts_at_root(tokens, index):
            call = argument_of(tokens, index, around)
            if call is not None and call < folder and tokens.word(call - 1) == "resolve":
                return True
    return False


def starts_at_root(tokens: Tokens, index: int) -> bool:
    name = tokens.name(index)
    return tokens.word(index) in OWN_PLACES if name is None else name.startswith("/")


def argument_of(tokens: Tokens, index: int, around: list) -> int | None:
    """
    Args:
        tokens: A test.
        index: Index of a token.
        around: Index of each bracket open around it.

    Returns:
        The bracket of the call that has a later argument begin with the
        token, also as the first part of a path joined there; None without.
    """
    if tokens.sign(index - 1) == ",":
        return around[-1] if around else None
    inner = around[-1:] == [index - 1] and tokens.word(index - 2) in {"join", "normalize", "resolve"}
    start = index - 4 if inner and tokens.sign(index - 3) == "." else index - 2
    return around[-2] if inner and len(around) > 1 and tokens.sign(start - 1) == "," else None


def kept(tokens: Tokens, rest: range) -> bool:
    """
    Args:
        tokens: A test.
        rest: The indexes of a path behind the folder it names.

    Returns:
        False where the path goes up from there, or where a method or an
        index is asked of what holds the folder: of the name itself, or of
        the call or brackets around it. What another function is handed
        does not count.
    """
    depth = level = 0
    handed = None
    for index in rest:
        if departs(tokens, index, handed is None, depth == level):
            return False
        if depth == level and tokens.sign(index) in PARTS:
            level -= 1
        if handed is None and calls_unknown(tokens, index):
            handed = depth
        depth += (tokens.sign(index) in OPENS) - (tokens.sign(index) in CLOSES)
        level = min(level, depth)
        handed = None if depth == handed else handed
    return True


def departs(tokens: Tokens, index: int, own: bool, held: bool) -> bool:
    """
    Args:
        tokens: A test.
        index: Index of a token behind a folder a path names.
        own: True where the token is a part of the path, not what another
            function is handed.
        held: True where what stands before the token holds the folder.

    Returns:
        True where the path is no longer below the folder from there on.
    """
    return (own and leaves(tokens, index)) or (held and changes(tokens, index))


def leaves(tokens: Tokens, index: int) -> bool:
    """
    Returns:
        True where the token is a string that goes up further than down or
        holds an escape, which may. What fills a template may be no folder,
        and what a `+` puts behind a name without a slash is none.
    """
    name = tokens.name(index)
    if name is None:
        return False
    parts = name.split("/")
    if tokens.sign(index - 1) == "+":
        parts[0] = ""
    steps = accumulate(-1 if part == ".." else part not in STAYS and FILLED not in part for part in parts)
    return "\\" in name or min(steps) < 0


def changes(tokens: Tokens, index: int) -> bool:
    """
    Returns:
        True where the token begins the call of a method of what stands
        before it, or opens an index of it.
    """
    return tokens.sign(index) == "[" or (tokens.sign(index) == "." and tokens.sign(index + 2) == "(")


def chooses(tokens: Tokens, index: int) -> bool:
    return tokens.sign(index) in {"|", "&"} or (tokens.sign(index) == "?" and tokens.sign(index + 1) != ".")


def built_folder(tokens: Tokens, index: int, values: dict) -> bool:
    word = tokens.word(index)
    if word is None or tokens.sign(index + 1) == "(":
        return False
    if word in values and tokens.sign(index - 1) != ".":
        return values[word] == FOLDER
    return OUTPUT.fullmatch(word) is not None


def calls_unknown(tokens: Tokens, index: int) -> bool:
    """
    Returns:
        True where the token opens an index or the call of a function that
        does not merely join the parts of a path.
    """
    if tokens.sign(index) != "(":
        return tokens.sign(index) == "["
    return tokens.word(index - 1) not in JOINS and (tokens.word(index - 1) is not None or tokens.sign(index - 1) in {")", "]"})


def untracked(tokens: Tokens, index: int, folder: str, snapshot) -> bool:
    """
    Args:
        tokens: A test.
        index: Index of the string its path ends in.
        folder: The folder of the test.
        snapshot: Snapshot holding the tracked files.

    Returns:
        Whether the string names a file no commit holds: a name right behind
        `__dirname` in the folder of the test, any other by its last part.
        False where a template or a `+` completes that part, or where it holds an escape.
    """
    name = tokens.name(index).removeprefix("./")
    last = posixpath.basename(name)
    completed = FILLED in last or (tokens.sign(index - 1) == "+" and "/" not in name)
    if completed or NO_NAME.search(name) or not EXTENSION.search(last):
        return False
    if name == last and tokens.sign(index - 1) == "," and tokens.word(index - 2) == "__dirname":
        return posixpath.join(folder, last) not in snapshot.tracked
    return last not in snapshot.basenames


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
