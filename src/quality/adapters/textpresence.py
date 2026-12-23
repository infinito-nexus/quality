import ast
import posixpath

from quality import QualityError
from quality.adapters.pychecks import DIFFERENT, POSITIVE, Analyzer, classify
from quality.adapters.pylabels import PATH, TEMP, TEMP_NAME, TEXT, call_name
from quality.adapters.pymodules import TEST_FILE, Index, Module
from quality.adapters.pyprogram import Program, Scope, parameters
from quality.adapters.pytaint import Names
from quality.gate import code_hit

PATCHES = ("patch", "mock")


def fixture(node) -> bool:
    return any("fixture" in ast.unparse(item) for item in node.decorator_list)


def parametrized(names) -> list:
    if isinstance(names, ast.Constant) and isinstance(names.value, str):
        return [name.strip() for name in names.value.split(",")]
    if isinstance(names, (ast.List, ast.Tuple)):
        return [item.value for item in names.elts if isinstance(item, ast.Constant)]
    return []


def tests(module: Module) -> list:
    found = [(None, node) for name, node in module.functions.items() if name.startswith("test")]
    for cls in module.classes.values():
        found += [(cls, node) for node in cls.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test")]
    return found


def patched(function) -> bool:
    return any(call_name(item.func if isinstance(item, ast.Call) else item) in PATCHES for item in function.decorator_list)


class Tests(Program):
    def __init__(self, index: Index):
        super().__init__(index)
        self.own_fixtures = {}
        self.fixture_owners = {}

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

    def fixture_of(self, module: Module, name: str) -> tuple | None:
        """
        Args:
            module: A test module.
            name: A parameter of one of its tests.

        Returns:
            The module defining the fixture of that name nearest to it, and
            the fixture; None without one.
        """
        for owner in self.owners(module):
            if owner.path not in self.own_fixtures:
                self.own_fixtures[owner.path] = {key: node for key, node in owner.functions.items() if fixture(node)}
            if name in self.own_fixtures[owner.path]:
                return owner, self.own_fixtures[owner.path][name]
        return None

    def parametrize_taints(self, module: Module, function) -> dict:
        analyzer = Analyzer(self, Scope(module, None, 0), Names(self.module_env(module)), {})
        found = {}
        for decorator in function.decorator_list:
            if isinstance(decorator, ast.Call) and call_name(decorator.func) == "parametrize" and len(decorator.args) > 1:
                found.update(dict.fromkeys(parametrized(decorator.args[0]), analyzer.taint(decorator.args[1])))
        return found

    def parameter_taints(self, module: Module, function) -> dict:
        found = self.parametrize_taints(module, function)
        for name in parameters(function):
            defined = None if name in found else self.fixture_of(module, name)
            if defined is not None:
                owner, node = defined
                given = self.summary(Scope(owner, None, 1), node, ())
                found[name] = given.ret - {TEXT} | given.read
            elif TEMP_NAME.match(name):
                found[name] = frozenset({TEMP, PATH})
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
        env.update(self.parameter_taints(module, function))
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
        return [code_hit(rule, path, line, "", snapshot) for path in filter(TEST_FILE.search, item.files) for line in program.flagged(path)]

    return check


text_presence = judged(Tests)
