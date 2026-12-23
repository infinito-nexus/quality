import re
from dataclasses import dataclass, field

from quality.embedded.shell import Scanner

TOP = 0
BACKTICK = "`"
PARENTHESIS = "("
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=")
KEYWORDS = frozenset({"if", "then", "else", "elif", "while", "until", "do", "time", "!"})
COMMAND = "command"
LOOKUP = re.compile(r"-p?[vV]")
WRAPPERS = frozenset({"sudo", "doas", "env", "exec", COMMAND, "nice", "nohup", "timeout", "ionice", "stdbuf", "setsid", "chronic"})
WRAPPER_ARGUMENT = re.compile(r"-.*|[0-9]+(?:\.[0-9]+)?[smhd]?")
QUOTED = re.compile(r"\"([^\"$`\\]*)\"|'([^']*)'")


@dataclass
class Word:
    """
    Args:
        text: The word as the script spells it, quotes included.
        line: Its line, counted from 1.
        end: Offset of the character after it.
    """

    text: str
    line: int
    end: int

    @property
    def value(self) -> str:
        """
        Returns:
            The word without the quotes around a literal; one that expands
            something stays as it is spelled.
        """
        return QUOTED.sub(lambda found: found[1] or found[2] or "", self.text)


@dataclass
class Command:
    """
    Args:
        scope: Number of the subshell or substitution it runs in, TOP for
            the script itself.
        words: Its words in order, redirections left out.
    """

    scope: int
    words: list = field(default_factory=list)


class Reader(Scanner):
    """
    Args:
        text: Shell text.

    Attributes:
        commands: Every simple command outside heredocs and quotes, in the
            order they end.
        parents: Per scope the scope around it.
        fed: Offset after the last piece of a redirection's word.
    """

    def __init__(self, text: str):
        super().__init__(text)
        self.fed = -1
        self.commands = []
        self.parents = {}
        self.opened = []
        self.current = Command(TOP)
        self.part(0, len(self.lines))
        self.finish(TOP)

    def finish(self, scope: int) -> None:
        if self.current.words:
            self.commands.append(self.current)
        self.current = Command(scope)

    def add(self, word: str, pos: int) -> None:
        skipped = self.redirecting or self.here_string or pos == self.fed
        super().add(word, pos)
        if skipped:
            self.fed = self.pos
        else:
            self.append(pos)

    def append(self, pos: int) -> None:
        words = self.current.words
        if words and words[-1].end == pos:
            words[-1].text += self.text[pos : self.pos]
            words[-1].end = self.pos
        else:
            words.append(Word(self.text[pos : self.pos], self.line_of(pos) + 1, self.pos))

    def newline(self, found) -> None:
        self.finish(self.current.scope)
        super().newline(found)

    def redirect(self, found) -> None:
        super().redirect(found)
        words = self.current.words
        if words and words[-1].end == found.start() and words[-1].text.isdigit():
            words.pop()

    def subst(self, found) -> None:
        super().subst(found)
        if found.group() == BACKTICK and self.opened and self.opened[-1][0] == BACKTICK:
            self.leave()
            return
        self.append(found.start())
        self.enter(found.group())

    def operator(self, found) -> None:
        super().operator(found)
        if found.group() == PARENTHESIS:
            self.enter(PARENTHESIS)
        elif found.group() == ")" and self.opened and self.opened[-1][0] != BACKTICK:
            self.leave()
        else:
            self.finish(self.current.scope)

    def enter(self, opener: str) -> None:
        scope = len(self.parents) + 1
        self.parents[scope] = self.current.scope
        self.opened.append((opener, self.current))
        self.current = Command(scope)
        self.redirecting = self.here_string = False

    def leave(self) -> None:
        opener, around = self.opened.pop()
        self.finish(around.scope)
        self.current = around
        if opener == PARENTHESIS:
            self.finish(around.scope)
        elif around.words:
            around.words[-1].text += self.text[around.words[-1].end : self.pos]
            around.words[-1].end = self.pos


def read(text: str) -> Reader | None:
    """
    Args:
        text: Shell text.

    Returns:
        Its Reader, or None where quotes and substitutions nest deeper than
        the scanner follows.
    """
    try:
        return Reader(text)
    except RecursionError:
        return None


def commands_of(text: str) -> list:
    """
    Args:
        text: Shell text.

    Returns:
        The commands of its Reader, none where read() gives up.
    """
    reader = read(text)
    return [] if reader is None else reader.commands


def called_values(words: list) -> list:
    """
    Args:
        words: The words of one command.

    Returns:
        The values of the program it runs and of what follows, see called().
    """
    return [word.value for word in words[called(words) :]]


def called(words: list) -> int:
    """
    Args:
        words: The words of one command.

    Returns:
        Place of the program it runs: the first word after keywords,
        assignments and wrappers such as `sudo -E`, the length of words
        where none follows or `command -v` only asks for programs.
    """
    wrapper = None
    for place, word in enumerate(words):
        value = word.value
        if wrapper == COMMAND and LOOKUP.fullmatch(value):
            break
        if value in KEYWORDS or ASSIGNMENT.match(value) or (wrapper is not None and WRAPPER_ARGUMENT.fullmatch(value)):
            continue
        if value not in WRAPPERS:
            return place
        wrapper = value
    return len(words)
