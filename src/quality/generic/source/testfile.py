import ast

from quality.generic.python import last_name, parsed, statements
from quality.generic.source.unused import FUNCTIONS, read_names

FUNCTION_PREFIX = "test"
CLASS_PREFIX = "Test"
LOADER = "load_tests"
NAMESPACES = frozenset({"globals", "locals", "vars", "setattr"})
WHOLE_TEST = "runTest"
FEATURES = "scenarios"
STAR = "*"
BARE_BASES = {"TestCase", "IsolatedAsyncioTestCase", "AsyncTestCase", "object", "ABC", "Protocol"}


def empty_test_file(text: str) -> list:
    """
    Args:
        text: Python source of a file named `test_*.py`.

    Returns:
        [1] where no test runner finds a test in it, else nothing. A file
        that hands its `globals()` on, or calls the `scenarios()` of
        pytest-bdd, may receive its tests there, and one that does not parse
        is another rule's finding.
    """
    tree = parsed(text)
    if tree is None:
        return []
    nodes, empty = statements(tree.body), set()
    for node in sorted((node for node in nodes if isinstance(node, ast.ClassDef)), key=lambda node: node.lineno):
        if not holds_tests(node, empty):
            empty.add(node.name)
    found = any(declares_test(node, empty) for node in nodes) or takes_tests(tree, nodes, text) or hands_namespace_on(tree)
    return [] if found else [1]


def holds_tests(node: ast.ClassDef, empty: set) -> bool:
    """
    Args:
        node: A class.
        empty: Names of the classes before it that hold no tests.

    Returns:
        Whether a runner that takes the class finds a test in it: one of
        its own, or one a base brings along that is neither a bare
        `TestCase` nor among the empty ones.
    """
    if any(names_test(item) or isinstance(item, ast.ClassDef) and holds_tests(item, empty) for item in statements(node.body)):
        return True
    return any(name is None or (name not in BARE_BASES and name not in empty) for name in map(last_name, node.bases))


def names_test(node: ast.stmt) -> bool:
    """
    Args:
        node: A statement of a module or class.

    Returns:
        Whether it binds a name such as `test_total` by a function or an
        assignment.
    """
    if isinstance(node, FUNCTIONS):
        return node.name.startswith(FUNCTION_PREFIX) or node.name == WHOLE_TEST
    return any(name.startswith(FUNCTION_PREFIX) for name in assigned(node))


def assigned(node: ast.stmt) -> list:
    """
    Args:
        node: A statement.

    Returns:
        The names an assignment binds to its whole value, none for another
        statement.
    """
    targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) and node.value else []
    return [target.id for target in targets if isinstance(target, ast.Name)]


def declares_test(node: ast.stmt, empty: set) -> bool:
    """
    Args:
        node: A module-level statement.
        empty: Names of the classes that hold no tests.

    Returns:
        Whether it is a test function, a class with tests that a runner
        takes by its name or its bases, or a name bound to either.
    """
    if isinstance(node, ast.ClassDef):
        return node.name not in empty and (node.name.startswith(CLASS_PREFIX) or bool(node.bases))
    if isinstance(node, FUNCTIONS) and node.name == LOADER:
        return True
    return names_test(node) or any(name.startswith(CLASS_PREFIX) for name in assigned(node))


def takes_tests(tree: ast.Module, nodes: list, text: str) -> bool:
    """
    Args:
        tree: A module.
        nodes: Its module-level statements.
        text: Its source.

    Returns:
        Whether it imports tests: everything of a module, or a name such as
        `test_total` or `TestTotal` that it does not read itself, so the
        import is there for the runner.
    """
    names = [alias.asname or alias.name for node in nodes if isinstance(node, ast.ImportFrom) for alias in node.names]
    taken = {name for name in names if name.startswith((FUNCTION_PREFIX, CLASS_PREFIX))} - BARE_BASES
    return STAR in names or bool(taken) and not taken <= read_names(tree, text)


def hands_namespace_on(tree: ast.Module) -> bool:
    names = (last_name(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call))
    return any(name in NAMESPACES or name == FEATURES for name in names)
