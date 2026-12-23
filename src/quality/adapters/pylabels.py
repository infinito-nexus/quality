import ast
import builtins
import re
from dataclasses import dataclass

EMPTY = frozenset()
PATH = "P"
TEMP = "M"
HANDLE = "H"
RUN = "G"
CROSS = "X"
PLANTED = "W"
CODE = "C"
NAMED = "N"
LACKS = "L"
PUNCTUATION = "Q"
MARKED = "q"
STRUCT = "S"
KEYED = "K"
SHAPED = "Z"
ORDERED = "O"
REAL = "R"
DATA = "D"
OWN_FILE = "F"
OWN_FOLDER = "E"
WRITTEN = "Y"
PRESENT = "+"
ABSENT = "-"
TEXT = "T@"
ARG = "A:"
TAGS = frozenset({PRESENT, ABSENT})
OTHER = frozenset({RUN})
TEMP_ONLY = frozenset({TEMP})
PATHS = frozenset({PATH})
REAL_ONLY = frozenset({REAL})
DATA_ONLY = frozenset({DATA})
ORIGINS = frozenset({REAL, DATA})
OWN = frozenset({OWN_FILE, OWN_FOLDER})
WRITTEN_ONLY = frozenset({WRITTEN})
ENUMERATED = "J"
ENUMERATED_ONLY = frozenset({ENUMERATED})
CARRIED = frozenset({TEMP, REAL, DATA, WRITTEN, ENUMERATED}) | OWN
STATUS = "V"
STATUS_ONLY = frozenset({STATUS})
SELF = ("self", "cls")
ENTRY_POINT = "main"
TEMP_NAME = re.compile(r"^_?(?:tmp|temp)(?![le])|^td$", re.IGNORECASE)
WRITE_MODE = re.compile(r"^[rbtU]*[wax+][rwaxbt+]*(?:[:|]\w*)?$")
REPLACE_MODE = re.compile(r"^[bt]*[wx][bt+]*(?:[:|]\w*)?$")
WORD = re.compile(r"\w")
ALNUM = re.compile(r"[^\W_]")
WAIVER = re.compile(r"(?i)nocheck|noqa|nosec|pragma|suppress|lint-ignore|allow")
REGEX_ESCAPE = re.compile(r"\\[\\nrtfvsSdDwWbB]")
RUN_NAME = re.compile(
    r"(?i)(?:^|_)(?:load|loads|parse|literal_eval|fromstring|render|exec|eval|run|popen|spawn|system|check_output|check_call"
    r"|invoke|import_module|dump|dumps|main|compose|compose_all|tokenize|lex|lexer)(?:_|$)"
    r"|^(?:Environment|Template|get_template|from_string|getoutput|IPv4Network|IPv6Network|IPv4Address|IPv6Address)$"
)
ARCHIVES = ("tarfile", "zipfile")
RUN_MODULES = ("subprocess", "importlib", "runpy", "ast", "ipaddress", "tokenize", "yaml", "json", "tomllib", "configparser", "xml")
READER_NAME = re.compile(r"(?i)read|content|text|source|lines")
EVALUATOR_NAME = re.compile(r"(?i)(?:^|_)(?:lex|lexer|tokenize|holds|refused|precedes|follows|evaluate|evaluates)(?:_|$)")
PARSE_NAME = re.compile(r"(?i)(?:^|_)(?:load|loads|load_all|safe_load|safe_load_all|full_load|compose|compose_all|literal_eval|fromstring|dump|dumps|safe_dump|dump_all)(?:_|$)")
KEY_LIKE = re.compile(r"^[A-Za-z_][\w-]*$")
PATH_ATTRS = frozenset({"parent", "parents", "name", "stem", "suffix", "suffixes", "parts"})
MUTATORS = frozenset({"append", "add", "extend", "update", "insert", "setdefault", "appendleft", "remove", "discard", "pop", "clear", "sort", "reverse"})
QUIET = frozenset({"print", "skipTest", "skip", "addCleanup", "info", "debug", "warning", "warn", "error", "log"})
QUIET_RECEIVERS = frozenset({"sys.stdout", "sys.stderr", "logging", "logger", "LOGGER", "log", "warnings"})
RAISES = frozenset({"assertRaises", "assertRaisesRegex", "assertWarns", "assertWarnsRegex", "assertLogs", "assertNoLogs", "raises", "warns"})
FAILURES = frozenset({"AssertionError", "Failed", "AssertionFailedError"})
PLAIN_CONTEXTS = frozenset({"open", "subTest", "TemporaryDirectory", "NamedTemporaryFile", "suppress", "nullcontext"})
EQUALS = ("assertEqual", "assertEquals", "assertListEqual", "assertSetEqual", "assertCountEqual", "assertSequenceEqual", "assertMultiLineEqual")
FORMS = {
    **dict.fromkeys(("assertTrue", "assert_", "failUnless", "assertIsNotNone"), "truth"),
    **dict.fromkeys(("assertFalse", "failIf", "assertIsNone"), "falsity"),
    "assertIn": "member",
    "assertNotIn": "nonmember",
    **dict.fromkeys(("assertRegex", "assertRegexpMatches"), "regex"),
    **dict.fromkeys(("assertNotRegex", "assertNotRegexpMatches"), "nonregex"),
    **dict.fromkeys((*EQUALS, "assertDictEqual", "assertTupleEqual", "assertIs"), "equal"),
    **dict.fromkeys(("assertNotEqual", "assertNotEquals", "assertIsNot"), "unequal"),
    **dict.fromkeys(("assertLess", "assertLessEqual", "assertGreater", "assertGreaterEqual"), "order"),
}
ARITY = {form: 1 if form in ("truth", "falsity") else 2 for form in set(FORMS.values())}
SET_OPERATORS = (ast.Sub, ast.BitAnd, ast.BitXor)
EMPTY_CALLS = ("set", "list", "dict", "tuple", "frozenset")
SEQUENCE_CALLS = frozenset({"len", "sorted", "set", "frozenset", "list", "tuple", "enumerate", "reversed", "min", "max"})
SEQUENCE_NODES = (ast.List, ast.ListComp, ast.Set, ast.SetComp, ast.Tuple)
KEEPS_NAMED = ("compile", "escape", "frozenset", "set", "tuple", "list", "join", "format", "lower", "upper", "strip")
CODE_MODULES = ("importlib", "runpy", "subprocess", "os", "asyncio", "pty")
PATH_KEEPING = SEQUENCE_CALLS | {"str", "fspath", "repr", "join", "format", "print"}
BUILTIN_NAMES = frozenset(dir(builtins))
SHAPER_NAME = re.compile(r"(?:^|_)(?:pars|load|read|decode|render|template|from_string)|(?:Pars|Load|Read|Decode|Render|Template)")
PATH_MAKERS = frozenset({"Path", "PurePath", "PosixPath", "PurePosixPath", "open"})
ENUMERATORS = frozenset({"glob", "iglob", "rglob", "iterdir", "walk", "listdir", "scandir"})
GLOBS = frozenset({"glob", "iglob", "rglob"})


def read_data(source) -> frozenset:
    """
    Args:
        source: Taint of what a call reads.

    Returns:
        DATA where it is a path of the repository, data read from one, or a
        path written as a literal that is no temporary one; a path code
        under test returned or a test's own folder holds no such data.
    """
    real = source & ORIGINS or (WRITTEN in source and TEMP not in source)
    return DATA_ONLY if real else EMPTY


def climbed(carried, attr: str) -> frozenset:
    """
    Args:
        carried: Origin labels of a path.
        attr: Path attribute taken of it.

    Returns:
        The labels of the attribute's value: a test file's parent is its own
        folder, which holds its fixtures; a parent above that, or one
        taken through `parents`, is the repository.
    """
    above = (attr == "parent" and OWN_FOLDER in carried) or (attr == "parents" and carried & OWN)
    if above:
        return (carried - OWN) | REAL_ONLY
    if attr == "parent" and OWN_FILE in carried:
        return (carried - OWN) | {OWN_FOLDER}
    return carried


def consumed(name: str, arguments) -> frozenset:
    """
    Args:
        name: Name of a call.
        arguments: Taint of its arguments, its receiver aside.

    Returns:
        DATA where it hands a repository path anchored at the module file to
        code that is no mere path or sequence operation, which then reads it.
    """
    return DATA_ONLY if REAL in arguments and name not in PATH_KEEPING else EMPTY


def texts(taint) -> frozenset:
    return frozenset(label for label in taint if label.startswith(TEXT))


def parameters(taint) -> frozenset:
    return frozenset(label for label in taint if label.startswith(ARG))


def flip(taint) -> frozenset:
    """
    Args:
        taint: Taint of a check or condition.

    Returns:
        The taint with its presence tags swapped; LACKS added where it held
        only a literal's presence, so the result states that literal absent,
        and dropped where it stated just that.
    """
    swap = {PRESENT: ABSENT, ABSENT: PRESENT}
    swapped = frozenset(swap)
    found = (taint - swapped) | frozenset(swap[label] for label in taint & swapped)
    if NAMED not in taint:
        return found
    if taint & TAGS == {PRESENT}:
        return found | {LACKS}
    return found - {LACKS} if taint & TAGS == {ABSENT} else found


def call_name(func) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


HTTP_SENDS = frozenset({"post", "put", "patch", "request", "send", "urlopen"})
HTTP_READS = frozenset({"get", "delete", "head", "options"})
HTTP_KEYWORDS = frozenset({"params", "headers", "json", "data", "timeout", "cookies", "auth", "files", "follow_redirects", "verify"})
HTTP_START = ("/", "http://", "https://")


def address(node) -> bool:
    if isinstance(node, ast.JoinedStr):
        node = node.values[0] if node.values else None
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith(HTTP_START)


def requesting(node) -> bool:
    """
    Args:
        node: A call.

    Returns:
        True where a method call has the shape of an HTTP request: a send
        verb, or a read verb with a request keyword or a path or URL first.
    """
    if not isinstance(node.func, ast.Attribute):
        return False
    name = node.func.attr
    if name in HTTP_SENDS:
        return True
    return name in HTTP_READS and (any(keyword.arg in HTTP_KEYWORDS for keyword in node.keywords) or bool(node.args and address(node.args[0])))


def is_name(node, names) -> bool:
    return isinstance(node, ast.Name) and node.id in names


def empty_literal(node) -> bool:
    if isinstance(node, ast.Constant):
        return node.value in (None, 0, "", b"", False)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
        return not (node.keys if isinstance(node, ast.Dict) else node.elts)
    return isinstance(node, ast.Call) and is_name(node.func, EMPTY_CALLS) and not node.args


def exits(body: list) -> bool:
    return bool(body) and isinstance(body[-1], (ast.Continue, ast.Break, ast.Return, ast.Raise))


def contained(needle, hay) -> frozenset:
    """
    Args:
        needle: Taint of what is looked for.
        hay: Taint of where it is looked for.

    Returns:
        The taint of the presence check: the hay's labels and a presence tag
        when the hay is read text and the needle no path but a parsed leaf,
        MARKED when the needle is only punctuation such as a comment mark,
        CROSS when the needle comes from a read too, and what ran or was
        temporary on either side; a hay that is no read text keeps neither
        the needle's text nor its parameters, as a pattern built from read
        names finds nothing read in a planted fixture.
    """
    if not texts(hay) or (PATH in needle and not (texts(needle) and (STRUCT in needle or texts(needle) - texts(hay)))):
        kept = needle - {PLANTED} - (EMPTY if texts(hay) else texts(needle) | parameters(needle))
        return (hay | kept) - TAGS - {PUNCTUATION, MARKED}
    cross = {CROSS} if texts(needle) else set()
    mark = {MARKED} if needle == {PUNCTUATION} else set()
    return frozenset((hay - TAGS - {NAMED, LACKS, PUNCTUATION, MARKED}) | (needle & {RUN, TEMP, CROSS, CODE, NAMED}) | cross | mark | {PRESENT})


def opened_as(call, wanted: re.Pattern) -> bool:
    modes = [*call.args[1:2], *(keyword.value for keyword in call.keywords if keyword.arg == "mode")]
    return any(isinstance(mode, ast.Constant) and isinstance(mode.value, str) and wanted.search(mode.value) for mode in modes)


def write_mode(call) -> bool:
    return opened_as(call, WRITE_MODE)


def replace_mode(call) -> bool:
    """
    Args:
        call: A call of `open`, the path its first argument.

    Returns:
        Whether nothing of the file's old content is left once it is open,
        unlike in the modes `a` and `r+`.
    """
    return opened_as(call, REPLACE_MODE)


def key_like(node) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and KEY_LIKE.match(node.value) is not None


def trivial(node) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and not WORD.search(REGEX_ESCAPE.sub("", node.value))


def planting(old, new) -> bool:
    """
    Args:
        old: What a replace or substitution looks for.
        new: What it puts in its place.

    Returns:
        True unless both are literals without a letter or digit, as when
        lines are joined, quotes or comment marks dropped or dashes made
        underscores before a check.
    """
    return not all(isinstance(side, ast.Constant) and isinstance(side.value, str) and not ALNUM.search(REGEX_ESCAPE.sub("", side.value)) for side in (old, new))


def bound(node, taint, other) -> bool:
    """
    Args:
        node: One side of an ordering comparison.
        taint: Its taint.
        other: Taint of the other side.

    Returns:
        True where that side is a named limit, as a line count cap, against
        a value from a read; False for a literal, which counts how often a
        text occurs.
    """
    return not taint and bool(other) and isinstance(node, (ast.Name, ast.Attribute))


def scalar_leaf(side, empty) -> bool:
    """
    Args:
        side: What a comparison holds against an empty literal.
        empty: That literal.

    Returns:
        True where the literal is a scalar such as 0, "" or None and the
        side no count, so the comparison checks a value of parsed data.
    """
    counted = isinstance(side, ast.Call) and call_name(side.func) == "len"
    return isinstance(empty, ast.Constant) and not counted


def numeric(node) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, int) and not isinstance(node.value, bool)
    return isinstance(node, (ast.BinOp, ast.UnaryOp)) or (isinstance(node, ast.Call) and call_name(node.func) == "index")


def listed_against(node) -> list:
    if not all(isinstance(operator, (ast.Eq, ast.NotEq)) for operator in node.ops):
        return []
    sides = [node.left, *node.comparators]
    lists = [side for side in sides if isinstance(side, (ast.List, ast.ListComp))]
    return [side for side in sides if side not in lists] if lists else []


def sequenced(node) -> list:
    """
    Args:
        node: Any node of a function body.

    Returns:
        The expressions it treats as a sequence: what a loop or
        comprehension iterates, what a sequence builtin such as len or
        sorted takes, what a number indexes, what equals a list literal.
    """
    if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
        return [node.iter]
    if isinstance(node, ast.Call) and is_name(node.func, SEQUENCE_CALLS):
        return node.args[:1]
    if isinstance(node, ast.Subscript):
        return [node.value] if numeric(node.slice) else []
    return listed_against(node) if isinstance(node, ast.Compare) else []


def sequences(statements: list) -> frozenset:
    return frozenset(ast.unparse(item) for statement in statements for node in ast.walk(statement) for item in sequenced(node))


def waived(node) -> bool:
    """
    Args:
        node: Test of an `if ...: continue`.

    Returns:
        True where it calls a waiver lookup such as `is_suppressed_at`,
        negated or not.
    """
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        node = node.operand
    return isinstance(node, ast.Call) and WAIVER.search(call_name(node.func)) is not None


def comparing(node) -> bool:
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        node = node.operand
    return isinstance(node, ast.Compare)


def failure_name(node) -> bool:
    target = node.func if isinstance(node, ast.Call) else node
    return call_name(target) in FAILURES


def under(func, roots) -> bool:
    while isinstance(func, ast.Attribute):
        func = func.value
    return is_name(func, roots)


def os_path(func) -> bool:
    return isinstance(func, ast.Attribute) and ast.unparse(func.value) in ("os.path", "posixpath", "os")


def producing(condition) -> frozenset:
    """
    Args:
        condition: Taint of an `if` around a finding.

    Returns:
        Its presence tags, SHAPED where it checks parsed data without one,
        as a key or a value, else nothing, also for an order of parsed
        entries, which ranks what holds a text.
    """
    if condition & TAGS:
        return condition & TAGS
    return frozenset({SHAPED}) if STRUCT in condition and ORDERED not in condition else EMPTY


def lacks(condition, tags) -> bool | None:
    """
    Args:
        condition: Taint of a condition.
        tags: Its presence tags.

    Returns:
        True where it keeps only lines lacking a literal, False where it
        keeps only lines holding a text, None where the condition around it
        decides.
    """
    if LACKS in condition and tags == {ABSENT}:
        return True
    return False if tags == {PRESENT} else None


@dataclass(frozen=True)
class Said:
    """
    Args:
        labels: Labels of the conditions but what ran in them.
        direct: What producing() gives for the innermost enclosing `if` that
            has any.
        skipped: Tags of the innermost skipped-past condition with any.
        present: True where a skipped-past one keeps only lines with a text.
        lacking: What lacks() gives for the innermost one it decides.
    """

    labels: frozenset
    direct: frozenset
    skipped: frozenset
    present: bool
    lacking: bool | None

    def around(self, inner):
        lacking = self.lacking if inner.lacking is None else inner.lacking
        return Said(self.labels | inner.labels, inner.direct or self.direct, inner.skipped or self.skipped, self.present or inner.present, lacking)

    def tag(self) -> frozenset:
        """
        Returns:
            One presence tag: that of the innermost enclosing `if` with one,
            SHAPED where that `if` checks parsed data instead, else ABSENT
            when a skipped-past `if ...: continue` kept only lines lacking a
            literal, else PRESENT when one kept only lines holding a text,
            else the tag of the innermost skipped-past one.
        """
        if self.direct or self.lacking:
            return self.direct or frozenset({ABSENT})
        return frozenset({PRESENT}) if self.present else self.skipped


NOTHING = Said(EMPTY, EMPTY, EMPTY, False, None)


def said(condition, enclosing: bool) -> Said:
    tags = condition & TAGS
    direct = producing(condition) if enclosing else EMPTY
    skipped = EMPTY if direct else tags
    return Said(condition - TAGS - ORIGINS - {CODE, MARKED, SHAPED, ORDERED}, direct, skipped, PRESENT in skipped, lacks(condition, tags))


class Conditions:
    """
    Args:
        whole: What the conditions around a body say together.

    Attributes:
        stack: Per condition, from the outermost, what all up to it say, what
            those outside the innermost enclosing `if` say, None without one,
            and what those skipped past inside it say.
    """

    def __init__(self, whole: Said):
        self.stack = [(whole, None, NOTHING)]

    def __len__(self) -> int:
        return len(self.stack) - (self.stack[0][0] is NOTHING)

    def push(self, condition, enclosing: bool) -> None:
        whole, outside, inside = self.stack[-1]
        found = said(condition, enclosing)
        self.stack.append((whole.around(found), whole, NOTHING) if enclosing else (whole.around(found), outside, inside.around(found)))

    def past_step(self):
        """
        Returns:
            The conditions without the innermost enclosing one, the `if` a
            skip step stands in; themselves without one.
        """
        _whole, outside, inside = self.stack[-1]
        return self if outside is None else Conditions(outside.around(inside))
