import ast

from quality.adapters.pylabels import (
    ABSENT,
    ARITY,
    CODE,
    CROSS,
    EMPTY,
    ENUMERATED,
    EVALUATOR_NAME,
    FORMS,
    HANDLE,
    KEYED,
    MARKED,
    MUTATORS,
    NAMED,
    NOTHING,
    ORDERED,
    OTHER,
    PARSE_NAME,
    PATH,
    PLAIN_CONTEXTS,
    PLANTED,
    PRESENT,
    QUIET,
    QUIET_RECEIVERS,
    RAISES,
    READER_NAME,
    REAL,
    RUN,
    RUN_NAME,
    SELF,
    SHAPED,
    STRUCT,
    TAGS,
    TEMP,
    Conditions,
    call_name,
    comparing,
    contained,
    empty_literal,
    exits,
    failure_name,
    flip,
    is_name,
    texts,
    waived,
)
from quality.adapters.pytaint import Expressions, Names, Undo

POSITIVE = "positive"
NEGATIVE = "negative"
NEUTRAL = "neutral"
DIFFERENT = "other"


def on_text(check) -> str | None:
    """
    Args:
        check: Taint of one assertion that holds read text.

    Returns:
        positive for a presence check, or an absence check on the text of a
        named path, negative for an absence check over an enumerated set of
        files, None where it carries no presence tag.
    """
    if PRESENT in check:
        return POSITIVE
    if ABSENT in check:
        return NEGATIVE if ENUMERATED in check else POSITIVE
    return None


def classify(check) -> str:
    """
    Args:
        check: Taint of one assertion.

    Returns:
        The verdict of on_text() for a check on read text, neutral for one
        on paths alone, other for anything else, a check on parsed data
        without a presence tag among it.
    """
    if check & {RUN, TEMP, CROSS, PLANTED, CODE, SHAPED} or (STRUCT in check and not check & TAGS):
        return DIFFERENT
    verdict = on_text(check) if texts(check) else None
    if verdict:
        return verdict
    return NEUTRAL if texts(check) or check & {PATH, HANDLE} else DIFFERENT


def quiet(func) -> bool:
    return call_name(func) in QUIET or (isinstance(func, ast.Attribute) and ast.unparse(func.value) in QUIET_RECEIVERS)


def skip_condition(kept, waiver: bool) -> frozenset:
    """
    Args:
        kept: Taint of what an `if ...: continue` lets pass.
        waiver: Whether its test is a waiver lookup.

    Returns:
        The skipped-past condition, without presence tags where it drops
        lines by punctuation such as a comment mark, or drops waived ones,
        neither of which states the checked text.
    """
    return kept - TAGS if MARKED in kept or waiver else kept


def loaded(found, label: str) -> frozenset | None:
    """
    Args:
        found: Taint a production loader returns at the call site.
        label: Text label for the call.

    Returns:
        The read text it loads with STRUCT added, the call's own label where
        it loads a path or what a helper of its own made, or None where it
        loads neither.
    """
    if texts(found):
        return (found - TAGS - {CROSS, REAL}) | {STRUCT}
    return (found - TAGS - {CROSS, CODE, REAL}) | {STRUCT, label} if found & {PATH, CODE} else None


def returned(found, summary, name: str, label: str) -> frozenset:
    """
    Args:
        found: Taint of the callee's return at the call site.
        summary: The callee's summary.
        name: The callee's name.
        label: Text label for the call.

    Returns:
        The taint of the call's value: RUN added where a test helper lexes or
        evaluates a condition or an order, or production code runs, STRUCT
        where production code loads read text or a file, without the shape
        of its own conditions, the text replaced by CODE where production
        code not named for reading made it, since a check on it tests that
        code.
    """
    if summary.test:
        return found | (OTHER if EVALUATOR_NAME.search(name) else EMPTY)
    found = found - {NAMED, KEYED, SHAPED, ORDERED}
    load = loaded(found, label) if PARSE_NAME.search(name) else None
    if load is not None:
        return load
    named = OTHER if RUN_NAME.search(name) else EMPTY
    if texts(found) and not READER_NAME.search(name):
        return (found - texts(found) - TAGS - {CROSS}) | {CODE} | named
    return (found - TAGS - {CROSS}) | (summary.plain if texts(found) else EMPTY) | named


class Analyzer(Expressions):
    """
    Args:
        program: Resolves calls, module constants and class attributes.
        scope: Module, class and call depth of the analysed body.
        env: Local name to taint, seeded with parameters and constants.
        attrs: Attribute of self or cls to taint.
    """

    def __init__(self, program, scope, env: dict, attrs: dict):
        self.program = program
        self.scope = scope
        self.env = env
        self.attrs = attrs
        self.own = {}
        self.local = {}
        self.ret = frozenset()
        self.plain = frozenset()
        self.checks = []
        self.acts = False
        self.cut = False
        self.height = 0
        self.open = frozenset()
        self.conds = Conditions(NOTHING)
        self.root = None
        self.listed = None
        self.reset = None
        self.steps = None
        self.indexed = None
        self.fills = None
        self.memo = {}
        self.supplied = {}
        self.undo = Undo()
        self.bound = 0
        self.depth = 0

    def record(self, check) -> None:
        self.checks.append(frozenset(check))

    def rests_on(self, summary) -> None:
        """
        Args:
            summary: Summary of a function this body asked for; what is
                unfinished about it is unfinished about this body too.
        """
        self.cut = self.cut or summary.cut
        self.height = max(self.height, summary.height + 1)
        self.open |= summary.open

    def implicit(self) -> frozenset:
        """
        Returns:
            The labels of every condition around a statement and the one
            presence tag they leave.
        """
        whole = self.conds.stack[-1][0]
        return whole.labels | whole.tag()

    def guarded(self, taint) -> frozenset:
        """
        Args:
            taint: Taint of a value stored under the current conditions.

        Returns:
            The taint with the presence tag of the innermost condition that
            has one in place of the value's own tags.
        """
        condition = self.implicit()
        return (taint - TAGS if condition & TAGS else taint) | condition

    def assigned(self, value) -> frozenset:
        """
        Args:
            value: What an assignment stores.

        Returns:
            Its guarded taint; a comparison keeps its own tag past
            skipped-past filters alone, which only scope the lines it
            checks.
        """
        found = self.taint(value)
        if not comparing(value) or self.conds.stack[-1][0].direct:
            return self.guarded(found)
        return found | (self.implicit() - TAGS)

    def bind(self, target, taint) -> None:
        self.memo.clear()
        if isinstance(target, ast.Name):
            self.bound += target.id not in self.env or bool(taint - self.env[target.id])
            found = self.env.get(target.id, frozenset()) | taint
            if self.depth:
                self.undo.store(self.env, target.id, found)
            else:
                self.env[target.id] = found
        elif isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                self.bind(element, taint)
        elif isinstance(target, ast.Attribute) and is_name(target.value, SELF):
            self.bound += target.attr not in self.own or bool(taint - self.own[target.attr])
            self.own[target.attr] = self.own.get(target.attr, frozenset()) | taint
        elif isinstance(target, (ast.Starred, ast.Attribute, ast.Subscript)):
            self.bind(target.value, taint)

    def block(self, statements: list) -> None:
        self.root = statements if self.root is None else self.root
        depth = len(self.conds.stack)
        for statement in statements:
            handler = getattr(self, f"stmt_{type(statement).__name__}", None)
            if handler is not None:
                handler(statement)
            self.finished(statement)
            if isinstance(statement, ast.If) and not statement.orelse and exits(statement.body):
                self.conds.push(skip_condition(flip(self.gating(statement)), waived(statement.test)), False)
        del self.conds.stack[depth:]

    def finished(self, statement) -> None:
        """
        Args:
            statement: Statement of a block whose effects are complete; a
                subclass notes here what it changed besides names.
        """

    def stmt_Assign(self, node):
        found = self.assigned(node.value)
        for target in node.targets:
            self.bind(target, found)

    def stmt_AnnAssign(self, node):
        if node.value is not None:
            self.bind(node.target, self.assigned(node.value))

    def stmt_AugAssign(self, node):
        around = self.conds
        self.conds = around.past_step() if self.skip_step(node) else around
        found = self.guarded(self.taint(node.value))
        self.conds = around
        self.bind(node.target, found)

    def stmt_For(self, node):
        source = self.taint(node.iter)
        if HANDLE in source and TEMP not in source:
            self.bind(node.target, (source - {HANDLE}) | self.text_label(node.iter))
        else:
            self.iterate(node.target, node.iter)
        self.block(node.body)
        self.block(node.orelse)

    stmt_AsyncFor = stmt_For

    def stmt_While(self, node):
        self.conds.push(self.taint(node.test), True)
        self.block(node.body)
        self.conds.stack.pop()
        self.block(node.orelse)

    def gating(self, node) -> frozenset:
        """
        Args:
            node: An `if`.

        Returns:
            The taint of its test, read with its body at hand, so a sentinel
            test whose body only refills that sentinel and that has no
            `else` drops its tags.
        """
        self.fills = None if node.orelse else node.body
        found = self.taint(node.test)
        self.fills = None
        return found

    def skip_step(self, node) -> bool:
        if self.steps is None:
            self.steps = self.index().steps
        return id(node) in self.steps

    def stmt_If(self, node):
        test = self.gating(node)
        for condition, body in ((test, node.body), (flip(test), node.orelse)):
            self.conds.push(condition, True)
            self.block(body)
            self.conds.stack.pop()

    def stmt_With(self, node):
        for item in node.items:
            self.context(item)
        self.block(node.body)

    stmt_AsyncWith = stmt_With

    def context(self, item) -> None:
        expression = item.context_expr
        name = call_name(expression.func) if isinstance(expression, ast.Call) else ""
        if name in RAISES:
            self.record(OTHER)
        elif isinstance(expression, ast.Call) and name not in PLAIN_CONTEXTS:
            self.acts = True
        found = self.taint(expression)
        if item.optional_vars is not None:
            self.bind(item.optional_vars, found)

    def stmt_Try(self, node):
        self.block(node.body)
        for handler in node.handlers:
            self.block(handler.body)
        self.block(node.orelse)
        self.block(node.finalbody)

    stmt_TryStar = stmt_Try

    def stmt_Match(self, node):
        self.taint(node.subject)
        for case in node.cases:
            self.block(case.body)

    def stmt_Assert(self, node):
        self.record(self.taint(node.test))

    def stmt_Raise(self, node):
        if node.exc is not None and failure_name(node.exc) and self.conds:
            self.record(self.failure())

    def stmt_Return(self, node):
        found = self.taint(node.value)
        self.plain |= found
        self.ret |= self.guarded(found)

    def stmt_FunctionDef(self, node):
        inner = Analyzer(self.program, self.scope, Names(self.env), self.attrs)
        inner.block(node.body)
        self.local[node.name] = inner

    stmt_AsyncFunctionDef = stmt_FunctionDef

    def stmt_Expr(self, node):
        value = node.value.value if isinstance(node.value, ast.Await) else node.value
        if isinstance(value, ast.Call):
            self.statement_call(value)
        else:
            self.taint(value)

    def statement_call(self, call) -> None:
        if self.assertion(call):
            return
        func = call.func
        if isinstance(func, ast.Attribute) and func.attr in MUTATORS:
            self.bind(func.value, self.guarded(self.arguments(call)))
        elif quiet(func):
            self.arguments(call)
        elif isinstance(func, ast.Name) and func.id in self.local:
            self.local_call(call)
            self.acts = self.acts or self.local[func.id].acts or not self.local[func.id].checks
        else:
            self.discarded(call)

    def discarded(self, call) -> None:
        target = self.program.resolve(self, call)
        if target is None:
            self.taint(call)
            self.acts = True
        else:
            self.program.invoke(self, call, target, True)

    def failure(self) -> frozenset:
        return flip(self.implicit()) if self.conds else OTHER

    def assertion(self, call) -> bool:
        func = call.func
        if not isinstance(func, ast.Attribute):
            return False
        name = func.attr
        if is_name(func.value, ("pytest",)) and name == "fail":
            self.record(self.failure())
        elif name in RAISES:
            self.record(OTHER)
        elif not name.startswith(("assert", "fail")):
            return False
        else:
            self.record(self.form(name, call) if is_name(func.value, SELF) else OTHER)
        return True

    def form(self, name: str, call) -> frozenset:
        if name == "fail":
            return self.failure()
        form = FORMS.get(name)
        if form is None or len(call.args) < ARITY[form]:
            return self.arguments(call) - TAGS
        return getattr(self, f"form_{form}")(call.args)

    def form_truth(self, args):
        return self.taint(args[0])

    def form_falsity(self, args):
        return flip(self.taint(args[0]))

    def form_member(self, args):
        return self.member(args[0], args[1])

    def form_nonmember(self, args):
        return flip(self.form_member(args))

    def form_regex(self, args):
        return contained(self.taint(args[1]), self.taint(args[0]))

    def form_nonregex(self, args):
        return flip(self.form_regex(args))

    def form_equal(self, args):
        return self.comparison(args[0], ast.Eq(), args[1])

    def form_unequal(self, args):
        return self.comparison(args[0], ast.NotEq(), args[1])

    def form_order(self, args):
        if empty_literal(args[1]):
            return self.taint(args[0])
        return self.order(args[0], args[1], False)
