import re
from posixpath import basename, normpath

from quality.bots.automerge.shell.texts import BRACES, UNSURE

FILE, END = "\0file\0", "\0"
EVERY = "\0every\0"
FIRM = ("/", "$", "~")
OWN_FILE = re.compile(r"\$(\(mktemp\b[^()]*\)|\{GITHUB_(?:OUTPUT|ENV|PATH|STATE|STEP_SUMMARY|EVENT_PATH|SHA|RUN_\w+)\})")
PATTERN = re.compile(rf"[*?\[]|{BRACES.pattern}")
UNKNOWN = re.compile(rf"\$|{UNSURE}|{PATTERN.pattern}")
CLOSING = re.compile(r"[)}\]]")
VAGUE_LIMIT = 64


def place_of(path: str) -> str:
    return FILE + normpath(path)


def may_be(one: str, other: str) -> bool:
    """
    Args:
        one: The place_of() a file.
        other: That of another name.

    Returns:
        Whether a variable, a pattern or braces in one of them may make both the
        same file.
    """
    if UNKNOWN.search(one + other) is None:
        return False
    (start, end), (begin, close) = edges(one), edges(other)
    return (start.startswith(begin) or begin.startswith(start)) and (end.endswith(close) or close.endswith(end))


def edges(place: str) -> tuple:
    """
    Args:
        place: The place_of() a file.

    Returns:
        What its name surely begins and ends with, twice the name when no
        variable is in it that can be any other name. One that is may hold a
        folder, so nothing in front of it is sure.
    """
    path = PATTERN.sub("${}", OWN_FILE.sub(r"\1", place.removeprefix(FILE)).replace(UNSURE, "${}"))
    _before, sign, last = path.rpartition("$")
    after = CLOSING.split(last)[-1] if CLOSING.search(last) else ""
    if sign and "/" not in after:
        return "", after
    name = basename(after if sign else path)
    return name + END, END + name


def named_in(scope, words: list) -> list:
    """
    Args:
        scope: As in filed().
        words: Words of a command, each of which may be the name of a file
            or an option that ends with one.

    Returns:
        The files among them that the script has written.
    """
    longest = max(map(len, scope.writes), default=0) - len(FILE)
    ends = {word[start:] for word in words if word for start in range(max(0, len(word) - longest), len(word))}
    named = ends.union(place_of(word).removeprefix(FILE) for word in words if word)
    return sorted(path for path in named if FILE + path in scope.writes)


def filed(scope, path: str) -> tuple:
    """
    Args:
        scope: What the variables and files hold.
        path: The name of a file.

    Returns:
        Every text the script may have written to it, none when nobody can
        tell what is in it.
    """
    place = place_of(path)
    return scope.texts[place] if place in scope.texts and UNSURE not in place else ()


def keep(scope, path: str, texts: tuple) -> None:
    """
    Args:
        scope: As in filed(); its `writes` count each write to a file, which
            every shell of a script sees, and its `loose` are those that
            another command may write at any time or under another name.
        path: The file a command writes.
        texts: Every text it may write.
    """
    place = place_of(path)
    scope.writes[place] += 1
    if scope.writes[place] == 1:
        alike = alike_to(scope, place)
        scope.loose.update([place, *alike] if alike or EVERY in scope.loose else [])
    scope.texts.update(dict.fromkeys(scope.loose, (UNSURE,)) if place in scope.loose else {place: texts})


def alike_to(scope, place: str) -> list:
    """
    Args:
        scope: As in filed(). Its `vague` are the files with a variable in
            their name, of which VAGUE_LIMIT are compared.
        place: The place_of() a file written for the first time.

    Returns:
        The files written before that may be the same one, all of them past
        the limit. Two without a variable in their names never are.
    """
    vague = UNKNOWN.search(place) is not None
    scope.vague.update([place] if vague else [])
    if len(scope.vague) > VAGUE_LIMIT:
        return [each for each in scope.writes if each != place]
    return [each for each in (scope.writes if vague else scope.vague) if each != place and may_be(each, place)]


def scattered(scope) -> None:
    """
    Args:
        scope: As in keep(), behind a program that may write any file.
    """
    scope.writes.update(list(scope.writes))
    scope.texts.update(dict.fromkeys(scope.writes, (UNSURE,)))


def linked(scope) -> None:
    """
    Args:
        scope: As in keep(), behind a command that gives a file or a folder
            another name. From here on a write to one file may change any
            other, which counts while the job is followed for a commit.
    """
    if scope.unsigned:
        scope.loose.update([EVERY, *scope.writes])
        scope.texts.update(dict.fromkeys(scope.writes, (UNSURE,)))


def renamed(scope, names: list) -> None:
    """
    Args:
        scope: As in filed().
        names: What stands in a file name for a variable nobody knows. It
            gets another value now, and the name is one of another file.
    """
    places = [place for place in scope.writes if any(name in place for name in names)]
    scope.texts.update(dict.fromkeys(places, (UNSURE,)))


def lose(scope, writes: dict) -> None:
    """
    Args:
        scope: As in filed().
        writes: Its `writes` before another shell ran, whose files nobody
            can tell when they are written.
    """
    lost = {place for place, count in scope.writes.items() if writes.get(place) != count}
    scope.texts.update(dict.fromkeys(lost if lost.isdisjoint(scope.loose) else lost | scope.loose, (UNSURE,)))


def loosen(scope, writes: dict) -> None:
    """
    Args:
        scope: As in filed().
        writes: Its `writes` before a command started that runs in the
            background. What that writes may be there at any time.
    """
    scope.loose.update(place for place, count in scope.writes.items() if writes.get(place) != count)
    scope.texts.update(dict.fromkeys(scope.loose, (UNSURE,)))


def moved(scope) -> None:
    """
    Args:
        scope: As in filed(), in a script that goes to another folder: a name
            without one is now another file.
    """
    near = [place for place in scope.writes if not place.removeprefix(FILE).startswith(FIRM)]
    scope.texts.update(dict.fromkeys(near, (UNSURE,)))
