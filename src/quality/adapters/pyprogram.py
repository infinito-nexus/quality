import ast
import sys
from dataclasses import dataclass, replace
from functools import lru_cache

from quality.adapters.pycalls import BLANK, CUT, CutSummaries, Summary, Work
from quality.adapters.pychecks import Analyzer, returned
from quality.adapters.pylabels import (
    ARG,
    CARRIED,
    DATA,
    DATA_ONLY,
    EMPTY,
    ENTRY_POINT,
    HANDLE,
    OTHER,
    PATH,
    REAL_ONLY,
    RUN,
    SELF,
    SHAPER_NAME,
    STATUS_ONLY,
    STRUCT,
    TAGS,
    TEMP,
    TEXT,
    call_name,
    consumed,
    texts,
)
from quality.adapters.pymodules import Index, Module
from quality.adapters.pytaint import Names

DEPTH = 5
KEPT_TAINTS = 4096
ABSTRACT = frozenset({PATH, TEMP, HANDLE, RUN, STRUCT}) | CARRIED
ARG_TEXT = f"{TEXT}~"
SETUPS = ("setUp", "setUpClass", "setup_method", "setup_class", "asyncSetUp", "__init__")
PROPERTIES = ("property", "cached_property")


@dataclass(frozen=True)
class Scope:
    """
    Args:
        module: Module of the analysed body.
        cls: Class whose method it is, or None.
        depth: Calls between the test and this body.
    """

    module: Module
    cls: object
    depth: int


def parameters(function) -> list:
    arguments = function.args
    names = [item.arg for item in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]]
    return names + [item.arg for item in (arguments.vararg, arguments.kwarg) if item is not None]


def substitute(taint, actual: dict, site: str) -> frozenset:
    """
    Args:
        taint: Taint inside a callee.
        actual: Parameter name to the taint of its argument at the call.
        site: Label for what the callee read itself.

    Returns:
        The taint at the call site; DATA of an argument only where the
        callee, analysed with it in its signature, keeps it, since code
        under test inside the callee drops it.
    """
    found = {site if label.startswith(TEXT) else label for label in unbound(taint)}
    for name in actual if len(actual) < len(taint) else [label[len(ARG) :] for label in taint - unbound(taint)]:
        if f"{ARG}{name}" in taint:
            found |= actual.get(name, frozenset()) - DATA_ONLY
    return frozenset(found)


@lru_cache(maxsize=KEPT_TAINTS)
def unbound(taint: frozenset) -> frozenset:
    """
    Returns:
        The labels of a taint inside a callee that stand for no argument.
    """
    return frozenset(label for label in taint if not label.startswith(ARG) and label != ARG_TEXT)


def abstract(taint) -> frozenset:
    return (taint & ABSTRACT) | (frozenset({ARG_TEXT}) if texts(taint) else EMPTY)


def acted(summary: Summary, statement: bool) -> bool:
    if summary.test:
        return summary.acts or (statement and not summary.checks)
    return statement


def built(analyzer, call, module: Module, statement: bool) -> frozenset:
    """
    Args:
        analyzer: Analyzer of the calling body.
        call: The call building an object of a class of the snapshot.
        module: Module of that class.
        statement: True where the object is discarded.

    Returns:
        The arguments' taint for a class of a test module; else OTHER, with
        DATA where production code builds an object of production code from
        data read from the repository, which the object then holds, its
        arguments tainted without the acts and checks the class was never
        judged by; an object a test builds is code under test.
    """
    analyzer.acts = analyzer.acts or statement
    if module.test:
        return analyzer.arguments(call)
    if analyzer.scope.module.test:
        return OTHER
    acts, checks = analyzer.acts, list(analyzer.checks)
    found = analyzer.arguments(call) & DATA_ONLY
    analyzer.acts, analyzer.checks = acts, checks
    return OTHER | found


def parsed_parameter(function, names: list) -> str | None:
    """
    Args:
        function: A function of the snapshot.
        names: Its parameters a call fills.

    Returns:
        The first parameter of a parser or loader, which it parses, or None
        for other code.
    """
    return names[0] if names and SHAPER_NAME.search(function.name) else None


def signature(actual: dict, crossing: bool, parsed: str | None) -> tuple:
    """
    Args:
        actual: Parameter name to the taint of its argument.
        crossing: True where a test calls code under test.
        parsed: The parameter a parser parses, or None.

    Returns:
        The summary key of the arguments, without DATA where crossing but
        for the parsed one, so the callee holds data only where it reads or
        parses it.
    """
    return tuple(sorted((name, abstract(taint) - (DATA_ONLY if crossing and name != parsed else EMPTY)) for name, taint in actual.items()))


def tested(found, name: str, actual: dict, parsed: str | None) -> frozenset:
    """
    Returns:
        What code under test returns to a test: DATA only where it parsed
        data read from the repository, or read it and an argument is a path
        of the repository, without that path; STATUS from a program's main().
    """
    parses = parsed in actual and DATA in actual[parsed]
    read = DATA in found and (parses or consumed(name, frozenset().union(*actual.values())))
    return found - (REAL_ONLY if read else DATA_ONLY) | (STATUS_ONLY if name == ENTRY_POINT else EMPTY)


def own_texts(taint) -> frozenset:
    return texts(taint) - {ARG_TEXT}


def canonical(taint) -> frozenset:
    """
    Args:
        taint: Taint inside a callee.

    Returns:
        The taint with one label for all text the callee read itself, which
        substitute() names after the call anyway.
    """
    own = own_texts(taint)
    return (taint - own) | {TEXT} if own else taint


class Program:
    """
    Args:
        index: Parsed Python modules of the snapshot.
    """

    def __init__(self, index: Index):
        self.index = index
        self.summaries = {}
        self.cuts = CutSummaries()
        self.unfinished = set()
        self.opened = set()
        self.seen = set()
        self.methods = {}
        self.named = {}
        self.work = Work()
        self.envs = {}
        self.attributes = {}
        self.globals = {}

    def once(self, held: dict, key, start, build):
        """
        Args:
            held: Key to its value.
            key: The key asked for.
            start: What the key holds while build() runs, which can ask for
                it again.
            build: Gives the value.

        Returns:
            The value held for the key, built on the first call as if no
            function were open, since the value stays.
        """
        if key not in held:
            held[key] = start
            self.unfinished.add(key)
            around = self.cuts, self.opened, self.seen
            self.cuts, self.opened, self.seen = CutSummaries(), set(), set()
            found = held[key] = build()
            self.unfinished.discard(key)
            early = self.seen & self.unfinished
            self.cuts, self.opened, self.seen = around
            self.cuts.changed(key, None)
            if early and held is self.globals:
                del held[key]
                self.seen |= early
            return found
        elif key in self.unfinished:
            self.seen.add(key)
            self.cuts.read(key)
        return held[key]

    def module_env(self, module: Module) -> dict:
        env = {}
        return self.once(self.envs, module.path, env, lambda: self.assigned(module, env))

    def assigned(self, module: Module, env: dict) -> dict:
        analyzer = Analyzer(self, Scope(module, None, 0), env, {})
        for node in module.assignments:
            analyzer.stmt_Assign(node) if isinstance(node, ast.Assign) else analyzer.stmt_AnnAssign(node)
        return env

    def global_taint(self, module: Module, name: str) -> frozenset:
        return self.once(self.globals, (module.path, name), EMPTY, lambda: self.resolved_global(module, name))

    def resolved_global(self, module: Module, name: str) -> frozenset:
        env = self.module_env(module)
        if name in env:
            return env[name]
        found = self.index.lookup(module, name, 0)
        if found is None or found[0] != "constant":
            return EMPTY
        return self.global_taint(found[1], name)

    def member_taint(self, module: Module, owner: str, attr: str) -> frozenset | None:
        found = self.index.lookup(module, owner, 0)
        if found is None or found[0] != "module":
            return None
        return self.global_taint(found[1], attr)

    def foreign(self, module: Module, name: str) -> bool:
        """
        Args:
            module: Module the name is used in.
            name: A top-level name of it.

        Returns:
            True where the name is an imported module of the code under test:
            one of the snapshot that is no test module, or a third-party one.
        """
        if name not in module.imports:
            return False
        found = self.index.lookup(module, name, 0)
        if found is None:
            return module.imports[name][0].split(".")[0] not in sys.stdlib_module_names
        return found[0] == "module" and not found[1].test

    def class_attrs(self, module: Module, cls) -> dict:
        return self.once(self.attributes, (module.path, cls.name), {}, lambda: self.collect_attrs(module, cls))

    def collect_attrs(self, module: Module, cls) -> dict:
        attrs = {}
        for base_module, base in self.bases(module, cls):
            attrs.update(self.class_attrs(base_module, base))
        scope = Scope(module, cls, 0)
        body = Analyzer(self, scope, Names(self.module_env(module)), attrs)
        body.block([node for node in cls.body if isinstance(node, (ast.Assign, ast.AnnAssign))])
        attrs.update({name: taint for name, taint in body.env.items() if name not in self.module_env(module)})
        for node in cls.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.method_attrs(scope, node, attrs)
        return attrs

    def method_attrs(self, scope: Scope, node, attrs: dict) -> None:
        decorators = {call_name(item) for item in node.decorator_list}
        if node.name not in SETUPS and not node.name.startswith("setUp") and not decorators & {"fixture", *PROPERTIES}:
            return
        analyzer = Analyzer(self, scope, Names(self.module_env(scope.module)), attrs)
        analyzer.block(node.body)
        for name, taint in analyzer.own.items():
            attrs[name] = attrs.get(name, frozenset()) | taint
        if decorators & set(PROPERTIES):
            attrs[node.name] = attrs.get(node.name, frozenset()) | analyzer.ret

    def bases(self, module: Module, cls) -> list:
        found = []
        for base in cls.bases:
            name = base.id if isinstance(base, ast.Name) else call_name(base)
            target = self.index.lookup(module, name, 0) if name else None
            if target is not None and target[0] == "class" and target[2] is not cls:
                found.append((target[1], target[2]))
        return found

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

    def method(self, module: Module, cls, name: str, depth: int) -> tuple | None:
        for holder, owner in self.lineage(module, cls):
            if id(owner) not in self.methods:
                defined = [node for node in owner.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
                self.methods[id(owner)] = {node.name: node for node in reversed(defined)}
            if name in self.methods[id(owner)]:
                return (Scope(holder, owner, depth + 1), self.methods[id(owner)][name], True)
        return None

    def resolve(self, analyzer, call) -> tuple | None:
        """
        Args:
            analyzer: Analyzer of the calling body.
            call: The call.

        Returns:
            (scope, function, is_method) for a function or method of the
            snapshot, ("class", module, node) for a class, or None.
        """
        func, scope = call.func, analyzer.scope
        if isinstance(func, ast.Name):
            return self.target(self.index.lookup(scope.module, func.id, 0), scope.depth)
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            return self.attribute_target(analyzer, func.value.id, func.attr)
        return None

    def attribute_target(self, analyzer, owner: str, attr: str) -> tuple | None:
        scope = analyzer.scope
        if owner in SELF and scope.cls is not None:
            return self.method(scope.module, scope.cls, attr, scope.depth)
        if owner in analyzer.env:
            return None
        found = self.index.lookup(scope.module, owner, 0)
        if found is not None and found[0] == "module":
            return self.target(self.index.lookup(found[1], attr, 0), scope.depth)
        if found is not None and found[0] == "class":
            return self.method(found[1], found[2], attr, scope.depth)
        return None

    def target(self, found, depth: int) -> tuple | None:
        if found is None:
            return None
        if found[0] == "function":
            return (Scope(found[1], None, depth + 1), found[2], False)
        return found if found[0] == "class" else None

    def invoke(self, analyzer, call, target, statement: bool) -> frozenset:
        """
        Args:
            analyzer: Analyzer of the calling body; it takes the callee's
                assertions and acts.
            call: The call.
            target: What resolve() returned for it.
            statement: True where the call's value is discarded.

        Returns:
            The taint of the call's value; that of code under test holds
            DATA only where an argument is a path of the repository it
            reads, as data it got from a test, a path it only passes on or
            a file it reads on its own proves its logic, not the
            repository.
        """
        if target[0] == "class":
            return built(analyzer, call, target[1], statement)
        scope, function, is_method = target
        names = self.filled(function, is_method)
        actual = self.arguments(analyzer, call, names)
        crossing = analyzer.scope.module.test and not scope.module.test
        parsed = parsed_parameter(function, names) if crossing else None
        summary = self.summary(scope, function, signature(actual, crossing, parsed))
        self.work.spend(scope.module.path, function, len(summary.checks))
        first = ast.unparse(call.args[0]) if call.args else ""
        label = f"{TEXT}{scope.module.path}:{function.name}({first})"
        analyzer.cut = analyzer.cut or summary.cut
        analyzer.height = max(analyzer.height, summary.height + 1)
        analyzer.open |= summary.open
        if summary.test:
            analyzer.checks += [substitute(check, actual, label) for check in summary.checks]
        analyzer.acts = analyzer.acts or acted(summary, statement)
        found = returned(substitute(summary.ret, actual, label), summary, function.name, label)
        return tested(found, function.name, actual, parsed) if crossing else found

    def filled(self, function, is_method: bool) -> list:
        """
        Returns:
            The parameters of the function a call fills, without the self or
            cls of a method.
        """
        key = (id(function), is_method)
        if key not in self.named:
            names = parameters(function)
            self.named[key] = names[1:] if is_method and names and names[0] in SELF else names
        return self.named[key]

    def arguments(self, analyzer, call, names: list) -> dict:
        actual = {}
        for position, argument in enumerate(call.args):
            if position < len(names) and not isinstance(argument, ast.Starred):
                actual[names[position]] = analyzer.taint(argument)
        for keyword in call.keywords:
            if keyword.arg is not None:
                actual[keyword.arg] = analyzer.taint(keyword.value)
        return actual

    def summary(self, scope: Scope, function, signature: tuple) -> Summary:
        key = (scope.module.path, getattr(scope.cls, "name", None), function.name, function.lineno, signature)
        if key in self.opened:
            self.cuts.read(key, (BLANK, key))
            return replace(BLANK, open=frozenset({key}))
        reader = (key, scope.depth)
        found = self.known(key, scope.depth)
        if found is None:
            found = CUT if scope.depth > DEPTH else self.settled(scope, function, reader)
        if found.cut or found.open:
            self.cuts.read(reader)
        if self.opened:
            self.seen |= found.through
        return found

    def known(self, key: tuple, depth: int) -> Summary | None:
        """
        Args:
            key: Key of a summary.
            depth: Depth of the call that asks for it.

        Returns:
            The finished summary, or the one kept for that depth, None where
            neither counts now.
        """
        found = self.summaries.get(key)
        if found is None or depth + found.height > DEPTH or not self.counts(found):
            found = self.cuts.kept.get((key, depth))
        return found if found is not None and self.counts(found) else None

    def counts(self, found: Summary) -> bool:
        return self.opened & found.through <= found.open

    def settled(self, scope: Scope, function, reader: tuple) -> Summary:
        key = reader[0]
        self.work.spend(scope.module.path, function, self.work.reach(function))
        around, self.seen = self.seen, {key}
        self.opened.add(key)
        self.cuts.changed(key, None)
        self.cuts.begin(reader)
        summary = self.analysed(scope, function, dict(key[-1]))
        self.opened.discard(key)
        early = self.seen & self.unfinished
        summary = replace(summary, open=summary.open - {key} | early, through=frozenset(self.seen - early))
        self.seen = around | early
        if summary.cut or summary.open:
            self.cuts.end(summary, (BLANK, key))
        else:
            self.summaries[key] = summary
            self.cuts.drop(self.cuts.open.pop())
            self.cuts.changed(key, None)
        return summary

    def analysed(self, scope: Scope, function, signature: dict) -> Summary:
        env = Names(self.module_env(scope.module))
        env.update({name: frozenset({f"{ARG}{name}"}) | signature.get(name, frozenset()) for name in parameters(function)})
        attrs = self.class_attrs(scope.module, scope.cls) if scope.cls is not None else {}
        analyzer = Analyzer(self, scope, env, attrs)
        analyzer.block(function.body)
        checks = tuple(dict.fromkeys(map(canonical, analyzer.checks)))
        ret = analyzer.ret
        return Summary(canonical(ret), own_texts(ret), analyzer.plain & TAGS, checks, analyzer.acts, scope.module.test, analyzer.cut, analyzer.height, analyzer.open, EMPTY)
