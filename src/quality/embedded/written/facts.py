import re
from collections import Counter, defaultdict
from typing import NamedTuple

WRITTEN = "written program"
MIN_LINES = 2
EXEC_BITS = 0o111
PATH_LIMIT = 100
SCRIPT_START = re.compile(r"\s*(?:#!(?!\s*\[)|<\?php)")
SCRIPT_SUFFIXES = (".sh", ".bash", ".zsh", ".php")


class Scope:
    def __init__(self, rebound: Counter, home: "Scope | None", inherited: bool):
        """
        Args:
            rebound: Names of the file that another scope may assign, shared
                by all its scopes.
            home: The scope of the function it is part of, None when it is a
                function's or the file's own.
            inherited: Whether the scopes inside it see its names; those in a
                Python class body do not.
        """
        self.rebound = rebound
        self.home = self if home is None else home
        self.inherited = inherited
        self.stores = Counter()
        self.values = []
        self.calls = []
        self.inner = []

    def opened(self, function: bool, inherited: bool) -> "Scope":
        """
        Args:
            function: Whether the new scope is a function's.
            inherited: See __init__().

        Returns:
            A new scope inside this one.
        """
        scope = Scope(self.rebound, None if function else self.home, inherited)
        self.inner.append(scope)
        return scope

    def once(self, name: str) -> bool:
        return self.stores[name] == 1 and name not in self.rebound


class Text(NamedTuple):
    script: bool
    filled: int
    lines: int


class Value(NamedTuple):
    text: Text | None
    script_path: bool
    scope: Scope | None


class Write(NamedTuple):
    line: int
    text: Text
    script_path: bool
    path: tuple | None
    executable: bool


UNKNOWN = Value(None, False, None)


def read_text(text: str) -> Text:
    """
    Args:
        text: What a call writes to a file.

    Returns:
        Whether it starts with a shebang or `<?php`, its non-blank lines and
        all its lines.
    """
    filled = sum(1 for line in text.splitlines() if line.strip())
    return Text(SCRIPT_START.match(text) is not None, filled, text.count("\n") + 1)


def script_named(path: str) -> bool:
    return path.lower().endswith(SCRIPT_SUFFIXES)


def is_program(write: Write, executables: set) -> bool:
    """
    Args:
        write: One write.
        executables: The keys of the paths a chmod makes executable.

    Returns:
        True when the text is not blank and starts with a shebang or `<?php`,
        or the file is executable, or the path is a script's and the text has
        two or more non-blank lines.
    """
    text = write.text
    script = text.script or (write.script_path and text.filled >= MIN_LINES)
    return text.filled > 0 and (script or write.executable or write.path in executables)


def hits(writes: list, executables: set) -> list:
    """
    Args:
        writes: The writes of a file, None for a call that is none.
        executables: The keys of the paths a chmod makes executable, None for
            one that cannot be compared.

    Returns:
        (line, name, lines) per write of a program.
    """
    known = executables - {None}
    programs = (write for write in writes if write is not None and is_program(write, known))
    return sorted((write.line, WRITTEN, max(MIN_LINES, write.text.lines)) for write in programs)


def bind(scope: Scope, names: dict, value_of) -> None:
    for name in scope.stores:
        names[name].append(Value(None, False, scope))
    for targets, value in scope.values:
        once = [name for name in targets if scope.once(name)]
        found = Value(*value_of(value, names), scope) if once else UNKNOWN
        for name in once:
            names[name][-1] = found


def resolved(root: Scope, value_of):
    """
    Args:
        root: The scope of a file.
        value_of: Function of an assigned expression and names, giving the
            text and script_path of its Value.

    Yields:
        (scope, names) per scope, an outer one before those inside it. Until
        the next one, names maps each name to the values it has in the scopes
        around, innermost last. A name has a text only when one assignment is
        all that ever stores it.
    """
    root.stores.update(root.rebound)
    names = defaultdict(lambda: [UNKNOWN])
    stack = [(root, False)]
    while stack:
        scope, leaving = stack.pop()
        if leaving:
            for name in scope.stores:
                names[name].pop()
            continue
        bind(scope, names, value_of)
        yield scope, names
        inner = [(each, False) for each in scope.inner]
        stack += [(scope, True), *inner] if scope.inherited else [*inner, (scope, True)]


def variable(name: str, names: dict) -> tuple | None:
    """
    Args:
        name: A name a path is built from.
        names: See resolved().

    Returns:
        The name and the identity of the scope that stores it; None when it
        may stand for two files.
    """
    scope = names[name][-1].scope
    return (name, id(scope)) if scope is None or scope.once(name) else None
