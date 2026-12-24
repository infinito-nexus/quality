import ast
import functools
import re
import unicodedata

from quality.generic.python import parsed
from quality.generic.python.bindings import contested, offered
from quality.generic.python.origins import Origins

VERIFY = "verify"


def open_argument(call: ast.Call) -> int | None:
    """
    Args:
        call: A call of a function that runs its first argument.

    Returns:
        Its line, None where that argument is a string literal or is
        missing. Without a positional argument every keyword counts.
    """
    given = call.args[:1] or [item.value for item in call.keywords]
    return call.func.lineno if any(not isinstance(item, ast.Constant) or not isinstance(item.value, str) for item in given) else None


def unverified(call: ast.Call) -> int | None:
    """
    Args:
        call: A call of a function that opens a TLS connection.

    Returns:
        The line of its `verify=False`, None without one.
    """
    rows = [item.lineno for item in call.keywords if item.arg == VERIFY and isinstance(item.value, ast.Constant) and item.value.value is False]
    return rows[0] if rows else None


def anyhow(call: ast.Call) -> int:
    return call.func.lineno


CONDITIONS = {"open_argument": open_argument, "unverified": unverified, "always": anyhow}


def words(calls: dict) -> re.Pattern:
    """
    Args:
        calls: Condition to the full dotted names of the functions it judges.

    Returns:
        What a file must hold for one of them to be called there.
    """
    found = {VERIFY if condition == "unverified" else name.rpartition(".")[2] for condition, names in calls.items() for name in names}
    return re.compile(rf"\b(?:{'|'.join(sorted(found))})\b")


def dotted(function: ast.expr) -> tuple:
    """
    Args:
        function: What a call calls.

    Returns:
        The name it starts with and the rest behind it with its dots, None
        and nothing where it starts with another expression.
    """
    parts = []
    while isinstance(function, ast.Attribute):
        parts.append(f".{function.attr}")
        function = function.value
    return (function.id, "".join(reversed(parts))) if isinstance(function, ast.Name) else (None, "")


@functools.lru_cache(maxsize=1)
def tree_of(source: str) -> ast.Module | None:
    """
    Args:
        source: Text of a Python file.

    Returns:
        See parsed(); the tree of the last file stays, since several rules
        ask for it in turn.
    """
    return parsed(source)


def contested_calls(source: str, calls: dict, names_max: int) -> list | None:
    """
    Args:
        source: Text of a Python file.
        calls: Condition of CONDITIONS to the full dotted names of the
            functions it judges, such as `os.system`.
        names_max: Most contested names to follow in one file.

    Returns:
        The line of each call that meets its condition and goes through a
        name the file binds more than once, which ruff resolves to nothing.
        None where the file cannot be judged: the running Python does not
        parse it or it has more such names.
    """
    text = source if source.isascii() else unicodedata.normalize("NFKC", source)
    if not words(calls).search(text):
        return []
    tree = tree_of(source)
    if tree is None:
        return None
    wanted = {name: CONDITIONS[condition] for condition, names in calls.items() for name in names}
    offers = offered(wanted)
    names = contested(tree, wanted, offers)
    if len(names) > names_max:
        return None
    return sorted(judged_rows(Origins(tree, names, wanted, offers), wanted)) if names else []


def judged_rows(origins: Origins, wanted: dict) -> set:
    rows = set()
    for call, place in origins.calls:
        name, rest = dotted(call.func)
        for meant in {f"{origin}{rest}" for origin in origins.of(name, place)} & wanted.keys():
            row = wanted[meant](call)
            if row is not None:
                rows.add(row)
    return rows
