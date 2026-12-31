import ast
import posixpath

from quality import QualityError
from quality.adapters.pychecks import DIFFERENT, POSITIVE, Analyzer, classify
from quality.adapters.pylabels import (
    EMPTY,
    OTHER,
    PATH,
    TEMP,
    TEMP_NAME,
    TEXT,
    call_name,
)
from quality.adapters.pymodules import (
    TEST_FILE,
    Index,
    Module,
    assigned_names,
    uncollected,
)
from quality.adapters.pyprogram import Program, Scope, parameters
from quality.adapters.pytaint import Names
from quality.gate import code_hit
from quality.generic.python.bindings import defaults

PATCHES = ("patch", "mock")
MARKS = "pytestmark"


def fixture(node) -> bool:
    return any("fixture" in ast.unparse(item) for item in node.decorator_list)


def spelled(node) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def taken_as(node) -> str:
    """
    Args:
        node: A fixture.

    Returns:
        The name a test takes it by: `name=` of its decorator, else its own.
    """
    calls = [call for call in node.decorator_list if isinstance(call, ast.Call) and "fixture" in ast.unparse(call.func)]
    given = [item.value for call in calls for item in call.keywords if item.arg == "name"]
    return given[0].value if given and spelled(given[0]) else node.name


def fixtures(functions) -> dict:
    """
    Args:
        functions: Function definitions of a module or a class.

    Returns:
        The name of each fixture among them, as taken_as() gives it, to the
        fixture.
    """
    return {taken_as(node): node for node in functions if fixture(node)}


def methods(cls) -> list:
    return [node for node in cls.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]


def marks(statements: list) -> list:
    """
    Args:
        statements: Statements of a module or a class.

    Returns:
        The marks its `pytestmark` puts on each of its tests.
    """
    found = []
    for node in statements:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and MARKS in assigned_names(node):
            found += node.value.elts if isinstance(node.value, (ast.List, ast.Tuple)) else [node.value]
    return found


def parametrized(names) -> list:
    if spelled(names):
        return [name.strip() for name in names.value.split(",")]
    if isinstance(names, (ast.List, ast.Tuple)):
        return [item.value for item in names.elts if isinstance(item, ast.Constant)]
    return []


def tests(module: Module) -> list:
    found = [(None, node) for name, node in module.functions.items() if name.startswith("test")]
    for cls in module.classes.values():
        found += [(cls, node) for node in methods(cls) if node.name.startswith("test")]
    return found


def patched(function) -> bool:
    return any(call_name(item.func if isinstance(item, ast.Call) else item) in PATCHES for item in function.decorator_list)


class Tests(Program):
    def __init__(self, index: Index):
        super().__init__(index)
        self.own_fixtures = {}
        self.marked = {}
        self.fixture_owners = {}
        self.known_fixtures = {}
        self.class_names = set()

    def owners(self, module: Module) -> list:
        """
        Args:
            module: A test module.

        Returns:
            The modules whose fixtures its tests may take, itself first, then
            each conftest.py from its folder up.
        """
        if module.path not in self.fixture_owners:
            folders = [posixpath.dirname(module.path)]
            while folders[-1]:
                folders.append(posixpath.dirname(folders[-1]))
            found = [self.index.module(posixpath.join(folder, "conftest.py")) for folder in folders]
            self.fixture_owners[module.path] = [module, *(owner for owner in found if owner is not None)]
        return self.fixture_owners[module.path]

    def held_fixtures(self, module: Module) -> dict:
        """
        Returns:
            The scope and the node of each of the fixtures() of the module,
            read once.
        """
        if module not in self.own_fixtures:
            self.own_fixtures[module] = {name: (Scope(module, None, 1), node) for name, node in fixtures(module.functions.values()).items()}
        return self.own_fixtures[module]

    def class_fixtures(self, module: Module, cls) -> dict:
        """
        Args:
            module: The module of the class.
            cls: A class.

        Returns:
            The scope and the node of each of its fixtures(), without those
            of a class above it, read once.
        """
        if cls not in self.own_fixtures:
            self.own_fixtures[cls] = {name: (Scope(module, cls, 1), node) for name, node in fixtures(methods(cls)).items()}
        return self.own_fixtures[cls]

    def may_hold(self, module: Module, cls, name: str) -> bool:
        """
        Args:
            module: The module of the class.
            cls: A class.
            name: A parameter of one of its tests.

        Returns:
            Whether any class read so far, this one and those above it among
            them, has a fixture of that name. Each class is read once.
        """
        waiting = [(module, cls)]
        while waiting:
            holder, owner = waiting.pop()
            if owner not in self.own_fixtures:
                self.class_names.update(self.class_fixtures(holder, owner))
                waiting += self.index.bases(holder, owner)
        return name in self.class_names

    def is_fixture(self, node) -> bool:
        if node not in self.known_fixtures:
            self.known_fixtures[node] = fixture(node)
        return self.known_fixtures[node]

    def fixture_of(self, module: Module, cls, name: str) -> tuple | None:
        """
        Args:
            module: A test module.
            cls: The class of one of its tests, or None.
            name: A parameter of that test.

        Returns:
            The scope of the fixture of that name nearest to it, and the
            fixture: of the class or one above it, of the module, which may
            import it, or of a conftest.py; None without one.
        """
        for holder, base in self.index.lineage(module, cls) if cls is not None and self.may_hold(module, cls, name) else ():
            if name in self.class_fixtures(holder, base):
                return self.class_fixtures(holder, base)[name]
        for owner in self.owners(module):
            found = self.held_fixtures(owner).get(name) or self.imported_fixture(owner, name)
            if found is not None:
                return found
        return None

    def imported_fixture(self, module: Module, name: str) -> tuple | None:
        """
        Returns:
            As fixture_of() for a fixture the module imports by that name.
        """
        found = self.index.lookup(module, name, 0) if name in module.imports else None
        if found is None or found[0] != "function" or not self.is_fixture(found[2]):
            return None
        return Scope(found[1], None, 1), found[2]

    def parametrize_taints(self, module: Module, decorators: list) -> dict:
        """
        Args:
            module: The module the decorators stand in.
            decorators: Decorators or marks of a test, a class or a module.

        Returns:
            What each parameter holds that a parametrize among them names.
        """
        analyzer = Analyzer(self, Scope(module, None, 0), Names(self.module_env(module)), {})
        found = {}
        for decorator in decorators:
            if isinstance(decorator, ast.Call) and call_name(decorator.func) == "parametrize" and len(decorator.args) > 1:
                found.update(dict.fromkeys(parametrized(decorator.args[0]), analyzer.taint(decorator.args[1])))
        return found

    def marked_taints(self, module: Module, cls) -> dict:
        """
        Args:
            module: A test module.
            cls: One of its classes, or None for the module itself.

        Returns:
            The parametrize_taints() of the marks and decorators on all its
            tests, worked out once.
        """
        owner = module if cls is None else cls
        if owner not in self.marked:
            around = marks(module.assignments) if cls is None else [*marks(cls.body), *cls.decorator_list]
            self.marked[owner] = self.parametrize_taints(module, around)
        return self.marked[owner]

    def given_taint(self, module: Module, cls, name: str) -> frozenset:
        """
        Args:
            module: A test module.
            cls: The class of one of its tests, or None.
            name: A parameter of that test without a value of its own.

        Returns:
            What a parametrize on the class or the module gives it, what its
            fixture returns, or something a run made where the fixture runs
            anything, a temporary path by its name, else nothing, also where
            the module has a constant of that name.
        """
        for owner in (cls, None) if cls is not None else (None,):
            if name in self.marked_taints(module, owner):
                return self.marked_taints(module, owner)[name]
        defined = self.fixture_of(module, cls, name)
        if defined is None:
            return frozenset({TEMP, PATH}) if TEMP_NAME.match(name) else EMPTY
        given = self.summary(*defined, ())
        return OTHER if given.acts else given.ret - {TEXT} | given.read

    def parameter_taints(self, module: Module, cls, function) -> dict:
        """
        Args:
            module: A test module.
            cls: The class of one of its tests, or None.
            function: The test.

        Returns:
            What each of its parameters holds: its default, the values of a
            parametrize on the test, else its given_taint().
        """
        analyzer = Analyzer(self, Scope(module, None, 0), Names(self.module_env(module)), {})
        found = {item.arg: analyzer.taint(value) for item, value in defaults(function)}
        found.update(self.parametrize_taints(module, function.decorator_list))
        found.update({name: self.given_taint(module, cls, name) for name in parameters(function) if name not in found})
        return found

    def flagged(self, path: str) -> list:
        """
        Args:
            path: A test file of the snapshot.

        Returns:
            The def line of each test that hit() judges a finding.
        """
        module = self.index.module(path)
        if module is None:
            return []
        found = []
        for cls, function in tests(module):
            try:
                hit = self.hit(module, cls, function)
            except RecursionError:
                raise QualityError(f"{path}: {function.name} nests too deep to analyse") from None
            found += [function.lineno] if hit else []
        return found

    def setting(self, module: Module, cls, function) -> tuple:
        """
        Returns:
            The scope, the name taints and the class attribute taints a
            test's body is analysed with.
        """
        self.work.reach(function)
        env = Names(self.module_env(module))
        env.update(self.parameter_taints(module, cls, function))
        attrs = self.class_attrs(module, cls) if cls is not None else {}
        return Scope(module, cls, 0), env, attrs

    def hit(self, module: Module, cls, function) -> bool:
        """
        Returns:
            True where the test's assertions are all presence checks on read
            text, one of them positive, and it runs, writes or patches
            nothing.
        """
        if patched(function):
            return False
        analyzer = Analyzer(self, *self.setting(module, cls, function))
        analyzer.block(function.body)
        verdicts = {classify(check) for check in analyzer.checks}
        return not analyzer.acts and POSITIVE in verdicts and DIFFERENT not in verdicts


def judged(kind):
    """
    Args:
        kind: Tests or a subclass whose hit() judges one test.

    Returns:
        A builtin giving one finding on the def line of each test of the
        rule's Python test files that kind judges a hit; the rule takes no
        waiver, so a nocheck above the def line leaves it there.
    """

    def check(item, snapshot) -> list:
        program = kind(Index(snapshot))
        rule = item.binding.rule
        with uncollected():
            return [code_hit(rule, path, line, "", snapshot) for path in filter(TEST_FILE.search, item.files) for line in program.flagged(path)]

    return check


text_presence = judged(Tests)
