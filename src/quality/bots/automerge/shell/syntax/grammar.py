from dataclasses import dataclass, replace

from quality.bots.automerge.conditions import Unreadable
from quality.bots.automerge.shell.syntax.arithmetic import OPENED
from quality.bots.automerge.shell.syntax.parts import (
    COMMANDS,
    TEXT,
    Part,
    plain,
)
from quality.bots.automerge.shell.syntax.words import (
    EMPTYING,
    READING,
    tokens_of,
)

NESTING_LIMIT = 20
SEPARATORS = frozenset({";", "&", "\n"})
LINE_BREAK = frozenset({"\n"})
CLOSING = frozenset({"then", "elif", "else", "fi", "do", "done", "esac", "}"})
CHAINS = frozenset({"&&", "||"})


@dataclass(frozen=True)
class Simple:
    """
    Args:
        words: The words of the command, assignments before it included.
        files: (`<`, `<<`, `>` or `>>`, word) per redirection, the sign
            behind the number it stands for unless that is the usual one.
    """

    words: tuple
    files: tuple


@dataclass(frozen=True)
class Chain:
    """
    Args:
        first: The first command.
        rest: (`&&` or `||`, command) for each that follows.
    """

    first: object
    rest: tuple


@dataclass(frozen=True)
class Pipe:
    """
    Args:
        stages: Its commands in order.
        negated: True behind a `!`.
    """

    stages: tuple
    negated: bool


@dataclass(frozen=True)
class Group:
    """
    Args:
        body: The commands of `{ }`, `( )` or of a block with redirections.
        apart: True for `( )`, a shell of its own.
        files: As in Simple.
    """

    body: tuple
    apart: bool
    files: tuple


@dataclass(frozen=True)
class If:
    """
    Args:
        branches: (commands of the test, commands it opens) per `if` and `elif`.
        other: The commands of its `else`.
    """

    branches: tuple
    other: tuple


@dataclass(frozen=True)
class Loop:
    """
    Args:
        test: The commands of the test, empty for `for` and `select`.
        body: The commands it repeats.
        name: The variable of a `for`, or its `(( ))`, else empty.
        values: The words that variable goes through.
        asks: True for `select`, which has no round without an answer.
    """

    test: tuple
    body: tuple
    name: str
    values: tuple
    asks: bool = False


@dataclass(frozen=True)
class Case:
    """
    Args:
        subject: The word it compares.
        arms: (patterns, commands) per arm.
    """

    subject: tuple
    arms: tuple


@dataclass(frozen=True)
class Function:
    """
    Args:
        name: Its name.
        body: The command it runs, as the only one of a tuple.
    """

    name: str
    body: tuple


SUCCESS = Simple(((Part(TEXT, "true", False, ()),),), ())


class Parser:
    def __init__(self, tokens: tuple, depth: int):
        """
        Args:
            tokens: The result of tokens_of().
            depth: How many blocks they stand in.
        """
        self.tokens = tokens
        self.pos = 0
        self.depth = depth

    def key(self) -> str | None:
        """
        Returns:
            The next sign or unquoted word, empty at the end, None for a word
            with a quoted or filled in part.
        """
        if self.pos == len(self.tokens):
            return ""
        token = self.tokens[self.pos]
        return token if isinstance(token, str) else plain(token)

    def ahead(self) -> bool:
        return self.pos < len(self.tokens) and not isinstance(self.tokens[self.pos], str)

    def expect(self, key: str) -> None:
        if self.key() != key:
            raise Unreadable
        self.pos += 1

    def skip(self, signs: frozenset) -> None:
        while self.key() in signs:
            self.pos += 1

    def word(self) -> tuple:
        if not self.ahead():
            raise Unreadable
        self.pos += 1
        return tuple(self.whole(part) for part in self.tokens[self.pos - 1])

    def whole(self, part: Part) -> Part:
        """
        Returns:
            The Part with the commands of a substitution in place of its
            tokens.
        """
        if part.kind == COMMANDS:
            return replace(part, inner=Parser(part.inner, self.depth).body(""))
        return replace(part, inner=tuple(Parser((word,), self.depth).word() for word in part.inner)) if part.inner else part

    def words(self) -> tuple:
        found = []
        while self.ahead():
            found.append(self.word())
        return tuple(found)

    def body(self, *ends: str) -> tuple:
        """
        Args:
            ends: The signs or words that end the commands, the empty text
                for the end of the tokens.

        Returns:
            The commands up to there. One that runs in the background does
            so in a shell of its own and never fails.
        """
        found = []
        self.skip(SEPARATORS)
        while self.key() not in ends:
            node = self.chain()
            found.append(Chain(Group((node,), True, ()), (("||", SUCCESS),)) if self.key() == "&" else node)
            self.skip(SEPARATORS)
        return tuple(found)

    def chain(self):
        first = self.pipe()
        rest = []
        while (sign := self.key()) in CHAINS:
            self.pos += 1
            self.skip(LINE_BREAK)
            rest.append((sign, self.pipe()))
        return Chain(first, tuple(rest)) if rest else first

    def pipe(self):
        negated = False
        while (key := self.key()) in ("!", "time"):
            self.pos += 1
            negated = negated != (key == "!")
        stages = [self.command()]
        while self.key() == "|":
            self.pos += 1
            self.skip(LINE_BREAK)
            stages.append(self.command())
        return Pipe(tuple(stages), negated) if negated or len(stages) > 1 else stages[0]

    def command(self):
        self.depth += 1
        key = self.key()
        if self.depth > NESTING_LIMIT or key in CLOSING:
            raise Unreadable
        if key in BLOCKS:
            node = BLOCKS[key](self)
            files = self.files()
            node = Group((node,), False, files) if files else node
        else:
            node = self.simple()
        self.depth -= 1
        return node

    def files(self) -> tuple:
        found = []
        while (sign := self.key() or "").endswith((READING, EMPTYING)):
            self.pos += 1
            found.append((sign, self.word()))
        return tuple(found)

    def simple(self):
        files = self.files()
        words = self.words()
        while more := self.files():
            files += more
            words += self.words()
        if not words and not files:
            raise Unreadable
        if self.key() != "(":
            return Simple(words, files)
        if len(words) > 1 or files:
            raise Unreadable
        return self.defined(plain(words[0]))

    def defined(self, name: str | None) -> Function:
        if not name:
            raise Unreadable
        if self.key() == "(":
            self.expect("(")
            self.expect(")")
        self.skip(LINE_BREAK)
        return Function(name, (self.command(),))

    def function(self) -> Function:
        self.expect("function")
        return self.defined(plain(self.word()))

    def group(self) -> Group:
        self.expect("{")
        body = self.body("}")
        self.expect("}")
        return Group(body, False, ())

    def subshell(self) -> Group:
        self.expect("(")
        body = self.body(")")
        self.expect(")")
        return Group(body, True, ())

    def choice(self) -> If:
        branches = []
        while self.key() in ("if", "elif"):
            self.pos += 1
            test = self.body("then")
            self.expect("then")
            branches.append((test, self.body("elif", "else", "fi")))
        other = ()
        if self.key() == "else":
            self.pos += 1
            other = self.body("fi")
        self.expect("fi")
        return If(tuple(branches), other)

    def repeated(self) -> Loop:
        until = self.key() == "until"
        self.pos += 1
        test = self.body("do")
        return Loop((Pipe((Group(test, False, ()),), True),) if until else test, self.block(), "", ())

    def each(self) -> Loop:
        asks = self.key() == "select"
        self.pos += 1
        head = self.word()
        counting = head[0].text if head[0].text.startswith(OPENED) else ""
        name = plain(head) or counting
        self.skip(SEPARATORS)
        values = ()
        if self.key() == "in":
            self.pos += 1
            values = self.words()
            self.skip(SEPARATORS)
        return Loop((), self.block(), name, values, asks)

    def block(self) -> tuple:
        self.expect("do")
        body = self.body("done")
        self.expect("done")
        return body

    def case(self) -> Case:
        self.expect("case")
        subject = self.word()
        self.skip(LINE_BREAK)
        self.expect("in")
        self.skip(LINE_BREAK)
        arms = []
        while self.key() != "esac":
            arms.append(self.arm())
            self.skip(LINE_BREAK)
        self.expect("esac")
        return Case(subject, tuple(arms))

    def arm(self) -> tuple:
        if self.key() == "(":
            self.pos += 1
        patterns = [self.word()]
        while self.key() == "|":
            self.pos += 1
            patterns.append(self.word())
        self.expect(")")
        body = self.body(";;", "esac")
        if self.key() == ";;":
            self.pos += 1
        return tuple(patterns), body


BLOCKS = {
    "{": Parser.group,
    "(": Parser.subshell,
    "if": Parser.choice,
    "while": Parser.repeated,
    "until": Parser.repeated,
    "for": Parser.each,
    "select": Parser.each,
    "case": Parser.case,
    "function": Parser.function,
}


def parsed(script: str) -> tuple | None:
    """
    Args:
        script: Shell text as tokens_of() takes it.

    Returns:
        Its commands as nodes, those of a substitution as `inner` of its
        Part; None for a text the parser cannot read, such as one that ends
        inside a quote, nests more than NESTING_LIMIT blocks, or falls from
        one `case` arm through to the next.
    """
    try:
        return Parser(tokens_of(script), 0).body("")
    except (Unreadable, RecursionError):
        return None
