import posixpath
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import accumulate

from quality.adapters.jsbindings import DECLARED, TAKEN, assigned
from quality.adapters.jstokens import CLOSES, OPENS, READS, Tokens

JOINS = frozenset({"join", "resolve", "normalize", "require", "fileURLToPath", "URL"})
OWN_PLACES = frozenset({"__dirname", "__filename"})
MODULE_URL = ["import", "meta", "url"]
OUTPUT = re.compile(r"(?:out|output|dist|build)(?:Path|Dir|Folder)")
NO_NAME = re.compile(r"\s|://|\\")
PARTS = frozenset(",+")
EXTENSION = re.compile(r"[^./]\.[A-Za-z]\w{0,5}\Z")
FILLED = "${"
STAYS = frozenset({"", "."})
HOLE = re.compile(r"\$\{\s*([A-Za-z_$][\w$]*)\s*\}")
CALLED = re.compile(r"\s*(?:\?\s*\.\s*)?(?:<[^;]{0,200}?>\s*)?\(")
ADDRESS = "URL"
CUTS = re.compile(
    r"""(?:split\s*\(\s*(?:["'`]/|(?:path\s*\.\s*)?sep\b)|(?:slice|substring|substr)\s*\(\s*(?!0\s*[,)])"""
    r"""|replace(?:All)?\s*\([^,]{0,200}\.\.|(?:at|charAt|match)\s*\()"""
)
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
    names = named(tokens, folder, snapshot)
    paths = [tokens.expression(index + 2) for index in range(len(tokens)) if tokens.word(index) in READS and tokens.sign(index + 1) == "("]
    return bool(paths) and all(made(tokens, found, folder, names, snapshot) for found in paths)


@dataclass(frozen=True)
class Named:
    """
    Args:
        places: What made() said of each variable of a test, without those
            it only takes out of another value.
        rising: The variables one of whose values goes up a folder.
        glued: Those and the ones that do where a `+` puts them behind a name.
    """

    places: dict
    rising: set
    glued: set


def named(tokens: Tokens, folder: str, snapshot) -> Named:
    """
    Args:
        tokens: A test.
        folder: The folder of the test.
        snapshot: Snapshot holding the tracked files.

    Returns:
        What the test says of its variables. A place is UNKNOWN for one set
        more than once.
    """
    found = assigned(tokens)
    times = Counter(binding.name for binding in found)
    names = Named(dict.fromkeys(unsure(found, times), UNKNOWN), set(), set())
    climbs = {}
    for binding in found:
        rising, glued = climbing(tokens, binding.value, names, climbs)
        names.rising.update([binding.name] if rising else [])
        names.glued.update([binding.name] if glued else [])
        if times[binding.name] == 1 and binding.form == DECLARED:
            names.places[binding.name] = made(tokens, binding.value, folder, names, snapshot)
    return names


def unsure(found: list, times: Counter) -> list:
    """
    Args:
        found: Every Binding of a test.
        times: How often each variable is set.

    Returns:
        The variables whose place depends on more than one declaration.
    """
    return [binding.name for binding in found if times[binding.name] > 1 or binding.form != TAKEN]


def climbing(tokens: Tokens, value: range, names: Named, climbs: dict) -> tuple[bool, bool]:
    """
    Args:
        tokens: A test.
        value: What a variable is set to.
        names: What the test says of the variables set before.
        climbs: What this function said of each value, which it fills.

    Returns:
        Whether the value goes up a folder, and whether it does where a `+`
        puts it behind a name.
    """
    if value not in climbs:
        rising = any(own and leaves(tokens, index, names) for index, _depth, own in traced(tokens, value))
        climbs[value] = rising, rising or (bool(value) and leaves(tokens, value.start, names, glued=True))
    return climbs[value]


def traced(tokens: Tokens, value: range) -> Iterator:
    """
    Args:
        tokens: A test.
        value: Indexes of a path or of a part of one.

    Yields:
        Each index with the number of brackets open in front of it, and
        whether it is a part of the path, not what another function is
        handed.
    """
    depth = 0
    handed = None
    for index in value:
        if handed is None and calls_unknown(tokens, index):
            handed = depth
        yield index, depth, handed is None
        depth += (tokens.sign(index) in OPENS) - (tokens.sign(index) in CLOSES)
        if depth == handed:
            handed = None


def made(tokens: Tokens, value: range, folder: str, names: Named, snapshot) -> str:
    """
    Args:
        tokens: A test.
        value: The Tokens.expression() of a path in it.
        folder: The folder of the test.
        names: What the test says of its variables.
        snapshot: Snapshot holding the tracked files.

    Returns:
        FOLDER where the path lies in a folder a build writes to, FILE where
        it ends in the name of a file no commit holds, else UNKNOWN, as for
        a path that depends on a condition or on what a function returns.
    """
    if any(chooses(tokens, index) for index in value):
        return UNKNOWN
    if below_built(tokens, value, names):
        return FOLDER
    return UNKNOWN if any(calls_unknown(tokens, index) for index in value) else ending(tokens, value, folder, names.places, snapshot)


def ending(tokens: Tokens, value: range, folder: str, places: dict, snapshot) -> str:
    """
    Args:
        tokens: A test.
        value: See made().
        folder: The folder of the test.
        places: See Named.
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
    gone = untracked(tokens, last, folder, snapshot) if tokens.name(last) is not None else holds_file(tokens, last, places)
    return FILE if gone else UNKNOWN


def holds_file(tokens: Tokens, index: int, places: dict) -> bool:
    return tokens.sign(index - 1) != "." and places.get(tokens.word(index)) == FILE


def below_built(tokens: Tokens, value: range, names: Named) -> bool:
    """
    Args:
        tokens: A test.
        value: See made().
        names: See made().

    Returns:
        True where the path names a folder a build writes to and nothing
        behind it, nor the address a `URL` puts below it, leaves or changes
        it. A folder that is only handed to a function does not count, nor
        does one whose place another path takes.
    """
    ends = replacing(tokens, value)
    taken = 0
    calls = [(False, False)]
    for index, _depth, own in traced(tokens, value):
        if own and index > taken and built_folder(tokens, index, names.places):
            return (True, True) not in calls and kept(tokens, range(index + 1, value.stop), names)
        follow(tokens, index, own and leaves(tokens, index, names), calls)
        taken = max(taken, ends[index]) if index in ends else taken
    return False


def replacing(tokens: Tokens, value: range) -> dict:
    """
    Args:
        tokens: A test.
        value: See made().

    Returns:
        Index of the bracket of each call of `resolve` to that of the last
        absolute path it is handed, which takes the place of all before it.
    """
    found, around = {}, []
    for index in value:
        if tokens.sign(index) in OPENS:
            around.append(index)
        elif tokens.sign(index) in CLOSES and around:
            around.pop()
        elif starts_at_root(tokens, index):
            call = argument_of(tokens, index, around)
            if call is not None and tokens.word(call - 1) == "resolve":
                found[call] = index
    return found


def starts_at_root(tokens: Tokens, index: int) -> bool:
    """
    Returns:
        True where the token begins an absolute path. What a method or an
        index makes of a string that does so may be a relative one.
    """
    name = tokens.name(index)
    if name is None:
        return tokens.word(index) in OWN_PLACES
    return name.startswith("/") and not changes(tokens, index + 1)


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


def follow(tokens: Tokens, index: int, climbs: bool, calls: list) -> None:
    """
    Args:
        tokens: A test.
        index: Index of a token of a path.
        climbs: Whether it goes up a folder.
        calls: For each bracket open in front of the token, whether it is
            that of a `URL` and whether something in it climbs; brought
            behind the token.
    """
    calls[-1] = calls[-1][0], calls[-1][1] or climbs
    if tokens.sign(index) in OPENS:
        calls.append((tokens.word(index - 1) == ADDRESS, False))
    elif tokens.sign(index) in CLOSES and len(calls) > 1:
        _call, inside = calls.pop()
        calls[-1] = calls[-1][0], calls[-1][1] or inside


def kept(tokens: Tokens, rest: range, names: Named) -> bool:
    """
    Args:
        tokens: A test.
        rest: The indexes of a path behind the folder it names.
        names: See made().

    Returns:
        False where the path goes up from there, or where a method or an
        index is asked of what holds the folder: of the name itself, or of
        the call or brackets around it. What another function is handed
        does not count.
    """
    level = 0
    for index, depth, own in traced(tokens, rest):
        level = min(level, depth)
        if (own and leaves(tokens, index, names)) or (depth == level and changes(tokens, index)):
            return False
        if depth == level and tokens.sign(index) in PARTS:
            level -= 1
    return True


def leaves(tokens: Tokens, index: int, names: Named, glued: bool = False) -> bool:
    """
    Args:
        tokens: A test.
        index: Index of a token of a path.
        names: See made().
        glued: Whether a `+` puts the token behind a name although none
            stands in front of it here. One behind a slash does not.

    Returns:
        True where the token is a string that goes up a folder or holds an
        escape, which may, or a variable that does, also one that fills a
        template. A part or a member taken out of it is another text.
    """
    if parted(tokens, index):
        return False
    glued = glued or (tokens.sign(index - 1) == "+" and not (tokens.name(index - 2) or "").endswith("/"))
    name = tokens.name(index)
    if name is None:
        return rises(tokens, index, names.glued if glued else names.rising)
    return "\\" in name or climbs_out(name, glued) or filled_up(name, glued, names)


def filled_up(name: str, glued: bool, names: Named) -> bool:
    """
    Args:
        name: See climbs_out().
        glued: See climbs_out().
        names: See made().

    Returns:
        True where a variable that goes up a folder fills a template.
    """
    for hole in HOLE.finditer(name):
        begins = name.endswith("/", 0, hole.start()) or (hole.start() == 0 and not glued)
        if hole[1] in (names.rising if begins else names.glued):
            return True
    return False


def climbs_out(name: str, glued: bool) -> bool:
    """
    Args:
        name: The text of a string in a path.
        glued: Whether a `+` puts it behind a name.

    Returns:
        True where it goes up further than down. What fills a template may
        be no folder, and what ends a name in front of it is none.
    """
    parts = name.split("/")
    if glued and parts[0] != "..":
        parts[0] = ""
    return min(accumulate(-1 if part == ".." else part not in STAYS and FILLED not in part for part in parts)) < 0


def parted(tokens: Tokens, index: int) -> bool:
    """
    Returns:
        True where a member or an index of the token's value is asked for,
        or a method that cuts off how its text begins.
    """
    behind = index + 2 if tokens.sign(index + 1) == "?" and tokens.sign(index + 2) == "." else index + 1
    if tokens.sign(behind) != "." or not called(tokens, behind + 1):
        return tokens.sign(behind) in {".", "["}
    return CUTS.match(tokens.text, tokens.found[behind + 1].start()) is not None


def rises(tokens: Tokens, index: int, rising: set) -> bool:
    return tokens.word(index) in rising and tokens.sign(index - 1) != "." and tokens.sign(index + 1) != "("


def changes(tokens: Tokens, index: int) -> bool:
    """
    Returns:
        True where the token begins the call of a method of what stands
        before it, or opens an index of it.
    """
    return tokens.sign(index) == "[" or (tokens.sign(index) == "." and called(tokens, index + 1))


def called(tokens: Tokens, index: int) -> bool:
    """
    Returns:
        True where the token is a name that is called, also through `?.` or
        with types.
    """
    if tokens.word(index) is None:
        return False
    return tokens.sign(index + 1) == "(" or CALLED.match(tokens.text, tokens.found[index].end()) is not None


def chooses(tokens: Tokens, index: int) -> bool:
    return tokens.sign(index) in {"|", "&"} or (tokens.sign(index) == "?" and tokens.sign(index + 1) != ".")


def built_folder(tokens: Tokens, index: int, places: dict) -> bool:
    word = tokens.word(index)
    if word is None or tokens.sign(index + 1) == "(":
        return False
    if word in places and tokens.sign(index - 1) != ".":
        return places[word] == FOLDER
    return OUTPUT.fullmatch(word) is not None


def calls_unknown(tokens: Tokens, index: int) -> bool:
    """
    Returns:
        True where the token opens an index or the call of a function that
        does not merely join the parts of a path.
    """
    if tokens.sign(index) != "(":
        return tokens.sign(index) == "["
    before = index - 3 if tokens.sign(index - 1) == "." and tokens.sign(index - 2) == "?" else index - 1
    return tokens.word(before) not in JOINS and (tokens.word(before) is not None or tokens.sign(before) in {")", "]"})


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
