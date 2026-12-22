import re
from collections import Counter
from typing import NamedTuple

GAP = re.compile(r"(?:\s++|//[^\n]*+|/\*.*?(?:\*/|\Z))*+", re.DOTALL)
TOKEN = re.compile(
    r"""(?P<word>[\w$]++)"""
    r"""|(?P<string>'(?:[^'\\\n]|\\.)*+'?|"(?:[^"\\\n]|\\.)*+"?|`(?:[^`\\$]|\\.|\$(?!\{))*+`)"""
    r"""|(?P<assign>(?:[-+*/%&|^]|\*\*|<<|>>>?|&&|\|\||\?\?)?=(?![=>]))"""
    r"""|(?P<mark>=>|\.\.\.|[=!<>]=++|.)""",
    re.DOTALL,
)
REGEX = re.compile(r"(?P<regex>/(?:[^/\\\[\n]|\\[^\n]|\[(?:[^\]\\\n]|\\[^\n])*+\]?+)*+/?+[\w$]*+)")
CHUNK = re.compile(r"(?:[^`\\$]|\\.?+|\$(?!\{))*+", re.DOTALL)
OPENERS = frozenset("([{`")
CLOSERS = {")": "(", "]": "[", "}": "{"}
DECLARING = frozenset(("const", "let", "var"))
PREFIXES = DECLARING | frozenset("await case delete do else in instanceof new of return throw typeof yield".split())


class Token(NamedTuple):
    kind: str
    text: str
    start: int


class Group:
    def __init__(self, opener: str):
        """
        Args:
            opener: The bracket or backtick it starts with, empty for a file.
        """
        self.opener = opener
        self.parts = [[]]
        self.types = 0

    def last(self):
        return self.parts[-1][-1] if self.parts[-1] else None

    def split(self, start: list) -> None:
        """
        Args:
            start: What the next part starts with.
        """
        self.parts.append(start)
        self.types = 0

    def add(self, token: "Token") -> None:
        """
        Args:
            token: The next one of the last part; `types` counts the lists of
                type arguments open behind it.
        """
        last = self.last()
        name = word_of(last)
        if token.text == ">":
            self.types = max(0, self.types - 1)
        elif token.text == "<" and name is not None and name[0].isupper() and last.start + len(name) == token.start:
            self.types += 1
        self.parts[-1].append(token)


def word_of(item) -> str | None:
    return item.text if isinstance(item, Token) and item.kind == "word" else None


def is_token(item, text: str) -> bool:
    return isinstance(item, Token) and item.text == text


def is_operand(item) -> bool:
    """
    Args:
        item: A Token, a Group or None.

    Returns:
        Whether an expression can end in it, so that a slash behind it
        divides.
    """
    if isinstance(item, Token):
        return item.kind in ("string", "regex") or (item.kind == "word" and item.text not in PREFIXES)
    return item is not None


def starts_statement(token: Token, last) -> bool:
    """
    Args:
        token: The first one of a line.
        last: The Token or Group in front of it, None at the start of a part.

    Returns:
        Whether the line break ends the statement in front of it.
    """
    declares = last is not None and token.text in DECLARING
    return declares or (token.kind != "assign" and is_operand(last))


class Reader:
    def __init__(self, text: str):
        self.text = text
        self.root = Group("")
        self.stack = [self.root]
        self.opened = Counter()

    def read(self) -> Group:
        pos = 0
        while pos < len(self.text):
            pos = self.template(pos) if self.stack[-1].opener == "`" else self.code(pos)
        return self.root

    def code(self, pos: int) -> int:
        start = GAP.match(self.text, pos).end()
        group = self.stack[-1]
        last = group.last()
        regex = self.text.startswith("/", start) and not is_operand(last) and not is_token(last, "<")
        found = (REGEX if regex else TOKEN).match(self.text, start)
        if found is None:
            return len(self.text)
        token = Token(found.lastgroup, found.group(), start)
        if token.kind == "mark":
            self.mark(token)
            return found.end()
        if "\n" in self.text[pos:start] and starts_statement(token, last):
            group.split([])
        group.add(token)
        return found.end()

    def mark(self, token: Token) -> None:
        group = self.stack[-1]
        if token.text in OPENERS:
            self.open(token.text)
        elif token.text in CLOSERS:
            self.close(CLOSERS[token.text])
        elif token.text == ";":
            group.split([])
        elif token.text == "," and not group.types:
            group.split([item for item in group.parts[-1][:2] if word_of(item) in DECLARING])
        else:
            group.add(token)

    def open(self, opener: str) -> None:
        group = Group(opener)
        self.stack[-1].parts[-1].append(group)
        self.stack.append(group)
        self.opened[opener] += 1

    def close(self, opener: str) -> None:
        while self.opened[opener]:
            group = self.stack.pop()
            self.opened[group.opener] -= 1
            if group.opener == opener:
                return

    def template(self, pos: int) -> int:
        chunk = CHUNK.match(self.text, pos)
        if chunk.group():
            self.stack[-1].parts[-1].append(Token("string", f"`{chunk.group()}`", pos))
        if self.text.startswith("${", chunk.end()):
            self.open("{")
            return chunk.end() + 2
        self.close("`")
        return chunk.end() + 1


def read_tree(text: str) -> Group:
    """
    Args:
        text: JavaScript or TypeScript source.

    Returns:
        A Group of the whole file. The parts of a group are what its commas,
        semicolons and statement line breaks separate: lists of Tokens and
        Groups, without comments; `const a = 1, b = 2` gives two parts that
        both start with `const`, a comma in `Map<string, number>` separates
        nothing. A template with `${}` is a Group of string tokens and `{`
        groups, any other literal one Token. A string nothing closes runs to
        the end of its line, a template or comment to the end of the text.
    """
    return Reader(text).read()
