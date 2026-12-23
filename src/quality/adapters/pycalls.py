import ast
import sys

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


def written(node) -> frozenset:
    """
    Returns:
        WRITTEN where a path or a file is opened from a string literal, as
        `Path('roles')` or `open('setup.cfg')`.
    """
    first = node.args[0] if node.args else None
    literal = isinstance(first, ast.Constant) and isinstance(first.value, str) and first.value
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
            self.supplied[key] = (self.bound, found)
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
