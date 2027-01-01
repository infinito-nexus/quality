import ast
import contextlib
import gc
import posixpath
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cached_property

from quality.adapters.pylabels import call_name
from quality.generic.python import parsed

SOURCE_ROOTS = ("", "src/")
TEST_MODULE = re.compile(r"(?:^|/)(?:tests?/|test_[^/]*\.py$|[^/]*_test\.py$|conftest\.py$)")
TEST_FILE = re.compile(r"(?:^|/)(?:test_[^/]*|[^/]*_test)\.py$")
NESTED = (ast.If, ast.Try)
LOOKUP_DEPTH = 6


@dataclass(eq=False)
class Module:
    """
    Args:
        path: Snapshot path of the file.
        package: Dotted package the module lies in.
        functions: Top-level function name to its node.
        classes: Top-level class name to its node.
        imports: Local name to (dotted module, imported name or None).
        assignments: Top-level assignments in source order.
        tree: The parsed file.
    """

    path: str
    package: str
    functions: dict
    classes: dict
    imports: dict
    assignments: list
    tree: ast.Module

    @property
    def test(self) -> bool:
        return TEST_MODULE.search(self.path) is not None

    @cached_property
    def assigned(self) -> dict:
        found = {}
        for node in self.assignments:
            for name in assigned_names(node):
                found.setdefault(name, []).append(node)
        return found

    @cached_property
    def constants(self) -> dict:
        return {}


def package_of(path: str) -> str:
    folder = posixpath.dirname(path)
    for root in SOURCE_ROOTS:
        if root and folder.startswith(root):
            folder = folder[len(root) :]
    return folder.replace("/", ".")


def folders_above(path: str) -> list:
    """
    Args:
        path: Snapshot path of a file.

    Returns:
        Its folder and each one above it below the root, the nearest first,
        each with a slash at its end.
    """
    parts = path.split("/")[:-1]
    return ["/".join(parts[:count]) + "/" for count in range(len(parts), 0, -1)]


def absolute(package: str, node: ast.ImportFrom) -> str:
    if not node.level:
        return node.module or ""
    parts = package.split(".") if package else []
    parts = parts[: len(parts) - node.level + 1] if node.level > 1 else parts
    return ".".join([*parts, *([node.module] if node.module else [])])


def module_alias(alias) -> tuple:
    root = alias.name.split(".")[0]
    return (alias.asname, alias.name) if alias.asname else (root, root)


def imported_names(package: str, node) -> dict:
    if isinstance(node, ast.Import):
        return {local: (dotted, None) for local, dotted in map(module_alias, node.names)}
    base = absolute(package, node)
    return {alias.asname or alias.name: (base, alias.name) for alias in node.names}


def collect(module: Module, statements: list) -> None:
    for node in statements:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            module.functions[node.name] = node
        elif isinstance(node, ast.ClassDef):
            module.classes[node.name] = node
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            module.imports.update(imported_names(module.package, node))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            module.assignments.append(node)
        elif isinstance(node, NESTED):
            collect(module, nested_statements(node))


def nested_statements(node) -> list:
    handlers = [statement for handler in getattr(node, "handlers", []) for statement in handler.body]
    return [*node.body, *handlers, *node.orelse, *getattr(node, "finalbody", [])]


def parsed_alone(text: bytes) -> ast.Module | None:
    """
    Returns:
        What parsed() gives with a stack of its own, so a file read far below
        other calls is not taken for one that nests too deep.
    """
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(parsed, text).result()


@contextlib.contextmanager
def uncollected():
    """
    Returns:
        A block in which Python's cycle collector stands still, for a rule
        that keeps the trees of an Index: each full pass of the collector
        walks all of them, though they hold no cycle and need none.
    """
    running = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if running:
            gc.enable()


class Index:
    """
    Args:
        snapshot: Snapshot whose Python files the index parses on demand.
    """

    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.parsed = {}
        self.lent = {}

    def module(self, path: str) -> Module | None:
        """
        Args:
            path: Snapshot path of a Python file.

        Returns:
            Its parsed module, or None when the file is absent, no text or
            no valid Python.
        """
        if path not in self.snapshot.files:
            return None
        if path not in self.parsed:
            self.parsed[path] = self.parse(path)
        return self.parsed[path]

    def parse(self, path: str) -> Module | None:
        data = self.snapshot.text(path) or b""
        tree = parsed(data) or parsed_alone(data)
        if tree is None:
            return None
        module = Module(path, package_of(path), {}, {}, {}, [], tree)
        collect(module, tree.body)
        return module

    def roots(self, importer: Module) -> tuple:
        return SOURCE_ROOTS

    def find(self, dotted: str, importer: Module) -> Module | None:
        """
        Args:
            dotted: Dotted name of a module.
            importer: Module that imports it.

        Returns:
            The module of the snapshot it means, below one of the roots();
            None for anything outside the snapshot.
        """
        relative = dotted.replace(".", "/")
        for root in self.roots(importer):
            for candidate in (f"{root}{relative}.py", f"{root}{relative}/__init__.py"):
                module = self.module(candidate) if relative else None
                if module is not None:
                    return module
        return None

    def lookup(self, module: Module, name: str, depth: int) -> tuple | None:
        """
        Args:
            module: Module the name is used in.
            name: A top-level name of it.
            depth: Import hops taken so far.

        Returns:
            ("function"|"class", module, node), ("module", module) or
            ("constant", module, name), following imports into other files of
            the snapshot; None for anything outside it.
        """
        if name in module.functions:
            return ("function", module, module.functions[name])
        if name in module.classes:
            return ("class", module, module.classes[name])
        if name in module.imports and depth < LOOKUP_DEPTH:
            return self.imported(module, *module.imports[name], depth)
        if name in module.assigned:
            return ("constant", module, name)
        return None

    def imported(self, importer: Module, dotted: str, name: str | None, depth: int) -> tuple | None:
        target = self.find(dotted, importer)
        if name is None:
            return None if target is None else ("module", target)
        found = None if target is None else self.lookup(target, name, depth + 1)
        if found is None:
            submodule = self.find(f"{dotted}.{name}", importer)
            return None if submodule is None else ("module", submodule)
        return found

    def dotted(self, module: Module, node) -> tuple | None:
        """
        Args:
            module: Module the expression stands in.
            node: An expression.

        Returns:
            What lookup() gives for a name, also behind the modules in front
            of it, as in `kit.Case`; None for any other expression.
        """
        names = spelled_out(node)
        found = ("module", module) if names else None
        for name in names:
            found = self.lookup(found[1], name, 0) if found is not None and found[0] == "module" else None
        return found

    def bases(self, module: Module, cls) -> list:
        targets = [self.lookup(module, call_name(base), 0) for base in cls.bases]
        return [target[1:] for target in targets if target is not None and target[0] == "class" and target[2] is not cls]

    def lineage(self, module: Module, cls) -> list:
        """
        Args:
            module: Module of the class.
            cls: Class definition.

        Returns:
            (module, class) of the class and of each class above it, a base
            before the next one beside it, each once, also in a circle.
        """
        found, waiting = {}, [(module, cls)]
        while waiting:
            holder, owner = waiting.pop()
            if id(owner) not in found:
                found[id(owner)] = (holder, owner)
                waiting += reversed(self.bases(holder, owner))
        return list(found.values())

    def borrowed(self, cls) -> dict:
        """
        Args:
            cls: Class definition.

        Returns:
            Each name its body assigns a dotted name to, as `drive =
            Case.drive` does, to that dotted name, read once.
        """
        if cls not in self.lent:
            statements = [node for node in cls.body if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Attribute)]
            self.lent[cls] = {name: node.value for node in statements for name in assigned_names(node)}
        return self.lent[cls]


class Beside(Index):
    """
    Args:
        index: Index whose parsed modules it shares; this one also finds what
            a test module imports beside itself or in a folder above it,
            where a test runner or the test puts the search path.
    """

    def __init__(self, index: Index):
        super().__init__(index.snapshot)
        self.parsed = index.parsed

    def roots(self, importer: Module) -> tuple:
        return (*SOURCE_ROOTS, *folders_above(importer.path)) if importer.test else SOURCE_ROOTS


def assigned_names(node) -> set:
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    return {name.id for target in targets for name in ast.walk(target) if isinstance(name, ast.Name)}


def spelled_out(node) -> list:
    """
    Args:
        node: An expression.

    Returns:
        The names of a dotted name in order, `kit`, `Case` and `drive` for
        `kit.Case.drive`; none for any other expression.
    """
    names = []
    while isinstance(node, ast.Attribute):
        names.append(node.attr)
        node = node.value
    return [node.id, *reversed(names)] if isinstance(node, ast.Name) else []
