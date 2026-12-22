import re
from collections import Counter
from itertools import chain

from quality.embedded.program import js_value, line_at, line_starts
from quality.embedded.written.facts import (
    EXEC_BITS,
    PATH_LIMIT,
    Scope,
    Text,
    Write,
    hits,
    read_text,
    resolved,
    script_named,
    variable,
)
from quality.embedded.written.jstree import (
    DECLARING,
    Group,
    Token,
    is_operand,
    is_token,
    read_tree,
    word_of,
)

WRITE_WORD = re.compile(r"(?<![\w$])(?:write|append)File(?:Sync)?(?![\w$])")
CHMODS = frozenset(("chmod", "chmodSync"))
CALLS = CHMODS | {"writeFile", "writeFileSync", "appendFile", "appendFileSync"}
CONTROLS = frozenset(("if", "while", "for", "await", "switch", "with"))
CASTS = frozenset(("as", "satisfies"))
PATH_CALLS = frozenset(("String", "fileURLToPath", "join", "normalize", "relative", "resolve"))
PATH_FIRST_CALLS = frozenset(("URL", "basename"))
SEPARATOR = Token("mark", ",", 0)
END = ("mark", ")")


class Part:
    def __init__(self, items: list, scope: Scope, binds: Counter | None):
        """
        Args:
            items: The Tokens and Groups of one part of a Group.
            scope: The scope that evaluates them.
            binds: Gets the names when the part is a parameter or a piece of a
                pattern, else None.
        """
        self.items = items
        self.scope = scope
        self.binds = binds
        self.declared = None
        self.members = False
        self.headers = []
        self.nested = []

    def read(self) -> list:
        """
        Returns:
            (group, scope, binds) per group among the items.
        """
        for index, item in enumerate(self.items):
            if isinstance(item, Group):
                self.group(index, item)
            elif item.kind == "word":
                self.word(index, item.text)
            elif item.kind == "assign":
                self.assign(index)
            elif item.text == "=>":
                self.arrow(index)
        return self.nested

    def at(self, index: int):
        return self.items[index] if 0 <= index < len(self.items) else None

    def group(self, index: int, group: Group) -> None:
        if group.opener == "(":
            self.parentheses(index, group)
        braces = group.opener == "{"
        scope, binds = self.braces(self.at(index - 1)) if braces else (self.scope, self.binds)
        self.nested.append((group, scope, binds))

    def parentheses(self, index: int, group: Group) -> None:
        before = self.at(index - 1)
        after = self.at(index + 1)
        defined = isinstance(after, Group) and after.opener == "{"
        if word_of(before) in CALLS and not defined:
            self.scope.calls.append((before, group.parts))
        if word_of(before) in CONTROLS:
            self.headers.clear()
        else:
            self.headers.append(len(self.nested))

    def braces(self, before) -> tuple:
        """
        Args:
            before: The item in front of the `{`, None at the start of a part.

        Returns:
            (scope, binds) of a function's body behind its parentheses, of a
            class or enum body, whose assignments only name its members, of a
            block or an object literal anywhere else.
        """
        operator = isinstance(before, Token) and before.kind in ("assign", "mark") and before.text != ">"
        if self.headers and not operator and not self.members:
            return self.function(), None
        scope = self.scope.opened(function=False, inherited=True)
        if operator or not self.members:
            return scope, None if is_operand(before) else self.binds
        self.members = False
        return scope, Counter()

    def function(self) -> Scope:
        """
        Returns:
            The scope of a function with the names of the groups in
            parentheses before it: its parameters and types.
        """
        scope = self.scope.opened(function=True, inherited=True)
        for index in self.headers:
            self.nested[index] = (self.nested[index][0], scope, scope.stores)
        self.headers = []
        return scope

    def arrow(self, index: int) -> None:
        self.scope = self.function()
        name = word_of(self.at(index - 1))
        if name is not None:
            self.scope.stores[name] += 1

    def word(self, index: int, word: str) -> None:
        before = self.at(index - 1)
        if is_token(before, "."):
            return
        if word in DECLARING and self.declared is None:
            owner = self.scope.home if word == "var" else self.scope
            self.declared = (owner, word_of(self.at(index + 1)))
            self.binds = owner.stores
        elif word == "for":
            self.scope = self.scope.opened(function=False, inherited=True)
        elif word in ("in", "of"):
            self.binds = None
        elif word in ("class", "enum"):
            self.members = is_operand(self.at(index + 1))
        elif self.binds is not None:
            self.binds[word] += 1
        elif word_of(before) in ("class", "function"):
            self.scope.stores[word] += 1

    def assign(self, index: int) -> None:
        if self.binds is None:
            self.rebind(index - 1)
        elif self.declared is not None:
            owner, name = self.declared
            owner.values.append(([] if name is None else [name], self.items[index + 1 :]))
        self.binds = None

    def rebind(self, index: int) -> None:
        """
        Args:
            index: Of the item in front of an `=` that declares nothing. A
                word right behind another one is a class field or a JSX
                attribute, brackets behind an operand are an index.
        """
        target = self.at(index)
        before = self.at(index - 1)
        if isinstance(before, Token) and (is_operand(before) or before.text == "."):
            return
        if word_of(target) is not None:
            self.scope.rebound[target.text] += 1
        elif isinstance(target, Group) and not isinstance(before, Group):
            self.nested[-1] = (target, self.scope, self.scope.rebound)


def collected(tree: Group) -> Scope:
    """
    Args:
        tree: See read_tree().

    Returns:
        The scope of the file, holding the scopes of its functions, blocks and
        loops.
    """
    root = Scope(Counter(), None, True)
    stack = [(tree, root, None)]
    while stack:
        group, scope, binds = stack.pop()
        for items in group.parts:
            stack += Part(items, scope, binds).read()
    return root


def string_of(item) -> str | None:
    """
    Args:
        item: A Token, a Group or None.

    Returns:
        The value of a string literal, of a template without what its `${}`
        insert; None for anything else.
    """
    if isinstance(item, Token):
        return js_value(item.text) if item.kind == "string" else None
    if item is None or item.opener != "`":
        return None
    return "".join(js_value(each.text) for each in item.parts[0] if isinstance(each, Token))


def uncast(items: list) -> list:
    casts = (index for index, item in enumerate(items) if index and word_of(item) in CASTS)
    return items[: next(casts, len(items))]


def single(items: list):
    """
    Args:
        items: An expression.

    Returns:
        Its only Token or Group, a type cast left out; None when it has more.
    """
    plain = uncast(items)
    return plain[0] if len(plain) == 1 else None


def text_of(items: list, names: dict) -> Text | None:
    item = single(items)
    word = word_of(item)
    if word is not None:
        return names[word][-1].text
    text = string_of(item)
    return None if text is None else read_text(text)


def last_part(items: list) -> list:
    """
    Args:
        items: A piece of a path that ends in a Group.

    Returns:
        What the group ends in: the last argument of a path function, the
        first one of `URL` and `basename`, the last piece of a template or
        of plain parentheses; nothing for an index and any other call.
    """
    group = items[-1]
    before = items[-2] if len(items) > 1 else None
    name = word_of(before)
    parts = [part for part in group.parts if part]
    if not parts or group.opener == "[":
        return []
    if name in PATH_FIRST_CALLS:
        return parts[0]
    called = group.opener == "(" and is_operand(before)
    return [] if called and name not in PATH_CALLS else parts[-1]


def ends_in_script(items: list, names: dict) -> bool:
    """
    Args:
        items: Expression of a target path.
        names: See resolved().

    Returns:
        Whether the part it ends in is a string with a shell or PHP suffix,
        or a name bound to such a path; False after PATH_LIMIT groups.
    """
    end = uncast(items)
    for _ in range(PATH_LIMIT):
        if not end or not isinstance(end[-1], Group):
            break
        end = uncast(last_part(end))
    *before, last = [None, None, *end[-2:]]
    word = word_of(last)
    if word is not None:
        return not is_token(before[-1], ".") and names[word][-1].script_path
    text = string_of(last)
    return text is not None and script_named(text)


def value_of(items: list, names: dict) -> tuple:
    return text_of(items, names), ends_in_script(items, names)


def path_key(items: list, names: dict) -> tuple | None:
    """
    Args:
        items: Expression of a target path.
        names: See resolved().

    Returns:
        Its tokens, literals by value, equal for two expressions that spell
        the same path; None when it has more than PATH_LIMIT of them or reads
        a name without a variable().
    """
    key = []
    stack = [iter(items)]
    before = None
    while stack and len(key) <= PATH_LIMIT:
        item = next(stack[-1], None)
        if item is None:
            stack.pop()
            key.append(END)
        elif isinstance(item, Group):
            stack.append(chain.from_iterable(chain(part, (SEPARATOR,)) for part in item.parts if part))
            key.append(("mark", item.opener))
        else:
            key.append(token_key(item, before, names))
        before = item
    return None if len(key) > PATH_LIMIT or None in key else tuple(key)


def token_key(token: Token, before, names: dict) -> tuple | None:
    if token.kind == "word" and not is_token(before, "."):
        return variable(token.text, names)
    return (token.kind, js_value(token.text) if token.kind == "string" else token.text)


def mode_executable(items: list) -> bool:
    """
    Args:
        items: Expression of a file mode.

    Returns:
        Whether the mode sets an execute bit: a string and a number with a
        leading zero are octal; a mode that cannot be read counts as
        executable.
    """
    item = single(items)
    text = string_of(item)
    digits = text if text is not None else word_of(item) or ""
    octal = text is not None or (digits.startswith("0") and digits.isdigit())
    try:
        return bool(int(digits, 8 if octal else 0) & EXEC_BITS)
    except ValueError:
        return True


def option_executable(items: list) -> bool:
    options = single(items)
    if not isinstance(options, Group) or options.opener != "{":
        return False
    modes = (part[2:] for part in options.parts if part and "mode" in (word_of(part[0]), string_of(part[0])))
    return any(mode_executable(mode) for mode in modes)


def write_of(line: int, args: list, names: dict) -> Write | None:
    text = text_of(args[1], names) if len(args) > 1 else None
    if text is None:
        return None
    executable = len(args) > 2 and option_executable(args[2])
    return Write(line, text, ends_in_script(args[0], names), path_key(args[0], names), executable)


def javascript_written(text: str) -> list:
    """
    Args:
        text: JavaScript or TypeScript source.

    Returns:
        (line, name, lines) per writeFile, writeFileSync, appendFile or
        appendFileSync call whose text, a literal or a name bound to one, is a
        program: see is_program().
    """
    if WRITE_WORD.search(text) is None:
        return []
    starts = line_starts(text)
    writes = []
    executables = set()
    for scope, names in resolved(collected(read_tree(text)), value_of):
        for word, args in scope.calls:
            if word.text not in CHMODS:
                writes.append(write_of(line_at(starts, word.start), args, names))
            elif len(args) > 1 and mode_executable(args[1]):
                executables.add(path_key(args[0], names))
    return hits(writes, executables)
