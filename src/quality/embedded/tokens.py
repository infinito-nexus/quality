import re

SINGLE = "'"
DOUBLE = '"'
ANSI = "$'"
BACKTICK = "`"
COMMAND_SUBSTITUTION = "$("
OPENER = "("
CLOSER = ")"
SUBSTITUTIONS = (COMMAND_SUBSTITUTION, BACKTICK)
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
LEADING_COMMENT = re.compile(r"(?P<comment>\#[^\n]*)")
CLOSERS = {
    SINGLE: re.compile(r"[^']*'"),
    ANSI: re.compile(r"(?:[^'\\]|\\.)*'", re.S),
    BACKTICK: re.compile(r"(?:[^`\\]|\\.)*`", re.S),
}
DOUBLE_TOKENS = re.compile(r'\\.|\$\(|`|"', re.S)
SUBST_TOKENS = re.compile(r"""\\.|'|"|\$\(|\(|\)""", re.S)


class Tokens:
    def __init__(self, text: str, start: int, end: int):
        """
        Args:
            text: Shell text.
            start: Where the part to read starts.
            end: Where it ends; the part reads as if nothing stood around it.
        """
        self.text = text
        self.start = start
        self.end = end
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
            every `$`; a `#` at the start of the part opens a comment.
        """
        if pos == self.start and self.text.startswith("#", pos, self.end):
            return LEADING_COMMENT.match(self.text, pos, self.end)
        if self.text.startswith("${", pos, self.end) and not self.closes(pos + 2):
            return UNBRACED_TOKENS.match(self.text, pos, self.end)
        return TOKENS.match(self.text, pos, self.end)

    def closes(self, pos: int) -> bool:
        if self.brace < pos:
            self.brace = self.find("}", pos)
        if self.newline < pos:
            self.newline = self.find("\n", pos)
        return self.brace < self.newline

    def find(self, mark: str, pos: int) -> int:
        found = self.text.find(mark, pos, self.end)
        return self.end + 1 if found < 0 else found


class Closes:
    def __init__(self, text: str):
        """
        Args:
            text: Shell text. What closes a quote or substitution in it is
                scanned once: a scan also notes the close of every `(` and
                `$(` it passes, and a close found serves every later reading
                whose end lies behind it.
        """
        self.text = text
        self.known = {}

    def quote_end(self, start: int, quote: str, end: int) -> int:
        """
        Args:
            start: Position right after an opening quote.
            quote: That quote: `'`, `"` or `$'`.
            end: Where the text ends for this reading.

        Returns:
            The position after its closing quote, or end.
        """
        found = self.after(start, quote, end)
        return end if found is None else found

    def substitution_close(self, pos: int, opener: str, end: int) -> int | None:
        """
        Args:
            pos: Position right after `$(`, `(` or a backtick.
            opener: That opener.
            end: Where the text ends for this reading.

        Returns:
            The position of what closes it, quotes and nested parentheses
            skipped, or None when end comes first.
        """
        found = self.after(pos, opener, end)
        return None if found is None else found - 1

    def after(self, pos: int, mark: str, end: int) -> int | None:
        key = (pos, OPENER if mark == COMMAND_SUBSTITUTION else mark)
        if key in self.known:
            found, bound = self.known[key]
            if bound == end or (found is not None and found <= end):
                return found
        if mark == DOUBLE:
            found = self.double_scan(pos, end)
        elif mark in CLOSERS:
            closed = CLOSERS[mark].match(self.text, pos, end)
            found = None if closed is None else closed.end()
        else:
            found = self.paren_scan(pos, end)
        self.known[key] = (found, end)
        return found

    def double_scan(self, pos: int, end: int) -> int | None:
        found = DOUBLE_TOKENS.search(self.text, pos, end)
        while found is not None and found.group() != DOUBLE:
            mark = found.group()
            pos = self.after(found.end(), mark, end) if mark in SUBSTITUTIONS else found.end()
            if pos is None:
                return None
            found = DOUBLE_TOKENS.search(self.text, pos, end)
        return None if found is None else found.end()

    def paren_scan(self, pos: int, end: int) -> int | None:
        opened = []
        while pos is not None:
            found = SUBST_TOKENS.search(self.text, pos, end)
            if found is None:
                break
            mark, pos = found.group(), found.end()
            if mark == CLOSER and not opened:
                return pos
            pos = self.paren_step(mark, pos, end, opened)
        self.known.update(((inner, OPENER), (None, end)) for inner in opened)
        return None

    def paren_step(self, mark: str, pos: int, end: int, opened: list) -> int | None:
        """
        Args:
            mark: A SUBST_TOKENS match inside a `(` or `$(`.
            pos: Position after it.
            end: Where the text ends for this reading.
            opened: Positions after the `(` and `$(` still open inside;
                updated in place.

        Returns:
            Where the scan goes on, None when a quote does not close.
        """
        if mark in (SINGLE, DOUBLE):
            return self.after(pos, mark, end)
        if mark in (COMMAND_SUBSTITUTION, OPENER):
            opened.append(pos)
        elif mark == CLOSER:
            self.known[(opened.pop(), OPENER)] = (pos, end)
        return pos
