from quality.embedded.shell import (
    DELIMITER,
    DOUBLE,
    DOUBLE_TOKENS,
    TOKENS,
    quote_end,
    substitution_end,
)

KEYWORDS = frozenset({"if", "for", "while", "until", "case", "select", "function", "[["})
DOUBLED = {"|": "||", "&": "&&"}
PIPE = "|"
CLOSERS = (")", "}")
CONTINUED_LINE = "\\\n"
COMMAND_SUBSTITUTION = "$("
SUBSTITUTIONS = (COMMAND_SUBSTITUTION, "`")
TAB_STRIPPING = "<<-"


def arithmetic(script: str, pos: int, opener: str) -> bool:
    return opener == COMMAND_SUBSTITUTION and script.startswith("(", pos)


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
        return self.past(end, quoted_logic(self.script, self.pos, end) if text == DOUBLE else None)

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
        self.start = text not in CLOSERS
        return None

    def word(self, text: str) -> tuple | None:
        if self.start and text in KEYWORDS:
            return self.line, text
        self.start = False
        return None

    def subst(self, text: str) -> tuple | None:
        end = substitution_end(self.script, self.pos, text)
        plain = not arithmetic(self.script, self.pos, text)
        return self.past(end, shell_logic(self.script[self.pos : end - 1]) if plain else None)

    def escape(self, text: str) -> None:
        continued = text == CONTINUED_LINE
        self.line += continued
        self.start = self.start and continued

    def parameter(self, _text: str) -> None:
        self.start = False


def shell_logic(script: str) -> tuple | None:
    """
    Args:
        script: Shell text of one block.

    Returns:
        (line, token) of the first piece of shell logic outside quotes and
        comments, line counted from 0 in the script: a keyword such as `if`,
        `for`, `case` or `[[` where a command starts, a pipe, `&&` or `||`,
        also inside a `$( )` or backtick substitution within double quotes;
        None for a plain sequence of commands.
    """
    return Logic(script).first()


def quoted_logic(script: str, pos: int, end: int) -> tuple | None:
    """
    Args:
        script: Shell text.
        pos: Position right after an opening double quote.
        end: Position after its closing quote.

    Returns:
        (line, token) of the first shell logic inside a substitution of the
        quoted text, line counted from the quote's line; None when there is
        none.
    """
    found = DOUBLE_TOKENS.search(script, pos, end)
    while found is not None:
        if found.group() in SUBSTITUTIONS:
            close = substitution_end(script, found.end(), found.group())
            plain = not arithmetic(script, found.end(), found.group())
            inner = shell_logic(script[found.end() : close - 1]) if plain else None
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
