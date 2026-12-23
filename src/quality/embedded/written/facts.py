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
    def __init__(self, home: "Scope | None", inherited: bool):
        """
        Args:
            home: The scope of the function it is part of, None when it is a
                function's or the file's own.
            inherited: Whether the scopes inside it see its names; those in a
                Python class body do not.
        """
        self.home = self if home is None else home
        self.inherited = inherited
        self.stores = Counter()
        self.changes = Counter()
        self.globals = set()
        self.nonlocals = set()
        self.values = []
        self.known = {}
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
        scope = Scope(None if function else self.home, inherited)
        self.inner.append(scope)
        return scope

    def once(self, name: str) -> bool:
        return self.stores[name] == 1

    def value(self, name: str) -> "Value":
        return self.known[name] if name in self.known else Value(None, False, self)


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


def is_program(write: Write, executable: bool) -> bool:
    """
    Args:
        write: One write.
        executable: Whether a chmod makes its path executable.

    Returns:
        True when the text is not blank and starts with a shebang or `<?php`,
        or the file is executable, or the path is a script's and the text has
        two or more non-blank lines.
    """
    text = write.text
    script = text.script or (write.script_path and text.filled >= MIN_LINES)
    return text.filled > 0 and (script or write.executable or executable)


def hits(writes: list, executables: set) -> list:
    """
    Args:
        writes: The writes of a file, None for a call that is none.
        executables: The keys of the paths a chmod makes executable, None for
            one that cannot be compared.

    Returns:
        (line, name, lines) per write of a program. The path that the writes
        of one handle share is compared once, however long it is.
    """
    known = executables - {None}
    found = [write for write in writes if write is not None]
    paths = {id(write.path): write.path for write in found}
    runnable = {key for key, path in paths.items() if path in known}
    programs = (write for write in found if is_program(write, id(write.path) in runnable))
    return sorted((write.line, WRITTEN, max(MIN_LINES, write.text.lines)) for write in programs)


def entered(root: Scope):
    """
    Args:
        root: The scope of a file.

    Yields:
        (scope, names) per scope, an outer one before those inside it. Until
        the next one, names maps each name to the values it has in the scopes
        around, innermost last.
    """
    names = defaultdict(lambda: [UNKNOWN])
    stack = [(root, False)]
    while stack:
        scope, leaving = stack.pop()
        seen = (*scope.stores, *scope.globals)
        if leaving:
            for name in seen:
                names[name].pop()
            continue
        for name in seen:
            names[name].append((root if name in scope.globals else scope).value(name))
        yield scope, names
        inner = [(each, False) for each in scope.inner]
        stack += [(scope, True), *inner] if scope.inherited else [*inner, (scope, True)]


def settle(root: Scope) -> None:
    """
    Args:
        root: The scope of a file. Each change of a name becomes one more
            store of the scope around it that has the name, or of the file
            when none has.
    """
    changes = [
        (names[name][-1].scope or root, name, count)
        for scope, names in entered(root)
        for name, count in scope.changes.items()
    ]
    for owner, name, count in changes:
        owner.stores[name] += count


def resolved(root: Scope, value_of):
    """
    Args:
        root: The scope of a file.
        value_of: Function of an assigned expression and names, giving the
            text and script_path of its Value.

    Yields:
        See entered(). A name has a text only when one assignment is all that
        ever stores it, wherever that assignment stands; what it assigns is
        read by the names of the scope it stands in.
    """
    settle(root)
    for scope, names in entered(root):
        for owner, targets, expression in scope.values:
            once = [name for name in targets if owner.once(name)]
            found = Value(*value_of(expression, names), owner) if once else UNKNOWN
            for name in once:
                owner.known[name] = names[name][-1] = found
    yield from entered(root)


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
