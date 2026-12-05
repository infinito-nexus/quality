from quality.embedded.shell import (
    DELIMITER,
    DOUBLE,
    DOUBLE_TOKENS,
    TOKENS,
    quote_end,
    substitution_close,
)

KEYWORDS = frozenset({"if", "for", "while", "until", "case", "select", "function", "[["})
NEGATION = "!"
DOUBLED = {"|": "||", "&": "&&"}
PIPE = "|"
OPENER = "("
CLOSERS = (")", "}")
ARITHMETIC_CLOSER = "))"
CONTINUED_LINE = "\\\n"
COMMAND_SUBSTITUTION = "$("
SUBSTITUTIONS = (COMMAND_SUBSTITUTION, "`")
TAB_STRIPPING = "<<-"


def arithmetic(script: str, pos: int, opener: str) -> bool:
    return opener == COMMAND_SUBSTITUTION and script.startswith(OPENER, pos)


def arithmetic_end(script: str, pos: int) -> int | None:
    """
    Args:
        script: Shell text.
        pos: Position right after a `(` that starts a command.

    Returns:
        The position after the `))` that closes an arithmetic command
        `(( ))` opened at pos - 1, None when no such command opens there.
    """
    if not script.startswith(OPENER, pos):
        return None
    close = substitution_close(script, pos, COMMAND_SUBSTITUTION)
    return close + 1 if close is not None and script.startswith(ARITHMETIC_CLOSER, close - 1) else None


def substitution_logic(script: str, pos: int, opener: str) -> tuple:
    """
    Args:
        script: Shell text.
        pos: Position right after `$(` or a backtick.
        opener: That opener.

    Returns:
        (end, logic): the position after what closes the substitution, or
        the end of the script when nothing does, and shell_logic() of the
        text it holds, None for an arithmetic expansion.
    """
    close = substitution_close(script, pos, opener)
    end = len(script) if close is None else close + 1
    if arithmetic(script, pos, opener):
        return end, None
    return end, shell_logic(script[pos : len(script) if close is None else close])


class Logic:
    def __init__(self, script: str):
        self.script = script
        self.pos = 0
        self.line = 0
        self.start = True
        self.pending = []

    def first(self) -> tuple | None:
        while self.pos < len(self.script):
            token = TOKENS.match(self.script, self.pos)
            self.pos = token.end()
            handler = getattr(self, token.lastgroup, None)
            found = None if handler is None else handler(token.group())
            if found is not None:
                return found
        return None

    def newline(self, _text: str) -> None:
        self.line, self.start = self.line + 1, True
        for delimiter, tabbed in self.pending:
            self.skip_body(delimiter, tabbed)
        self.pending = []

    def skip_body(self, delimiter: str, tabbed: bool) -> None:
        """
        Args:
            delimiter: Word that closes the heredoc.
            tabbed: Whether the heredoc opened with <<-, whose closing line
                may start with tabs.
        """
        while self.pos < len(self.script):
            end = self.script.find("\n", self.pos)
            end = len(self.script) if end < 0 else end + 1
            body = self.script[self.pos : end]
            self.pos, self.line = end, self.line + body.endswith("\n")
            closer = body.removesuffix("\n")
            if (closer.lstrip("\t") if tabbed else closer) == delimiter:
                return

    def heredoc(self, text: str) -> None:
        word = DELIMITER.match(self.script, self.pos)
        if word is not None:
            self.pos = word.end()
            self.pending.append((next(part for part in word.groups() if part is not None), text == TAB_STRIPPING))

    def redirect(self, _text: str) -> None:
        if self.script.startswith(PIPE, self.pos):
            self.pos += 1

    def quote(self, text: str) -> tuple | None:
        end = quote_end(self.script, self.pos, text)
        return self.past(end, substitutions_logic(self.script, self.pos, end) if text == DOUBLE else None)

    def past(self, end: int, inner: tuple | None) -> tuple | None:
        if inner is not None:
            return self.line + inner[0], inner[1]
        self.line += self.script.count("\n", self.pos, end)
        self.pos, self.start = end, False
        return None

    def operator(self, text: str) -> tuple | None:
        doubled = self.script.startswith(text, self.pos) and text in DOUBLED
        if doubled or text == PIPE:
            return self.line, DOUBLED[text] if doubled else text
        if text == OPENER and self.start:
            self.arithmetic_command()
            return None
        self.start = text not in CLOSERS
        return None

    def arithmetic_command(self) -> None:
        end = arithmetic_end(self.script, self.pos)
        if end is not None:
            self.past(end, None)

    def word(self, text: str) -> tuple | None:
        if self.start and text in KEYWORDS:
            return self.line, text
        self.start = self.start and text == NEGATION
        return None

    def subst(self, text: str) -> tuple | None:
        return self.past(*substitution_logic(self.script, self.pos, text))

    def escape(self, text: str) -> None:
        continued = text == CONTINUED_LINE
        self.line += continued
        self.start = self.start and continued

    def parameter(self, text: str) -> tuple | None:
        return self.past(self.pos, substitutions_logic(self.script, self.pos - len(text), self.pos))


def shell_logic(script: str) -> tuple | None:
    """
    Args:
        script: Shell text of one block.

    Returns:
        (line, token) of the first piece of shell logic outside quotes and
        comments, line counted from 0 in the script: a keyword such as `if`,
        `for`, `case` or `[[` where a command starts, also after `!`, a pipe,
        `&&` or `||`, also inside a `$( )` or backtick substitution within
        double quotes or a `${ }` parameter; an arithmetic command `(( ))`
        holds none. None for a plain sequence of commands.
    """
    return Logic(script).first()


def substitutions_logic(script: str, pos: int, end: int) -> tuple | None:
    """
    Args:
        script: Shell text.
        pos: Position right after an opening double quote, or of a `${`.
        end: Position after the closing quote or `}`.

    Returns:
        (line, token) of the first shell logic inside a substitution of the
        text, line counted from the line of pos; None when there is none.
    """
    found = DOUBLE_TOKENS.search(script, pos, end)
    while found is not None:
        if found.group() in SUBSTITUTIONS:
            close, inner = substitution_logic(script, found.end(), found.group())
            if inner is not None:
                return script.count("\n", pos, found.end()) + inner[0], inner[1]
            found = DOUBLE_TOKENS.search(script, close, end)
        else:
            found = DOUBLE_TOKENS.search(script, found.end(), end)
    return None


def logic_lines(scripts: list) -> list:
    """
    Args:
        scripts: (line, script, literal) per `run:` block of a workflow, the
            line that of its `run:` key, literal true for a literal block.

    Returns:
        (line, token) per block holding shell logic, see shell_logic(), the
        line counted from 1 in the file: the logic's own line in a literal
        block, the block's first line otherwise, since folding joins lines.
    """
    found = []
    for row, script, literal in scripts:
        logic = shell_logic(script)
        if logic is not None:
            found.append((row + 1 + logic[0] if literal else row, logic[1]))
    return found
