import bisect
import re
from dataclasses import dataclass
from functools import cached_property
from pathlib import PurePosixPath

from quality.embedded.tokens import DOUBLE, Closes, Tokens
from quality.kinds import interpreter_name

SHELLS = frozenset({"sh", "bash", "dash", "zsh"})
SHELL_FLAG = re.compile(r"-[abd-zA-Z]*c[A-Za-z]*")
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
DELIMITER = re.compile(r"""[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|\\?([^\s;&|<>()'"]+))""")
DOUBLE_ESCAPE = re.compile(r'\\([\\"$`])')


@dataclass(frozen=True)
class Body:
    """
    Args:
        line: Line of the interpreter word, counted from 0 in the scanned text.
        name: That word, or None for a heredoc fed to no interpreter.
        start: Line the body starts on, counted as `line` is.
        source: The Scanner holding the body's lines: the scanned text's own
            for a heredoc, one of the body alone for a quote, so a nested
            body is read from the lines indexed once.
        first: Index of the body's first line in source.
        last: Index of the line after its last one in source.
    """

    line: int
    name: str | None
    start: int
    source: "Scanner"
    first: int
    last: int

    @property
    def text(self) -> str:
        """
        Returns:
            The body as the interpreter reads it.
        """
        return "\n".join(self.source.lines[self.first : self.last])

    def filled(self) -> int:
        """
        Returns:
            How many of its lines are not blank, read from the counts of
            source, so no body is split again.
        """
        return self.source.filled[self.last] - self.source.filled[self.first]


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


def interpreters_before(words: list, names: list) -> list:
    """
    Args:
        words: The words of one command up to a body, PLACEHOLDER for a
            word that is no plain text, no printer first.
        names: interpreter_name() of each word.

    Returns:
        Per place the place of the interpreter the words up to and including
        it hand their options to, or None, in one pass.
    """
    found = []
    for place in range(len(words)):
        found.append(caller_at(words, names, found, place))
    return found


def caller_at(words: list, names: list, found: list, place: int) -> int | None:
    """
    Args:
        words: As for interpreters_before().
        names: As for interpreters_before().
        found: The interpreters_before() result of the words before place.
        place: Place of the word to judge.

    Returns:
        The interpreters_before() result at place, read from the word, the
        one before it and found alone.
    """
    if names[place] in CODE_FLAGS:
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
        self.closes = Closes(text)

    @cached_property
    def filled(self) -> list:
        found = [0]
        for line in self.lines:
            found.append(found[-1] + bool(line.strip()))
        return found

    def scan(self) -> list:
        """
        Returns:
            Every Body of the text in order of the scan, nested ones not.
        """
        return self.part(0, len(self.lines))

    def part(self, first: int, last: int) -> list:
        """
        Args:
            first: Index of the first line to scan.
            last: Index of the line after the last one.

        Returns:
            Every Body of those lines in order of the scan, nested ones not,
            as a scan of their text alone finds them, lines counted in the
            whole text.
        """
        self.clear_words()
        self.pending, self.bodies = [], []
        self.here_string = self.redirecting = False
        self.last = last
        self.pos = self.starts[first]
        self.stop = self.starts[last] - 1 if last < len(self.lines) else len(self.text)
        self.tokens = Tokens(self.text, self.pos, self.stop)
        while self.pos < self.stop:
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
        self.names = []
        self.callers = []
        self.flagged = {}
        self.printed = False

    def call(self, fed: bool) -> tuple | None:
        """
        Args:
            fed: Whether the body reaches the interpreter on stdin, as a
                heredoc or here-string, so no code flag is needed.

        Returns:
            The (word, line) of the interpreter that runs the next word or
            stdin as code, or None, also when a printer such as `echo`
            starts the command; read from the state add() carries, so a
            line of many words, or of long ones, costs no rescan per body.
        """
        if not self.texts or self.printed:
            return None
        place = self.callers[-1]
        if place is None:
            return None
        flag = id(CODE_FLAGS[self.names[place]])
        return self.words[place] if fed or (flag in self.flagged and self.flagged[flag] > place) else None

    def add(self, word: str, pos: int) -> None:
        self.here_string = False
        if self.redirecting:
            self.redirecting = False
            return
        place = len(self.texts)
        if not place:
            self.printed = PurePosixPath(word).name in PRINTERS
        self.words.append((word, self.line_of(pos)))
        self.texts.append(word)
        self.names.append(interpreter_name(word))
        self.callers.append(caller_at(self.texts, self.names, self.callers, place))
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
        word = DELIMITER.match(self.text, self.pos, self.stop)
        if word is None:
            return
        self.pos = word.end()
        delimiter = next(part for part in word.groups() if part is not None)
        self.pending.append((delimiter, self.call(True)))

    def quote(self, found) -> None:
        opener = found.group()
        end = self.closes.quote_end(found.end(), opener, self.stop)
        closed = end - 1 if end > found.end() and self.text[end - 1] == opener[-1] else end
        self.pos = end
        caller = self.call(self.here_string)
        if caller is not None:
            raw = self.text[found.end() : closed]
            source = Scanner(DOUBLE_ESCAPE.sub(r"\1", raw) if opener == DOUBLE else raw)
            self.bodies.append(Body(caller[1], caller[0], self.line_of(found.end()), source, 0, len(source.lines)))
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
            Index of the first line from first on, before the end of the
            part scanned, that holds only the delimiter, or None.
        """
        if delimiter not in self.places:
            return None
        places = self.places[delimiter]
        at = bisect.bisect_left(places, first)
        return places[at] if at < len(places) and places[at] < self.last else None

    def read_heredocs(self) -> None:
        first = self.line_of(self.pos)
        for delimiter, caller in self.pending:
            end = self.delimiter_line(delimiter, first)
            if end is not None:
                line, name = (first - 1, None) if caller is None else (caller[1], caller[0])
                self.bodies.append(Body(line, name, first, self, first, end))
                first = end + 1
        self.pending = []
        self.pos = self.starts[first] if first < self.last else self.stop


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
        lines. A nested heredoc is read from the lines of the text around
        it, split and indexed once.
    """
    source = Scanner(text)
    return nested_bodies(source, 0, len(source.lines), first, stride)


def nested_bodies(source: Scanner, first: int, last: int, line: int, stride: int) -> list:
    """
    Args:
        source: Scanner of the text.
        first: Index of the first line of source to read.
        last: Index of the line after the last one.
        line: File line of the first line of source.
        stride: As for embedded_bodies().

    Returns:
        embedded_bodies() of those lines.
    """
    found = []
    for body in source.part(first, last):
        if body.name is not None:
            found.append((line + body.line * stride, PurePosixPath(body.name).name, body.filled()))
        if runs_shell(body.name):
            shift = 0 if body.source is source else body.start * stride
            found += nested_bodies(body.source, body.first, body.last, line + shift, stride)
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
        flag and the place of that interpreter, or None; each word's
        interpreter name is read once.
    """
    names = [interpreter_name(word) for word in words]
    callers = interpreters_before(words, names)
    flagged = {}
    for place in range(1, len(words)):
        caller = callers[place - 1]
        if caller is None or argv[place] is None:
            continue
        flag = CODE_FLAGS[names[caller]]
        if id(flag) not in flagged:
            flagged[id(flag)] = flags_after(words, flag)
        if flagged[id(flag)][caller + 1] < place:
            return place, caller
    return None
