import re

from quality.embedded.shell import DELIMITER
from quality.embedded.tokens import (
    ANSI,
    COMMAND_SUBSTITUTION,
    DOUBLE,
    DOUBLE_TOKENS,
    OPENER,
    SINGLE,
    SUBSTITUTIONS,
    Closes,
    Tokens,
)

KEYWORDS = frozenset({"if", "for", "while", "until", "case", "select", "function", "[["})
NEGATION = "!"
DOUBLED = {"|": "||", "&": "&&"}
PIPE = "|"
CLOSERS = (")", "}")
ARITHMETIC_CLOSER = "))"
CONTINUED_LINE = "\\\n"
TAB_STRIPPING = "<<-"
PARAMETER_OPENER = "${"
PARAMETER_CLOSER = "}"
QUOTED_PARAMETER = DOUBLE + PARAMETER_OPENER
PARAMETER_TOKENS = re.compile(r"""\\.|\$\(|`|\$\{|\$'|'|"|\}""", re.S)


def arithmetic(script: str, pos: int, opener: str, end: int) -> bool:
    return opener == COMMAND_SUBSTITUTION and script.startswith(OPENER, pos, end)


def arithmetic_end(closes: Closes, pos: int, end: int) -> int | None:
    """
    Args:
        closes: Closes of the shell text.
        pos: Position right after a `(` that starts a command.
        end: Where the text read ends.

    Returns:
        The position after the `))` that closes an arithmetic command
        `(( ))` opened at pos - 1, None when no such command opens there,
        as for `((a) && (b))`, whose first group closes before a `)`. The
        close is looked up in closes, so a run of `(` is scanned once.
    """
    if not closes.text.startswith(OPENER, pos, end):
        return None
    close = closes.substitution_close(pos + 1, COMMAND_SUBSTITUTION, end)
    return close + 2 if close is not None and closes.text.startswith(ARITHMETIC_CLOSER, close, end) else None


def substitution_logic(closes: Closes, pos: int, opener: str, end: int) -> tuple:
    """
    Args:
        closes: Closes of the shell text.
        pos: Position right after `$(` or a backtick.
        opener: That opener.
        end: Where the text read ends.

    Returns:
        (end, logic): the position after what closes the substitution, or
        end when nothing does, and shell_logic() of the text it holds, read
        in place, None for an arithmetic expansion.
    """
    close = closes.substitution_close(pos, opener, end)
    after = end if close is None else close + 1
    if arithmetic(closes.text, pos, opener, end):
        return after, None
    return after, Logic(closes, pos, end if close is None else close).first()


class Logic:
    def __init__(self, closes: Closes, start: int, end: int):
        """
        Args:
            closes: Closes of the shell text.
            start: Where the script to read starts in it.
            end: Where it ends; the script reads as if nothing stood around
                it, lines counted from its start.
        """
        self.closes = closes
        self.script = closes.text
        self.end = end
        self.tokens = Tokens(closes.text, start, end)
        self.pos = start
        self.line = 0
        self.start = True
        self.pending = []

    def first(self) -> tuple | None:
        while self.pos < self.end:
            token = self.tokens.match(self.pos)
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
        while self.pos < self.end:
            end = self.script.find("\n", self.pos, self.end)
            end = self.end if end < 0 else end + 1
            body = self.script[self.pos : end]
            self.pos, self.line = end, self.line + body.endswith("\n")
            closer = body.removesuffix("\n")
            if (closer.lstrip("\t") if tabbed else closer) == delimiter:
                return

    def heredoc(self, text: str) -> None:
        word = DELIMITER.match(self.script, self.pos, self.end)
        if word is not None:
            self.pos = word.end()
            self.pending.append((next(part for part in word.groups() if part is not None), text == TAB_STRIPPING))

    def redirect(self, _text: str) -> None:
        if self.script.startswith(PIPE, self.pos, self.end):
            self.pos += 1

    def quote(self, text: str) -> tuple | None:
        end = self.closes.quote_end(self.pos, text, self.end)
        return self.past(end, substitutions_logic(self.closes, self.pos, end, self.end) if text == DOUBLE else None)

    def past(self, end: int, inner: tuple | None) -> tuple | None:
        if inner is not None:
            return self.line + inner[0], inner[1]
        self.line += self.script.count("\n", self.pos, end)
        self.pos, self.start = end, False
        return None

    def operator(self, text: str) -> tuple | None:
        doubled = self.script.startswith(text, self.pos, self.end) and text in DOUBLED
        if doubled or text == PIPE:
            return self.line, DOUBLED[text] if doubled else text
        if text == OPENER and self.start:
            return self.arithmetic_command()
        self.start = text not in CLOSERS
        return None

    def arithmetic_command(self) -> tuple | None:
        end = arithmetic_end(self.closes, self.pos, self.end)
        return None if end is None else self.past(end, substitutions_logic(self.closes, self.pos, end, self.end))

    def word(self, text: str) -> tuple | None:
        if self.start and text in KEYWORDS:
            return self.line, text
        self.start = self.start and text == NEGATION
        return None

    def subst(self, text: str) -> tuple | None:
        return self.past(*substitution_logic(self.closes, self.pos, text, self.end))

    def escape(self, text: str) -> None:
        continued = text == CONTINUED_LINE
        self.line += continued
        self.start = self.start and continued

    def parameter(self, text: str) -> tuple | None:
        if not text.startswith(PARAMETER_OPENER):
            return None
        return self.past(*parameter_logic(self.closes, self.pos - len(text), self.end))


def shell_logic(script: str) -> tuple | None:
    """
    Args:
        script: Shell text of one block.

    Returns:
        (line, token) of the first piece of shell logic outside quotes and
        comments, line counted from 0 in the script: a keyword such as `if`,
        `for`, `case` or `[[` where a command starts, also after `!`, a pipe,
        `&&` or `||`, also inside a `$( )` or backtick substitution within
        double quotes, a `${ }` parameter outside its single quotes or an
        arithmetic command `(( ))`. None for a plain sequence of commands.
        Nested substitutions are read in place and the close of each quote
        and parenthesis is scanned once, so the time stays linear in the
        script.
    """
    return Logic(Closes(script), 0, len(script)).first()


def parameter_logic(closes: Closes, pos: int, end: int) -> tuple:
    """
    Args:
        closes: Closes of the shell text.
        pos: Position of a `${`.
        end: Where the text read ends.

    Returns:
        (end, logic): the position after the `}` that closes the parameter,
        nested `${ }` and quoted text in its word included, or end when
        nothing does; and (line, token) of the first shell logic inside a
        substitution of the parameter, None when there is none. In a
        parameter word, `'...'` and `$'...'` are skipped and `"` opens
        double-quoted text, in which quotes and `}` are plain characters.
    """
    script = closes.text
    contexts = [PARAMETER_OPENER]
    after = pos + len(PARAMETER_OPENER)
    found = PARAMETER_TOKENS.search(script, after, end)
    while found is not None and contexts:
        mark, after = found.group(), found.end()
        if mark not in SUBSTITUTIONS:
            after = parameter_context(closes, after, mark, contexts, end)
        else:
            after, inner = substitution_logic(closes, after, mark, end)
            if inner is not None:
                return after, (script.count("\n", pos, found.end()) + inner[0], inner[1])
        found = PARAMETER_TOKENS.search(script, after, end)
    return (end if contexts else after), None


def parameter_context(closes: Closes, after: int, mark: str, contexts: list[str], end: int) -> int:
    """
    Args:
        closes: Closes of the shell text.
        after: Position right after mark.
        mark: A PARAMETER_TOKENS match other than a substitution opener.
        contexts: Open `${`, QUOTED_PARAMETER and `"` contexts, innermost
            last; updated in place. A `${` opened inside double-quoted text
            is a QUOTED_PARAMETER, whose word keeps that quoting, so `'` and
            `$'` are plain characters there.
        end: Where the text read ends.

    Returns:
        The position to scan on from: after a skipped `'...'` or `$'...'`,
        else after.
    """
    top = contexts[-1]
    if mark == PARAMETER_OPENER:
        contexts.append(mark if top == PARAMETER_OPENER else QUOTED_PARAMETER)
    elif top == DOUBLE:
        if mark == DOUBLE:
            contexts.pop()
    elif mark in (ANSI, SINGLE):
        return closes.quote_end(after, mark, end) if top == PARAMETER_OPENER else after
    elif mark == DOUBLE:
        contexts.append(mark)
    elif mark == PARAMETER_CLOSER:
        contexts.pop()
    return after


def substitutions_logic(closes: Closes, pos: int, stop: int, end: int) -> tuple | None:
    """
    Args:
        closes: Closes of the shell text.
        pos: Position right after an opening double quote, or inside an
            arithmetic command `(( ))`.
        stop: Position after the closing quote or `))`.
        end: Where the text read ends.

    Returns:
        (line, token) of the first shell logic inside a substitution of the
        text, line counted from the line of pos; None when there is none.
    """
    script = closes.text
    found = DOUBLE_TOKENS.search(script, pos, stop)
    while found is not None:
        if found.group() in SUBSTITUTIONS:
            close, inner = substitution_logic(closes, found.end(), found.group(), end)
            if inner is not None:
                return script.count("\n", pos, found.end()) + inner[0], inner[1]
            found = DOUBLE_TOKENS.search(script, close, stop)
        else:
            found = DOUBLE_TOKENS.search(script, found.end(), stop)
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
