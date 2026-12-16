import bisect
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from quality.kinds import interpreter_name

SHELLS = frozenset({"sh", "bash", "dash", "zsh"})
SHELL_FLAG = re.compile(r"-[A-Za-z]*c[A-Za-z]*")
CODE_FLAGS = {
    **dict.fromkeys(SHELLS, SHELL_FLAG),
    "python": re.compile(r"-[A-Za-z]*c"),
    "node": re.compile(r"-e|--eval"),
    "php": re.compile(r"-r"),
    "perl": re.compile(r"-[A-Za-z]*[eE]"),
    "ruby": re.compile(r"-[A-Za-z]*e"),
}
FLAGS = tuple({id(flag): flag for flag in CODE_FLAGS.values()}.values())
VALUE_OPTION = re.compile(r"[-+][A-Za-z]*[oOXW]|--require")
IGNORED = frozenset({"comment", "blank"})
PRINTERS = frozenset({"echo", "printf", "print", ":"})
PLACEHOLDER = "\x00"
SINGLE = "'"
DOUBLE = '"'
ANSI = "$'"
TOKEN_PATTERN = r"""(?x)
    (?P<newline>\n)
    | (?P<escape>\\.)
    | (?P<comment>(?<![^\s;&|()<>])\#[^\n]*)
    | (?P<herestring><<<)
    | (?P<heredoc><<-?)
    | (?P<quote>\$'|'|")
    | (?P<parameter>BRACED\$\w+)
    | (?P<subst>\$\(|`)
    | (?P<redirect>[<>]&?)
    | (?P<operator>[;&|(){}])
    | (?P<blank>[^\S\n]+)
    | (?P<word>[^\s\\'"`;&|(){}<>\#$]+|[$\#\\])
    """
TOKENS = re.compile(TOKEN_PATTERN.replace("BRACED", r"\$\{[^}\n]*\}|"), re.S)
UNBRACED_TOKENS = re.compile(TOKEN_PATTERN.replace("BRACED", ""), re.S)
DELIMITER = re.compile(r"""[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|\\?([^\s;&|<>()'"]+))""")
QUOTE_ENDS = {SINGLE: re.compile(r"[^']*'"), ANSI: re.compile(r"(?:[^'\\]|\\.)*'", re.S)}
DOUBLE_TOKENS = re.compile(r'\\.|\$\(|`|"', re.S)
SUBST_TOKENS = re.compile(r"""\\.|'|"|\$\(|\(|\)""", re.S)
BACKTICK_END = re.compile(r"(?:[^`\\]|\\.)*`", re.S)
DOUBLE_ESCAPE = re.compile(r'\\([\\"$`])')


class Tokens:
    def __init__(self, text: str):
        self.text = text
        self.brace = -1
        self.newline = -1

    def match(self, pos: int) -> re.Match:
        """
        Args:
            pos: Position to read a token at; never lower than in an earlier
                call, so the next `}` and newline are looked up once.

        Returns:
            The match of TOKENS, read without the braced parameter where no
            `}` closes it on its line, so a line of `${` is not rescanned at
            every `$`.
        """
        if self.text.startswith("${", pos) and not self.closes(pos + 2):
            return UNBRACED_TOKENS.match(self.text, pos)
        return TOKENS.match(self.text, pos)

    def closes(self, pos: int) -> bool:
        if self.brace < pos:
            self.brace = self.find("}", pos)
        if self.newline < pos:
            self.newline = self.find("\n", pos)
        return self.brace < self.newline

    def find(self, mark: str, pos: int) -> int:
        found = self.text.find(mark, pos)
        return len(self.text) + 1 if found < 0 else found


@dataclass(frozen=True)
class Body:
    """
    Args:
        line: Line of the interpreter word, counted from 0 in the scanned text.
        name: That word, or None for a heredoc fed to no interpreter.
        text: The body as the interpreter reads it.
        start: Line the body starts on, counted as `line` is.
    """

    line: int
    name: str | None
    text: str
    start: int


def quote_end(text: str, start: int, quote: str) -> int:
    """
    Args:
        text: Shell text.
        start: Position right after an opening quote.
        quote: That quote: `'`, `"` or `$'`.

    Returns:
        The position after its closing quote, or the end of the text.
    """
    if quote == DOUBLE:
        return double_end(text, start)
    found = QUOTE_ENDS[quote].match(text, start)
    return len(text) if found is None else found.end()


def double_end(text: str, pos: int) -> int:
    found = DOUBLE_TOKENS.search(text, pos)
    while found is not None and found.group() != DOUBLE:
        mark = found.group()
        pos = substitution_end(text, found.end(), mark) if mark in ("$(", "`") else found.end()
        found = DOUBLE_TOKENS.search(text, pos)
    return len(text) if found is None else found.end()


def substitution_end(text: str, pos: int, opener: str) -> int:
    """
    Args:
        text: Shell text.
        pos: Position right after `$(` or a backtick.
        opener: That opener.

    Returns:
        The position after what closes it, quotes and nested parentheses
        skipped, or the end of the text.
    """
    close = substitution_close(text, pos, opener)
    return len(text) if close is None else close + 1


def substitution_close(text: str, pos: int, opener: str) -> int | None:
    """
    Args:
        text: Shell text.
        pos: Position right after `$(` or a backtick.
        opener: That opener.

    Returns:
        The position of what closes it, quotes and nested parentheses
        skipped, or None when the text ends first.
    """
    if opener == "`":
        found = BACKTICK_END.match(text, pos)
        return None if found is None else found.end() - 1
    depth = 1
    while depth:
        found = SUBST_TOKENS.search(text, pos)
        if found is None:
            return None
        mark, pos = found.group(), found.end()
        if mark in (SINGLE, DOUBLE):
            pos = quote_end(text, pos, mark)
        elif mark in ("$(", "("):
            depth += 1
        elif mark == ")":
            depth -= 1
    return pos - 1


def is_option(word: str) -> bool:
    return word[:1] in ("-", "+")


def hop(words: list, place: int) -> int | None:
    """
    Args:
        words: As for interpreters_before().
        place: Place of a word that is no interpreter.

    Returns:
        The place before it that may hold the interpreter its options belong
        to, or None where the word is no option nor an option's value.
    """
    if is_option(words[place]):
        return place - 1
    if place and VALUE_OPTION.fullmatch(words[place - 1]):
        return place - 2
    return None


def interpreters_before(words: list) -> list:
    """
    Args:
        words: The words of one command up to a body, PLACEHOLDER for a
            word that is no plain text, no printer first.

    Returns:
        Per place the place of the interpreter the words up to and including
        it hand their options to, or None, in one pass.
    """
    found = []
    for place in range(len(words)):
        found.append(caller_at(words, found, place))
    return found


def caller_at(words: list, found: list, place: int) -> int | None:
    """
    Args:
        words: As for interpreters_before().
        found: The interpreters_before() result of the words before place.
        place: Place of the word to judge.

    Returns:
        The interpreters_before() result at place, read from the word, the
        one before it and found alone.
    """
    if interpreter_name(words[place]) in CODE_FLAGS:
        return place
    back = hop(words, place)
    return None if back is None or back < 0 else found[back]


def flags_after(words: list, flag: re.Pattern) -> list:
    """
    Args:
        words: As for interpreters_before().
        flag: The code flag to look for.

    Returns:
        Per place the first place at or after it whose word is the flag, the
        length of words where none is.
    """
    first = [len(words)] * (len(words) + 1)
    for place in range(len(words) - 1, -1, -1):
        first[place] = place if flag.fullmatch(words[place]) else first[place + 1]
    return first


class Scanner:
    def __init__(self, text: str):
        self.text = text
        self.lines = text.split("\n")
        self.starts = [0]
        for line in self.lines[:-1]:
            self.starts.append(self.starts[-1] + len(line) + 1)
        self.places = {}
        for place, line in enumerate(self.lines):
            self.places.setdefault(line.strip(), []).append(place)
        self.clear_words()
        self.pending = []
        self.bodies = []
        self.here_string = False
        self.redirecting = False
        self.pos = 0
        self.tokens = Tokens(text)

    def scan(self) -> list:
        """
        Returns:
            Every Body of the text in order of the scan, nested ones not.
        """
        while self.pos < len(self.text):
            found = self.tokens.match(self.pos)
            self.pos = found.end()
            if found.lastgroup not in IGNORED:
                getattr(self, found.lastgroup)(found)
        return self.bodies

    def line_of(self, pos: int) -> int:
        return bisect.bisect_right(self.starts, pos) - 1

    def clear_words(self) -> None:
        self.words = []
        self.texts = []
        self.callers = []
        self.flagged = {}

    def call(self, fed: bool) -> tuple | None:
        """
        Args:
            fed: Whether the body reaches the interpreter on stdin, as a
                heredoc or here-string, so no code flag is needed.

        Returns:
            The (word, line) of the interpreter that runs the next word or
            stdin as code, or None, also when a printer such as `echo`
            starts the command; read from the state add() carries, so a
            line of many words costs no rescan per body.
        """
        if not self.texts or PurePosixPath(self.texts[0]).name in PRINTERS:
            return None
        place = self.callers[-1]
        if place is None:
            return None
        flag = id(CODE_FLAGS[interpreter_name(self.texts[place])])
        return self.words[place] if fed or (flag in self.flagged and self.flagged[flag] > place) else None

    def add(self, word: str, pos: int) -> None:
        self.here_string = False
        if self.redirecting:
            self.redirecting = False
            return
        place = len(self.texts)
        self.words.append((word, self.line_of(pos)))
        self.texts.append(word)
        self.callers.append(caller_at(self.texts, self.callers, place))
        if is_option(word):
            self.flagged.update((id(flag), place) for flag in FLAGS if flag.fullmatch(word))

    def newline(self, _found) -> None:
        self.clear_words()
        self.here_string = False
        if self.pending:
            self.read_heredocs()

    def escape(self, found) -> None:
        if found.group() != "\\\n":
            self.add(PLACEHOLDER, found.start())

    def herestring(self, _found) -> None:
        self.here_string = True

    def heredoc(self, _found) -> None:
        word = DELIMITER.match(self.text, self.pos)
        if word is None:
            return
        self.pos = word.end()
        delimiter = next(part for part in word.groups() if part is not None)
        self.pending.append((delimiter, self.call(True)))

    def quote(self, found) -> None:
        opener = found.group()
        end = quote_end(self.text, found.end(), opener)
        closed = end - 1 if end > found.end() and self.text[end - 1] == opener[-1] else end
        self.pos = end
        caller = self.call(self.here_string)
        if caller is not None:
            raw = self.text[found.end() : closed]
            text = DOUBLE_ESCAPE.sub(r"\1", raw) if opener == DOUBLE else raw
            self.bodies.append(Body(caller[1], caller[0], text, self.line_of(found.end())))
        self.add(PLACEHOLDER, found.start())

    def parameter(self, found) -> None:
        self.add(PLACEHOLDER, found.start())

    def subst(self, _found) -> None:
        self.clear_words()

    def redirect(self, _found) -> None:
        self.redirecting = True

    def operator(self, _found) -> None:
        self.clear_words()
        self.here_string = False

    def word(self, found) -> None:
        self.add(found.group(), found.start())

    def delimiter_line(self, delimiter: str, first: int) -> int | None:
        """
        Args:
            delimiter: A heredoc's delimiter.
            first: Index of the heredoc's first line.

        Returns:
            Index of the first line from first on that holds only the
            delimiter, or None.
        """
        if delimiter not in self.places:
            return None
        places = self.places[delimiter]
        at = bisect.bisect_left(places, first)
        return places[at] if at < len(places) else None

    def read_heredocs(self) -> None:
        first = self.line_of(self.pos)
        for delimiter, caller in self.pending:
            end = self.delimiter_line(delimiter, first)
            if end is not None:
                text = "\n".join(self.lines[first:end])
                line, name = (first - 1, None) if caller is None else (caller[1], caller[0])
                self.bodies.append(Body(line, name, text, first))
                first = end + 1
        self.pending = []
        self.pos = self.starts[first] if first < len(self.starts) else len(self.text)


def body_lines(text: str) -> int:
    return sum(1 for line in text.split("\n") if line.strip())


def runs_shell(name: str | None) -> bool:
    return name is None or interpreter_name(name) in SHELLS


def embedded_bodies(text: str, first: int, stride: int) -> list:
    """
    Args:
        text: Shell text.
        first: File line of the text's first line.
        stride: 1 where each line of the text stands on its own file line,
            0 where all of it maps to `first`, as for a quoted YAML scalar.

    Returns:
        (line, interpreter, lines) per body handed to an interpreter as
        text, nested ones included, each body of a shell or of a heredoc fed
        to no interpreter scanned once more; `lines` counts its non-blank
        lines.
    """
    found = []
    for body in Scanner(text).scan():
        if body.name is not None:
            found.append((first + body.line * stride, PurePosixPath(body.name).name, body_lines(body.text)))
        if runs_shell(body.name):
            found += embedded_bodies(body.text, first + body.start * stride, stride)
    return found


def argv_findings(argv: list, line: int) -> list:
    """
    Args:
        argv: The words of one command as a list literal holds them, None for
            an item that is no string literal.
        line: File line of the list.

    Returns:
        (line, interpreter, lines) for the first body the list hands to an
        interpreter after its code flag, and the bodies nested in a shell
        body, all on that line.
    """
    words = [PLACEHOLDER if word is None else word for word in argv]
    if not words or PurePosixPath(words[0]).name in PRINTERS:
        return []
    hit = first_code_word(argv, words)
    if hit is None:
        return []
    place, caller = hit
    body = argv[place]
    found = [(line, PurePosixPath(words[caller]).name, body_lines(body))]
    return found + (embedded_bodies(body, line, 0) if runs_shell(words[caller]) else [])


def first_code_word(argv: list, words: list) -> tuple | None:
    """
    Args:
        argv: As for argv_findings().
        words: The same with PLACEHOLDER for None, no printer first.

    Returns:
        (place, caller) of the first string item after an interpreter's code
        flag and the place of that interpreter, or None.
    """
    callers = interpreters_before(words)
    flagged = {}
    for place in range(1, len(words)):
        caller = callers[place - 1]
        if caller is None or argv[place] is None:
            continue
        flag = CODE_FLAGS[interpreter_name(words[caller])]
        if id(flag) not in flagged:
            flagged[id(flag)] = flags_after(words, flag)
        if flagged[id(flag)][caller + 1] < place:
            return place, caller
    return None
