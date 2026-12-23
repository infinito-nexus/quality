import ast
import posixpath
import re

MODULE_SUFFIXES = (".py", ".pyi", ".pyw")
PACKAGE_STEM = "/__init__"
SOURCE_FOLDER = "/src"
OFFER = "__all__"
DUNDER = re.compile(r"__\w+__")
COMMENT_OR_CONTINUATION = re.compile(r"#[^\n]*|\\\r?\n")
FROM_IMPORT = re.compile(
    r"(?m)^[ \t]*from[ \t]+(?=[.\w])(\.*)((?:\w[\w.]*)?)[ \t]+import\b[ \t]*(\([^()]*\)|[^\n;(]*)"
)
OWN_SCOPE = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
UNPARSED = (SyntaxError, ValueError, RecursionError, MemoryError)


def module_path(path: str) -> str:
    """
    Args:
        path: A Python file.

    Returns:
        Its path without the suffix, for a package marker its folder, with a
        leading slash.
    """
    return f"/{posixpath.splitext(path)[0]}".removesuffix(PACKAGE_STEM)


def named_imports(data: bytes) -> list:
    """
    Args:
        data: Content of a Python file.

    Returns:
        The leading dots, the module and the list of names of each
        `from module import names`.
    """
    source = COMMENT_OR_CONTINUATION.sub("", data.decode("utf-8-sig", "replace"))
    return [
        (dots, module, [name.split()[0] for name in names.strip("()").split(",") if name.strip()])
        for dots, module, names in FROM_IMPORT.findall(source)
    ]


def read_modules(statement) -> set:
    """
    Args:
        statement: An import of a Python file.

    Returns:
        The modules it reads by their full name; none for a relative one.
    """
    if isinstance(statement, ast.Import):
        return {alias.name for alias in statement.names}
    return set() if statement.level else {statement.module}


def top_level_imports(data: bytes) -> tuple:
    """
    Args:
        data: Content of a Python file.

    Returns:
        The row and the byte column behind each name an import outside every
        function and class binds, mapped to its statement and that name, and
        whether the file states in `__all__` what it offers; empty for a file
        that does not parse.
    """
    try:
        pending = [ast.parse(data)]
    except UNPARSED:
        return {}, False
    found, stated = {}, False
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                found[alias.end_lineno, alias.end_col_offset] = (node, alias.asname or alias.name.split(".")[0])
        elif not isinstance(node, OWN_SCOPE):
            stated = stated or (isinstance(node, ast.Name) and node.id == OFFER and isinstance(node.ctx, ast.Store))
            pending.extend(ast.iter_child_nodes(node))
    return found, stated


class Modules:
    def __init__(self, snapshot):
        """
        Args:
            snapshot: Snapshot whose Python files import one another.
        """
        self.snapshot = snapshot
        self.paths = [path for path in snapshot.paths() if path.endswith(MODULE_SUFFIXES)]
        self.names = {module_path(path) for path in self.paths}
        self.packages = {module_path(path) for path in self.paths if posixpath.splitext(f"/{path}")[0].endswith(PACKAGE_STEM)}
        self.holders = {}
        self.last_roots = (None, set())
        self.statements = {}
        for name in self.names:
            self.hold(name)

    def hold(self, name: str) -> None:
        while name:
            folder, _, last = name.rpartition("/")
            holding = self.holders.setdefault(last, set())
            if folder in holding:
                return
            holding.add(folder)
            name = folder

    def roots(self, folder: str) -> set:
        """
        Args:
            folder: Folder of an importing file with a leading slash, "" for
                the root.

        Returns:
            The folders an absolute import there can start from: the root,
            each folder on the way that is no package, and the `src` beside
            each of them. Only the last answer is kept: in a deep tree all of
            them together outgrow the files.
        """
        if self.last_roots[0] != folder:
            parts = folder.split("/")
            above = {"/".join(parts[:count]) for count in range(1, len(parts) + 1)}
            places = (above - self.packages) | {""}
            self.last_roots = (folder, places | {f"{place}{SOURCE_FOLDER}" for place in places})
        return self.last_roots[1]

    def targets(self, folder: str, dots: str, module: str) -> set:
        """
        Args:
            folder: Folder of the importing file, as for roots().
            dots: The leading dots of the module.
            module: The module after its dots.

        Returns:
            Every module_path() of the snapshot the import can mean.
        """
        below = "".join(f"/{part}" for part in module.split(".") if part)
        if dots:
            parts = folder.split("/")
            starts = {"/".join(parts[: max(len(parts) - len(dots) + 1, 0)])}
        else:
            starts = self.holders.get(module.partition(".")[0], set()) & self.roots(folder)
        return {f"{start}{below}" for start in starts} & self.names

    def passed_on(self) -> dict:
        """
        Returns:
            The module_path() and the name of everything a Python file imports
            by name from another one, mapped to the modules it is imported
            from as those files write them.
        """
        self.snapshot.export(self.paths)
        found = {}
        for path in self.paths:
            folder = posixpath.dirname(f"/{path}").rstrip("/")
            for dots, module, names in named_imports(self.snapshot.data(path)):
                sources = self.targets(folder, dots, module) - {module_path(path)}
                for taken in ((source, name) for source in sources for name in names):
                    found.setdefault(taken, set()).add(f"{dots}{module}")
        return found

    def package_part(self, path: str, statement, name: str) -> bool:
        """
        Args:
            path: A Python file.
            statement: An import in it.
            name: A name it binds.

        Returns:
            Whether a package marker takes the name from its own package,
            which offers it to the outside.
        """
        package = module_path(path)
        if package not in self.packages or not isinstance(statement, ast.ImportFrom):
            return False
        sources = self.targets(package, "." * statement.level, statement.module or "")
        return any(source.startswith(f"{package}/") or f"{package}/{name}" in self.names for source in sources)

    def offers(self, path: str, end: tuple, taken: dict) -> bool:
        """
        Args:
            path: A Python file.
            end: Row and column behind a name an import in it binds.
            taken: The passed_on() of the snapshot.

        Returns:
            Whether another file imports the name from there or a package
            marker offers it: any name without `__all__`, and beside `__all__`
            only the likes of `__author__`, which no `__all__` lists. Never for
            an import inside a function or class. A module that reads the
            library of its own name is not where another file finds that
            library.
        """
        if path not in self.statements:
            self.statements[path] = top_level_imports(self.snapshot.data(path))
        found, stated = self.statements[path]
        if end not in found:
            return False
        statement, name = found[end]
        takers = taken.get((module_path(path), name), set()) - read_modules(statement)
        unlisted = not stated or DUNDER.fullmatch(name) is not None
        return bool(takers) or (unlisted and self.package_part(path, statement, name))
