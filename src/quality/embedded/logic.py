import re

from quality.embedded.shell import (
    ANSI,
    DELIMITER,
    DOUBLE,
    DOUBLE_TOKENS,
    SINGLE,
    Tokens,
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
PARAMETER_OPENER = "${"
PARAMETER_CLOSER = "}"
QUOTED_PARAMETER = DOUBLE + PARAMETER_OPENER
PARAMETER_TOKENS = re.compile(r"""\\.|\$\(|`|\$\{|\$'|'|"|\}""", re.S)


def arithmetic(script: str, pos: int, opener: str) -> bool:
    return opener == COMMAND_SUBSTITUTION and script.startswith(OPENER, pos)


def arithmetic_end(script: str, pos: int) -> int | None:
    """
    Args:
        script: Shell text.
        pos: Position right after a `(` that starts a command.

    Returns:
        The position after the `))` that closes an arithmetic command
        `(( ))` opened at pos - 1, None when no such command opens there,
        as for `((a) && (b))`, whose first group closes before a `)`.
    """
    if not script.startswith(OPENER, pos):
        return None
    close = substitution_close(script, pos + 1, COMMAND_SUBSTITUTION)
    return close + 2 if close is not None and script.startswith(ARITHMETIC_CLOSER, close) else None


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
        self.tokens = Tokens(script)
        self.pos = 0
        self.line = 0
        self.start = True
        self.pending = []

    def first(self) -> tuple | None:
        while self.pos < len(self.script):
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
            return self.arithmetic_command()
        self.start = text not in CLOSERS
        return None

    def arithmetic_command(self) -> tuple | None:
        end = arithmetic_end(self.script, self.pos)
        return None if end is None else self.past(end, substitutions_logic(self.script, self.pos, end))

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
        if not text.startswith(PARAMETER_OPENER):
            return None
        return self.past(*parameter_logic(self.script, self.pos - len(text)))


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
    """
    return Logic(script).first()


def parameter_logic(script: str, pos: int) -> tuple:
    """
    Args:
        script: Shell text.
        pos: Position of a `${`.

    Returns:
        (end, logic): the position after the `}` that closes the parameter,
        nested `${ }` and quoted text in its word included, or the end of the
        script when nothing does; and (line, token) of the first shell logic
        inside a substitution of the parameter, None when there is none. In a
        parameter word, `'...'` and `$'...'` are skipped and `"` opens
        double-quoted text, in which quotes and `}` are plain characters.
    """
    contexts = [PARAMETER_OPENER]
    after = pos + len(PARAMETER_OPENER)
    found = PARAMETER_TOKENS.search(script, after)
    while found is not None and contexts:
        mark, after = found.group(), found.end()
        if mark not in SUBSTITUTIONS:
            after = parameter_context(script, after, mark, contexts)
        else:
            after, inner = substitution_logic(script, after, mark)
            if inner is not None:
                return after, (script.count("\n", pos, found.end()) + inner[0], inner[1])
        found = PARAMETER_TOKENS.search(script, after)
    return (len(script) if contexts else after), None


def parameter_context(script: str, after: int, mark: str, contexts: list[str]) -> int:
    """
    Args:
        script: Shell text.
        after: Position right after mark.
        mark: A PARAMETER_TOKENS match other than a substitution opener.
        contexts: Open `${`, QUOTED_PARAMETER and `"` contexts, innermost
            last; updated in place. A `${` opened inside double-quoted text
            is a QUOTED_PARAMETER, whose word keeps that quoting, so `'` and
            `$'` are plain characters there.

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
        return quote_end(script, after, mark) if top == PARAMETER_OPENER else after
    elif mark == DOUBLE:
        contexts.append(mark)
    elif mark == PARAMETER_CLOSER:
        contexts.pop()
    return after


def substitutions_logic(script: str, pos: int, end: int) -> tuple | None:
    """
    Args:
        script: Shell text.
        pos: Position right after an opening double quote, or inside an
            arithmetic command `(( ))`.
        end: Position after the closing quote or `))`.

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
