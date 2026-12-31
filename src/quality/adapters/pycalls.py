import ast
import re
import sys
from dataclasses import dataclass

from quality import QualityError
from quality.adapters.pylabels import (
    ARCHIVES,
    BUILTIN_NAMES,
    CARRIED,
    CODE_MODULES,
    DATA,
    DATA_ONLY,
    EMPTY,
    ENUMERATED_ONLY,
    ENUMERATORS,
    GLOBS,
    HANDLE,
    KEEPS_NAMED,
    KEYED,
    NAMED,
    OTHER,
    PARSE_NAME,
    PATH,
    PATH_MAKERS,
    PATHS,
    PLANTED,
    PUNCTUATION,
    REAL,
    REAL_ONLY,
    RUN_MODULES,
    RUN_NAME,
    SHAPER_NAME,
    STATUS,
    STATUS_ONLY,
    STRUCT,
    TAGS,
    TEMP,
    TEMP_ONLY,
    WRITTEN_ONLY,
    call_name,
    consumed,
    contained,
    is_name,
    os_path,
    planting,
    read_data,
    requesting,
    texts,
    under,
    write_mode,
)

FREE_NODES = 1_000_000
REPEATS = 16
KERNEL = re.compile(r"/(?:proc|sys|dev)(?:/|$)")


def written(node) -> frozenset:
    """
    Returns:
        WRITTEN where a path or a file is opened from a string literal, as
        `Path('roles')` or `open('setup.cfg')`; not for a path such as
        `/proc`, below which the kernel shows the machine.
    """
    first = node.args[0] if node.args else None
    literal = isinstance(first, ast.Constant) and isinstance(first.value, str) and first.value and not KERNEL.match(first.value)
    return WRITTEN_ONLY if literal and call_name(node.func) in PATH_MAKERS else EMPTY


def enumerates(node) -> frozenset:
    """
    Returns:
        ENUMERATED where the call lists paths, a walk, a listing or a glob
        with a wildcard; a glob of a literal without one names a single path.
    """
    name = call_name(node.func)
    if name not in ENUMERATORS:
        return EMPTY
    first = node.args[0] if node.args else None
    literal = isinstance(first, ast.Constant) and isinstance(first.value, str)
    if name in GLOBS and literal and not any(mark in first.value for mark in "*?["):
        return EMPTY
    return ENUMERATED_ONLY


@dataclass(frozen=True)
class Summary:
    """
    Args:
        ret: Taint of what the function returns, ARG labels standing for
            its parameters.
        read: The labels of the text in it the function read itself, for
            which ret holds one label.
        plain: The presence tags of the returned expressions themselves,
            without those of the conditions around the return.
        checks: Taint of each assertion it makes.
        acts: True where it runs, writes or patches anything.
        test: True where it lives in a test module.
        cut: True where a call below it went past the depth bound, so the
            summary counts for a call at that depth alone.
        height: Calls the analysis followed below it, so one from deeper
            than DEPTH allows for them is cut whatever was analysed before.
        open: What it read before it was known, so it counts only until it
            is: the summary keys of the callers it calls back into and the
            keys of Rings.once().
        through: Its trail, none before it is analysed. It counts only while
            each function it went through that is open is in `open` as well.
    """

    ret: frozenset
    read: frozenset
    plain: frozenset
    checks: tuple
    acts: bool
    test: bool
    cut: bool
    height: int
    open: frozenset
    through: frozenset


BLANK = Summary(EMPTY, EMPTY, EMPTY, (), False, False, False, 0, EMPTY, EMPTY)
CUT = Summary(EMPTY, EMPTY, EMPTY, (), False, False, True, 0, EMPTY, EMPTY)


class CutSummaries:
    """
    Attributes:
        kept: Reader to the summary of a helper with a call below it past the
            depth bound or back into an open caller, until something it read
            has changed; a reader is a summary key and its depth.
        readers: Source to the readers that read it.
        sources: Reader to the sources it read.
        open: Readers whose analysis runs, the innermost last.
        stale: Readers dropped since their analysis began.
    """

    def __init__(self):
        self.kept = {}
        self.readers = {}
        self.sources = {}
        self.open = []
        self.stale = set()

    def link(self, reader: tuple, source) -> None:
        self.readers.setdefault(source, set()).add(reader)
        self.sources.setdefault(reader, set()).add(source)

    def read(self, *sources) -> None:
        for source in sources if self.open else ():
            self.link(self.open[-1], source)

    def drop(self, reader: tuple) -> set:
        """
        Returns:
            The sources the reader read before it was dropped.
        """
        self.kept.pop(reader, None)
        read = self.sources.pop(reader, set())
        for source in read & self.readers.keys():
            self.readers[source].discard(reader)
        return read

    def changed(self, source, root: tuple | None) -> None:
        """
        Args:
            source: What has another value from now on.
            root: The reader whose end changed it, which stays and takes over
                what the dropped readers below it read, or None.
        """
        waiting = [source]
        while waiting:
            for reader in self.readers.pop(waiting.pop(), set()) - {root}:
                self.stale.add(reader)
                waiting.append(reader)
                below = self.drop(reader) - {source}
                for read in below if root else ():
                    self.link(root, read)

    def begin(self, reader: tuple) -> None:
        self.drop(reader)
        self.stale.discard(reader)
        self.open.append(reader)

    def end(self, summary, opened) -> None:
        """
        Args:
            summary: The summary of the innermost open reader.
            opened: The source that stood for it while it was open.
        """
        reader = self.open.pop()
        fresh = reader not in self.stale
        self.changed(opened, reader)
        if fresh:
            self.kept[reader] = summary


class Work:
    """
    Attributes:
        sizes: Function to its nodes, by id.
        reached: Nodes of every function analysed at least once.
        spent: Nodes analysed, and checks taken over from a callee, at most
            REPEATS times reached: a helper is analysed again when it is
            called with other arguments or cut at another depth.
    """

    def __init__(self):
        self.sizes = {}
        self.reached = 0
        self.spent = 0

    def reach(self, function) -> int:
        if id(function) not in self.sizes:
            self.sizes[id(function)] = sum(1 for _node in ast.walk(function))
            self.reached += self.sizes[id(function)]
        return self.sizes[id(function)]

    def spend(self, path: str, function, nodes: int) -> None:
        """
        Args:
            path: The file of the function.
            function: The function analysed or called.
            nodes: What that costs.

        Raises:
            QualityError: The run costs more than its code allows.
        """
        self.spent += nodes
        if self.spent > max(FREE_NODES, REPEATS * self.reached):
            raise QualityError(f"{path}: {function.name} and the helpers around it are called in too many ways to analyse")


class Calls:
    def arguments(self, node) -> frozenset:
        """
        Returns:
            The taint of the call's arguments, evaluated once per outermost
            taint() while no binding has changed what a name holds: a
            comprehension or walrus in a later argument clears the memo, so
            parsed() and ran() would otherwise evaluate a nested call twice at
            each level, 2^depth in all; a binding that adds taint to a name
            makes the cached value stale, as `{**dict(a=x), ...}` read before
            `(x := data)` evaluates.
        """
        key = id(node)
        cached = self.supplied.get(key)
        if cached is not None and cached[0] == self.bound:
            return cached[1]
        found = self.union([*node.args, *(keyword.value for keyword in node.keywords)])
        if self.depth:
            self.undo.store(self.supplied, key, (self.bound, found))
        return found

    def passthrough(self, node) -> frozenset:
        receiver = self.taint(node.func.value) if isinstance(node.func, ast.Attribute) else EMPTY
        arguments = self.arguments(node)
        read = consumed(call_name(node.func), arguments)
        found = ((receiver | self.handed(node, receiver, arguments)) - (REAL_ONLY if read else EMPTY)) | read
        stringified = {STRUCT} if is_name(node.func, ("str",)) else set()
        return (found if call_name(node.func) in KEEPS_NAMED else found - {NAMED, KEYED}) - {PUNCTUATION, STATUS} - stringified

    def handed(self, node, receiver, arguments) -> frozenset:
        """
        Args:
            node: A call the program does not resolve.
            receiver: Taint of the object a method is called on.
            arguments: Taint of the arguments.

        Returns:
            The arguments' taint as the call's value takes it: with DATA where
            production code calls, or a builtin, a method of the data itself,
            of a literal or of a standard module shapes it; for a parser or
            loader only that of the first argument, which it parses; else
            without it, as a test calls code under test, whose result on
            data the test hands it proves that code.
        """
        if not self.scope.module.test or self.shaping(node.func, receiver):
            return arguments
        if SHAPER_NAME.search(call_name(node.func)) and node.args:
            return (arguments - DATA_ONLY) | (self.taint(node.args[0]) & DATA_ONLY)
        return arguments - DATA_ONLY

    def shaping(self, func, receiver) -> bool:
        if isinstance(func, ast.Name):
            return func.id in BUILTIN_NAMES
        return isinstance(func, ast.Attribute) and (DATA in receiver or isinstance(func.value, ast.Constant) or self.standard(func.value))

    def standard(self, node) -> bool:
        imported = self.scope.module.imports.get(node.id) if isinstance(node, ast.Name) else None
        return imported is not None and imported[0].split(".")[0] in sys.stdlib_module_names

    def receiver(self, node) -> frozenset:
        if isinstance(node.func, ast.Attribute):
            return self.taint(node.func.value)
        return self.taint(node.args[0]) if node.args else EMPTY

    def builtin(self, node) -> frozenset:
        name = call_name(node.func)
        handler = getattr(self, f"call_{name}", None)
        found = None if handler is None else handler(node)
        if found is not None:
            return found
        if os_path(node.func):
            found = self.arguments(node)
            return PATHS | (found & CARRIED) | texts(found)
        parsed = self.parsed(node) if PARSE_NAME.search(name) else None
        if parsed is not None:
            return parsed
        if RUN_NAME.search(name) or under(node.func, RUN_MODULES) or self.sends(node):
            return self.ran(node, name)
        return self.passthrough(node)

    def sends(self, node) -> bool:
        """
        Returns:
            True where the call is an HTTP request on a receiver that is not
            parsed data, whose answer is the server's, not a text read.
        """
        return requesting(node) and STRUCT not in self.taint(node.func.value)

    def ran(self, node, name: str) -> frozenset:
        """
        Returns:
            OTHER, unless the call loads a module or starts a process, whose
            path names the program rather than its input, with DATA where it
            takes a path of the repository or data handed() lets through.
        """
        arguments = self.arguments(node)
        self.acts = True
        if under(node.func, CODE_MODULES):
            return OTHER
        receiver = self.taint(node.func.value) if isinstance(node.func, ast.Attribute) else EMPTY
        handed = self.handed(node, receiver, arguments) | (receiver if self.shaping(node.func, receiver) else EMPTY)
        return OTHER | (handed & DATA_ONLY) | consumed(name, arguments)

    def parsed(self, node) -> frozenset | None:
        """
        Returns:
            The read text the call parses with STRUCT added, since a check on
            a string it holds is still one on that text, or None where it
            parses no read text.
        """
        source = self.arguments(node)
        if TEMP in source:
            return None
        if HANDLE in source:
            return self.text_label(node) | {STRUCT} | (source & DATA_ONLY)
        return (source - TAGS - {NAMED, PUNCTUATION, REAL}) | {STRUCT} if texts(source) else None

    def iterate(self, target, source) -> None:
        """
        Args:
            target: Loop or comprehension target.
            source: Iterated expression; the counter of an enumerate() takes
                no taint, its items take that of the enumerated value.
        """
        counted = isinstance(source, ast.Call) and is_name(source.func, ("enumerate",)) and source.args
        if counted and isinstance(target, ast.Tuple) and len(target.elts) == 2:
            self.bind(target.elts[1], self.taint(source.args[0]) - TAGS)
            return
        self.bind(target, self.taint(source) - TAGS)

    def call_main(self, node):
        return self.ran(node, call_name(node.func)) | STATUS_ONLY

    def call_range(self, node):
        self.arguments(node)
        return EMPTY

    def call_replace(self, node):
        if not isinstance(node.func, ast.Attribute) or len(node.args) < 2:
            return None
        found = self.passthrough(node)
        return found | {PLANTED} if texts(found) and planting(node.args[0], node.args[1]) else found

    def call_sub(self, node):
        if not is_name(getattr(node.func, "value", None), ("re", "regex")) or len(node.args) < 3:
            return None
        found = self.passthrough(node)
        return found | {PLANTED} if texts(found) and planting(node.args[0], node.args[1]) else found

    call_subn = call_sub

    def call_read_text(self, node):
        source = self.receiver(node) | self.arguments(node)
        if TEMP in source:
            return TEMP_ONLY | read_data(source)
        if isinstance(node.func, ast.Attribute) and not source & {PATH, HANDLE}:
            return source - TAGS
        return self.text_label(node) | read_data(source) | (source & ENUMERATED_ONLY)

    call_read_bytes = call_read_text
    call_getsource = call_read_text
    call_getsourcelines = call_read_text

    def call_read(self, node):
        source = self.receiver(node)
        if TEMP in source:
            return TEMP_ONLY | (source & DATA_ONLY)
        return self.text_label(node) | (source & (DATA_ONLY | ENUMERATED_ONLY)) if HANDLE in source else None

    call_readlines = call_read
    call_readline = call_read

    def call_open(self, node):
        if write_mode(node):
            self.acts = True
            return EMPTY
        if under(node.func, ARCHIVES):
            return PATHS | (self.arguments(node) & CARRIED)
        source = self.receiver(node) | self.arguments(node) | written(node)
        return frozenset({HANDLE}) | (source & TEMP_ONLY) | read_data(source) | (source & ENUMERATED_ONLY)

    def call_Path(self, node):
        source = self.receiver(node) | self.arguments(node) | written(node)
        listed = read_data(source) if call_name(node.func) in ENUMERATORS else EMPTY
        return PATHS | (source & CARRIED) | listed | enumerates(node)

    call_PurePath = call_Path
    call_PosixPath = call_Path
    call_PurePosixPath = call_Path
    call_glob = call_Path
    call_iglob = call_Path
    call_rglob = call_Path
    call_iterdir = call_Path
    call_walk = call_Path
    call_listdir = call_Path
    call_scandir = call_Path
    call_resolve = call_Path
    call_joinpath = call_Path
    call_with_suffix = call_Path
    call_with_name = call_Path
    call_with_stem = call_Path
    call_relative_to = call_Path
    call_absolute = call_Path
    call_expanduser = call_Path
    call_exists = call_Path
    call_is_file = call_Path
    call_is_dir = call_Path

    def call_isinstance(self, node):
        self.arguments(node)
        return EMPTY

    def call_deepcopy(self, node):
        found = self.arguments(node)
        return found | (frozenset({PLANTED}) if texts(found) else EMPTY)

    def call_mkdtemp(self, node):
        self.arguments(node)
        return frozenset({PATH, TEMP})

    call_mkstemp = call_mkdtemp
    call_mktemp = call_mkdtemp
    call_gettempdir = call_mkdtemp
    call_TemporaryDirectory = call_mkdtemp
    call_NamedTemporaryFile = call_mkdtemp
    call_TemporaryFile = call_mkdtemp

    def call_search(self, node):
        func = node.func
        if not isinstance(func, ast.Attribute) or not node.args:
            return None
        if not is_name(func.value, ("re", "regex")):
            return contained(self.taint(func.value), self.taint(node.args[0]))
        return contained(self.taint(node.args[0]), self.taint(node.args[1])) if len(node.args) > 1 else None

    call_match = call_search
    call_fullmatch = call_search
    call_findall = call_search
    call_finditer = call_search

    def call_startswith(self, node):
        if not isinstance(node.func, ast.Attribute):
            return None
        hay = self.taint(node.func.value)
        if not texts(hay):
            return None
        return contained(self.taint(node.args[0]) if node.args else EMPTY, hay)

    call_endswith = call_startswith
    call_count = call_startswith
    call_index = call_startswith
    call_find = call_startswith
    call_rfind = call_startswith
    call_rindex = call_startswith
