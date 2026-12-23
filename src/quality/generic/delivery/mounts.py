import posixpath
import re

from quality.generic.delivery.tree import Tree, above

LONGEST_PATH = 4096
MOST_SOURCES = 1000
VARIABLE = re.compile(r"\$(?:\{(\w+)[^${}]*\}|(\w+))")
ASSIGNMENT = re.compile(r"^(?:export[ \t]+)?(\w+)=[ \t]*+(?:\"([^\"\n]*)\"|'([^'\n]*)'|(?![\"'])([^\n]*))", re.MULTILINE)
COMMENT = re.compile(r"(?:^|\s)#")


def value_of(name: str, tables: list) -> str:
    return next((table[name] for table in tables if name in table), "$")


def expanded(source: str, tables: list) -> str | None:
    """
    Args:
        source: A bind source as the compose file writes it.
        tables: Variable names to values, the table that wins first.

    Returns:
        The source with its variables filled in, or None when a table names
        one of them nowhere, a value holds a variable of its own or the
        path is longer than any file system takes.
    """
    if len(source) > LONGEST_PATH:
        return None
    names = [braced or plain for braced, plain in VARIABLE.findall(source)]
    values = {name: value_of(name, tables) for name in names}
    if len(source) + sum(len(values[name]) for name in names) > LONGEST_PATH:
        return None
    text = VARIABLE.sub(lambda found: values[found[1] or found[2]], source)
    return None if "$" in text else text


def assigned(text: str) -> dict:
    """
    Args:
        text: Content of an env file.

    Returns:
        Each variable to its value: a quoted one up to its closing quote,
        any other one up to a `#` behind a blank.
    """
    return {name: double or single or COMMENT.split(plain, maxsplit=1)[0].strip() for name, double, single, plain in ASSIGNMENT.findall(text)}


def variables(folder: str, env_files: list, tree: Tree, known: dict) -> list:
    """
    Args:
        folder: Folder of a compose file.
        env_files: Names of the files that set its variables, the one that
            wins first.
        tree: The Tree it is part of.
        known: Path of an env file to its assigned(), filled in here.

    Returns:
        The variables of each env file in the folder and the folders above.
    """
    paths = [posixpath.join(place, name) for place in above(folder) for name in env_files]
    for path in paths:
        if path not in known:
            known[path] = assigned(tree.text(path))
    return [known[path] for path in paths if known[path]]


def missing_sources(sources: list, folder: str, tables: list, tree: Tree) -> list:
    """
    Args:
        sources: (line, source) per bind mount of a compose file.
        folder: Folder of the file.
        tables: The variables() of the folder.
        tree: The Tree it is part of.

    Returns:
        The line of each relative source that is accounted for from neither
        the folder of the file nor a folder above it, since a compose
        project may start in each of them. The first MOST_SOURCES missing
        ones count.
    """
    places = above(folder)
    rows = []
    for row, source in sources:
        path = expanded(source, tables)
        if path is None or not path.startswith("."):
            continue
        if not any(tree.accounted(posixpath.normpath(posixpath.join(place, path))) for place in places):
            rows.append(row)
            if len(rows) == MOST_SOURCES:
                break
    return sorted(set(rows))
