import re
from dataclasses import dataclass, field
from itertools import dropwhile

from quality.bots.automerge.conditions import Unreadable
from quality.bots.automerge.shell.syntax.parts import (
    COMMANDS,
    ENCLOSED,
    MARK,
    TEXT,
    VARIABLE,
    WORDS,
    Part,
    marked,
    plain,
)
from quality.embedded.statements import HEREDOC, closing, line_end, unquoted

DEPTH_LIMIT = 8
GAP = r"(?:\\\r?\n)+"
GAPS = re.compile(GAP)
CONTINUED = re.compile(r"\\\r?\n|(\\.)")
SPLIT = re.compile(
    rf"""\$(?:{GAP}[\w({{'@*#?$!-]|[A-Za-z_]\w*{GAP}\w)|\$?\({GAP}\(|<<-?[ \t]*{GAP}"""
    rf"""|&{GAP}[&>]|\|{GAP}[|&]|;{GAP}[;&]|[<>]{{1,2}}{GAP}[<>&|(]"""
)
TORN = re.compile(rf"{GAP}[^\s;&|<>()]")
PLAIN = re.compile(rf"""(?:[^ \t\r\n\\'"`$()<>;&|#\0]+|{GAP})+""")
QUOTED = re.compile(rf"""(?:[^\\"`$\0]+|{GAP})+""")
ANSI = re.compile(r"\$'((?:[^'\\]|\\.)*)'", re.DOTALL)
TICKS = re.compile(r"`((?:[^`\\]|\\.)*)`", re.DOTALL)
ESCAPED = re.compile(r"\\([\\`$])")
NAME = re.compile(r"[A-Za-z_]\w*|[0-9@*#?$!-]")
ASSIGNED = re.compile(r"([A-Za-z_]\w*)(?:(\[[^\]]*\]=|\+=)|=)")
REDIRECT = re.compile(r"<<<|<>|>>|>\||[<>]&?")
KEEPS_BACKSLASH = '"\\$`'
OPENING = frozenset({"if", "then", "elif", "else", "do", "while", "until", "for", "!", "{", "time"})
PATTERN = "@("
EMPTYING, APPENDING, READING, HERE = ">", ">>", "<", "<<"
USUAL = {READING: "0", EMPTYING: "1"}


def assigned(word: tuple) -> re.Match | None:
    """
    Returns:
        The match of ASSIGNED when the word assigns a variable.
    """
    first = word[0]
    return ASSIGNED.match(first.text) if first.kind == TEXT and not first.quoted else None


def joined(text: str) -> str:
    """
    Returns:
        The text of a substitution without its line continuations.
    """
    return CONTINUED.sub(r"\1", text)


def behind_assigned(words: tuple) -> tuple:
    return tuple(dropwhile(lambda word: assigned(word) is not None, words))


@dataclass
class Level:
    """
    Args:
        closer: The character that ends it, empty for a whole script.
        tokens: The words, as tuples of Parts, and the signs read so far.
        word: The Parts of the word being read, None between words.
        start: True where a command can start.
        blocks: The `(` and `case` that are open in it, so a `)` that ends a
            pattern closes nothing; PATTERN for a `(` inside a word of a test.
        test: True inside `[[ ]]`.
        heredocs: (place in tokens, delimiter, tabs stripped, filled in) per
            here-document whose lines follow the next line break.
    """

    closer: str
    tokens: list = field(default_factory=list)
    word: list | None = None
    start: bool = True
    blocks: list = field(default_factory=list)
    test: bool = False
    heredocs: list = field(default_factory=list)


class Lexer:
    def __init__(self, text: str, depth: int):
        """
        Args:
            text: Shell text.
            depth: How many substitutions it stands in.
        """
        self.text = text
        self.pos = 0
        self.depth = depth
        self.level = Level("")

    def read(self, closer: str) -> tuple:
        """
        Args:
            closer: The character that ends what is read, empty for all.

        Returns:
            Its tokens: words as tuples of Parts, signs as text.
        """
        outer, self.level = self.level, Level(closer)
        self.depth += 1
        if self.depth > DEPTH_LIMIT:
            raise Unreadable
        while not self.closed():
            char = self.text[self.pos]
            if char in HANDLERS:
                self.whole()
                HANDLERS[char](self)
            else:
                self.plain()
        found, self.level = self.level.tokens, outer
        self.depth -= 1
        return tuple(found)

    def whole(self) -> None:
        """
        Raises:
            Unreadable: Where a line continuation splits the sign or the name
                of the variable that starts here.
        """
        if SPLIT.match(self.text, self.pos):
            raise Unreadable

    def closed(self) -> bool:
        level = self.level
        ended = self.pos >= len(self.text)
        if ended and level.closer:
            raise Unreadable
        if not ended and (self.text[self.pos] != level.closer or self.testing()):
            return False
        self.end_word()
        if not ended and level.blocks:
            return False
        self.pos += 1
        return True

    def testing(self) -> bool:
        """
        Returns:
            Whether the next character stands inside `[[ ]]`.
        """
        if self.level.test and plain(self.level.word or ()) == "]]":
            self.end_word()
        return self.level.test

    def add(self, kind: str, text: str, quoted: bool, inner: tuple) -> None:
        if self.level.word is None:
            self.level.word = []
        self.level.word.append(Part(kind, text, quoted, inner))

    def end_word(self) -> None:
        level = self.level
        word, level.word = level.word, None
        if word is None:
            return
        level.tokens.append(tuple(word))
        name = plain(word)
        if level.test:
            level.test = name != "]]"
        elif level.start:
            level.test = name == "[["
            level.start = name in OPENING
            if name == "case":
                level.blocks.append(name)
            while name == "esac" and level.blocks and level.blocks.pop() != "case":
                pass

    def sign(self, text: str, length: int) -> None:
        self.end_word()
        self.level.tokens.append(text)
        self.level.start = True
        self.pos += length

    def literal(self, length: int) -> None:
        self.add(TEXT, self.text[self.pos : self.pos + length], True, ())
        self.pos += length

    def plain(self) -> None:
        run = PLAIN.match(self.text, self.pos)
        self.add(TEXT, GAPS.sub("", run.group()), False, ())
        self.pos = run.end()

    def blank(self) -> None:
        self.end_word()
        self.pos += 1

    def mark(self, kind: str) -> None:
        found = MARK.match(self.text, self.pos)
        if found is None:
            self.pos += 1
        else:
            self.add(kind, found.group(), False, ())
            self.pos = found.end()

    def escape(self) -> None:
        gap = GAPS.match(self.text, self.pos)
        if gap is None:
            self.add(TEXT, self.text[self.pos + 1 : self.pos + 2], True, ())
        self.pos = self.pos + 2 if gap is None else gap.end()

    def single(self) -> None:
        end = self.text.find("'", self.pos + 1)
        if end < 0:
            raise Unreadable
        for part in marked(self.text[self.pos + 1 : end]):
            self.add(part.kind, part.text, True, ())
        self.pos = end + 1

    def double(self) -> None:
        if self.text.startswith('""', self.pos):
            self.add(TEXT, "", True, ())
        self.pos += 1
        while not self.text.startswith('"', self.pos):
            self.inside()
        self.pos += 1

    def inside(self) -> None:
        run = QUOTED.match(self.text, self.pos)
        if run is not None:
            self.add(TEXT, GAPS.sub("", run.group()), True, ())
            self.pos = run.end()
        elif self.pos >= len(self.text):
            raise Unreadable
        elif self.text[self.pos] == "\\":
            pair = self.text[self.pos : self.pos + 2]
            self.add(TEXT, pair[1:] if pair[1:] in KEEPS_BACKSLASH else pair, True, ())
            self.pos += 2
        elif self.text[self.pos] == "$":
            self.whole()
            self.dollar(True)
        elif self.text[self.pos] == "`":
            self.tick(True)
        else:
            self.mark(ENCLOSED)

    def shown(self) -> tuple:
        """
        Returns:
            The whole text as one word, read as between double quotes, which
            stand for themselves in it.
        """
        if self.depth > DEPTH_LIMIT:
            raise Unreadable
        self.level.word = []
        while self.pos < len(self.text):
            if self.text[self.pos] == '"':
                self.literal(1)
            elif self.text.startswith('\\"', self.pos):
                self.literal(2)
            else:
                self.inside()
        return tuple(self.level.word)

    def commands_in(self, text: str) -> tuple:
        """
        Args:
            text: What stands inside a `${ }` or `(( ))`.

        Returns:
            One word with the substitutions in it, no word without any.
        """
        parts = Lexer(text, self.depth + 1).shown() if "$" in text or "`" in text else ()
        found = tuple(part for part in parts if part.kind == COMMANDS or part.inner)
        return (found,) if found else ()

    def tick(self, quoted: bool) -> None:
        found = TICKS.match(self.text, self.pos)
        if found is None:
            raise Unreadable
        text = ESCAPED.sub(r"\1", found.group(1))
        self.add(COMMANDS, joined(text), quoted, Lexer(text, self.depth).read(""))
        self.pos = found.end()

    def substitution(self, quoted: bool) -> None:
        start = self.pos + 2
        self.pos = start
        inner = self.read(")")
        self.add(COMMANDS, joined(self.text[start : self.pos - 1]), quoted, inner)

    def ansi(self) -> bool:
        """
        Returns:
            Whether a `$' '` string stood here and was read.
        """
        found = ANSI.match(self.text, self.pos)
        if found is not None:
            self.add(TEXT, found.group(1), True, ())
            self.pos = found.end()
        return found is not None

    def dollar(self, quoted: bool) -> None:
        after = self.text[self.pos + 1 : self.pos + 3]
        name = NAME.match(self.text, self.pos + 1)
        if after == "((":
            self.arithmetic(self.pos + 3)
        elif after[:1] == "(":
            self.substitution(quoted)
        elif after[:1] == "{":
            self.parameter(quoted)
        elif name is not None:
            self.add(VARIABLE, name.group(), quoted, ())
            self.pos = name.end()
        elif quoted or not self.ansi():
            self.literal(1)

    def arithmetic(self, start: int) -> None:
        """
        Args:
            start: Where the text behind the `((` starts.
        """
        end = closing(self.text, start - 1, "(")
        self.add(TEXT, "\0".join(joined(self.text[self.pos : end]).split()), True, self.commands_in(self.text[start : end - 2]))
        self.pos = end

    def parameter(self, quoted: bool) -> None:
        end = closing(self.text, self.pos + 2, "{")
        if self.text[end - 1] != "}":
            raise Unreadable
        text = self.text[self.pos + 2 : end - 1]
        self.add(VARIABLE, joined(text), quoted, self.commands_in(text))
        self.pos = end

    def left(self) -> None:
        level = self.level
        if self.testing():
            self.group()
        elif level.word is not None and ASSIGNED.fullmatch(plain(level.word) or ""):
            self.pos += 1
            self.add(WORDS, "", False, tuple(token for token in self.read(")") if not isinstance(token, str)))
        elif level.start and level.word is None and self.text.startswith("((", self.pos):
            self.arithmetic(self.pos + 2)
        else:
            self.sign("(", 1)
            level.blocks.append("(")

    def group(self) -> None:
        opened = self.level.word is None
        self.level.blocks.append("(" if opened else PATTERN)
        self.literal(1)
        if opened:
            self.end_word()

    def right(self) -> None:
        blocks = self.level.blocks
        opened = blocks[-1:] == ["("]
        if not self.testing():
            self.sign(")", 1)
        elif opened:
            self.end_word()
            self.literal(1)
            self.end_word()
        else:
            self.literal(1)
        if opened or blocks[-1:] == [PATTERN]:
            blocks.pop()

    def redirect(self) -> None:
        level = self.level
        if self.testing():
            self.literal(1)
        elif self.text.startswith("(", self.pos + 1):
            self.substitution(True)
        else:
            sign = next((sign for sign in (APPENDING, HERE) if self.text.startswith(sign, self.pos)), self.text[self.pos])
            number = plain(level.word or ()) or ""
            if number.isdigit():
                level.word = None
                sign = sign if number == USUAL[sign[0]] else number + sign
            self.end_word()
            level.tokens.append(sign)
            self.target()

    def target(self) -> None:
        heredoc = None if self.text.startswith("<<<", self.pos) else HEREDOC.match(self.text, self.pos)
        if heredoc is None:
            self.pos = REDIRECT.match(self.text, self.pos).end()
            return
        if TORN.match(self.text, heredoc.end()):
            raise Unreadable
        delimiter = unquoted(heredoc.group(2))
        level = self.level
        level.heredocs.append((len(level.tokens), delimiter, heredoc.group(1) == "-", delimiter == heredoc.group(2)))
        level.tokens.append(())
        self.pos = heredoc.end()

    def operator(self) -> None:
        char = self.text[self.pos]
        doubled = self.text.startswith(char * 2, self.pos)
        if self.testing():
            self.literal(2 if doubled else 1)
        elif self.text.startswith("&>", self.pos):
            self.blank()
        elif self.text.startswith("|&", self.pos):
            self.sign("|", 2)
        else:
            self.sign(char * 2 if doubled else char, 2 if doubled else 1)

    def semicolon(self) -> None:
        found = next(sign for sign in (";;&", ";&", ";;", ";") if self.text.startswith(sign, self.pos))
        self.sign(found, len(found))

    def newline(self) -> None:
        level = self.level
        if self.testing():
            self.blank()
            return
        self.sign("\n", 1)
        for place, delimiter, strip, open_text in level.heredocs:
            text = self.lines(delimiter, strip, open_text)
            level.tokens[place] = Lexer(text, self.depth + 1).shown() if open_text else tuple(marked(text))
        level.heredocs.clear()

    def lines(self, delimiter: str, strip: bool, open_text: bool) -> str:
        """
        Args:
            delimiter: The line that ends them.
            strip: True when tabs in front of it do not count.
            open_text: True when a line that ends in a backslash goes on in
                the next one.

        Returns:
            The lines up to the one that is the delimiter.
        """
        start = before = self.pos
        held = []
        while self.pos < len(self.text):
            end = line_end(self.text, self.pos)
            line = self.text[self.pos : end].removesuffix("\r")
            self.pos = min(end + 1, len(self.text))
            if open_text and (len(line) - len(line.rstrip("\\"))) % 2:
                held.append(line[:-1])
                continue
            line = "".join([*held, line])
            if (line.lstrip("\t") if strip else line) == delimiter:
                return self.text[start:before]
            before = self.pos
            held.clear()
        return self.text[start:]

    def comment(self) -> None:
        if self.level.word is None:
            self.pos = line_end(self.text, self.pos)
        else:
            self.literal(1)


HANDLERS = {
    " ": Lexer.blank,
    "\t": Lexer.blank,
    "\r": Lexer.blank,
    "\n": Lexer.newline,
    "\0": lambda lexer: lexer.mark(VARIABLE),
    "\\": Lexer.escape,
    "'": Lexer.single,
    '"': Lexer.double,
    "`": lambda lexer: lexer.tick(False),
    "$": lambda lexer: lexer.dollar(False),
    "(": Lexer.left,
    ")": Lexer.right,
    "<": Lexer.redirect,
    ">": Lexer.redirect,
    "&": Lexer.operator,
    "|": Lexer.operator,
    ";": Lexer.semicolon,
    "#": Lexer.comment,
}


def tokens_of(script: str) -> tuple:
    """
    Args:
        script: Shell text; `\\0<n>\\0` in it stands for an expression GitHub
            fills in.

    Returns:
        Its words, each a tuple of Parts, and its signs as text, in order. A
        redirection comes as `<` or `>` with its target as the next word, a
        here-document or here-string as `<<` with its text as that word. Raises Unreadable for text
        that ends inside a quote or substitution or nests too deep.
    """
    return Lexer(script, 0).read("")
