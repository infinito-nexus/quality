import re

from quality.embedded.logic import KEYWORDS, NEGATION

WORD = re.compile(r"""[^\s;&|<>()'"`]+""")
HEREDOC = re.compile(r"""<<-?[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|\\?([^\s;&|<>()'"]+))""")
COMMENT_AFTER = frozenset(" \t\n;&|(")


class Shape:
    def __init__(self, script: str):
        """
        Args:
            script: Shell text.
        """
        self.text = script
        self.pos = 0
        self.depth = 0
        self.count = 0
        self.keyword = None
        self.pending = False
        self.joined = False
        self.fallback = False
        self.command = True
        self.heredocs = []

    def close(self) -> None:
        if self.pending:
            self.count += 1
        self.pending = False
        self.command = True

    def quoted(self, quote: str) -> int:
        """
        Args:
            quote: The quote that opens at pos.

        Returns:
            The position after the quote that closes it, the end of the text
            when none does; a backslash escapes inside double quotes and
            backticks only.
        """
        pos = self.pos + 1
        while pos < len(self.text):
            char = self.text[pos]
            if char == "\\" and quote != "'":
                pos += 2
                continue
            if char == quote:
                return pos + 1
            pos += 1
        return len(self.text)

    def past_heredocs(self) -> None:
        pos = self.pos
        for word in self.heredocs:
            while pos < len(self.text):
                end = self.text.find("\n", pos)
                end = len(self.text) if end < 0 else end
                line = self.text[pos:end]
                pos = end + 1
                if line.lstrip("\t") == word:
                    break
        self.heredocs = []
        self.pos = pos

    def redirect(self) -> bool:
        text, pos = self.text, self.pos
        return text.startswith(">", pos + 1) or text[pos - 1 : pos] in ("<", ">")

    def operator(self, char: str) -> None:
        pos = self.pos
        doubled = self.text.startswith(char * 2, pos)
        if char == "|" and not doubled:
            self.joined, self.command, self.pos = True, True, pos + 1
            return
        if char == "&" and not doubled and self.redirect():
            self.pending, self.pos = True, pos + 1
            return
        fallback = char in "&|" and doubled
        if fallback and not self.fallback:
            self.fallback, self.command = True, True
        else:
            self.close()
        self.joined = fallback
        self.pos = pos + (2 if doubled else 1)

    def newline(self) -> None:
        self.pos += 1
        if self.heredocs:
            self.past_heredocs()
        if not self.joined:
            self.close()

    def word(self) -> None:
        found = WORD.match(self.text, self.pos)
        if found is None:
            self.pending, self.pos = True, self.pos + 1
            return
        if self.command and self.keyword is None and found.group() in KEYWORDS:
            self.keyword = found.group()
        self.command = found.group() == NEGATION and self.command
        self.pending, self.joined, self.pos = True, False, found.end()

    def escape(self) -> None:
        self.pending = self.pending or self.text[self.pos + 1 : self.pos + 2] not in ("\n", "")
        self.pos += 2

    def comment(self) -> None:
        end = self.text.find("\n", self.pos)
        self.pos = len(self.text) if end < 0 else end

    def nest(self, char: str) -> None:
        self.depth = self.depth + 1 if char == "(" else max(0, self.depth - 1)
        self.pending = self.pending or char == "("
        self.pos += 1

    def step(self) -> None:
        char = self.text[self.pos]
        if char == "\\":
            self.escape()
        elif char in "'\"`":
            self.pos, self.pending, self.joined, self.command = self.quoted(char), True, False, False
        elif char == "#" and (self.pos == 0 or self.text[self.pos - 1] in COMMENT_AFTER):
            self.comment()
        elif char in "()":
            self.nest(char)
        elif self.depth:
            self.pos += 1
        else:
            self.top(char)

    def top(self, char: str) -> None:
        if self.text.startswith("<<<", self.pos):
            self.pending, self.pos = True, self.pos + 3
            return
        heredoc = HEREDOC.match(self.text, self.pos)
        if heredoc is not None:
            self.heredocs.append(next(group for group in heredoc.groups() if group is not None))
            self.pending, self.pos = True, heredoc.end()
        elif char in ";&|":
            self.operator(char)
        elif char == "\n":
            self.newline()
        elif char in " \t\r":
            self.pos += 1
        else:
            self.word()

    def measure(self) -> tuple:
        while self.pos < len(self.text):
            self.step()
        self.close()
        return self.count, self.keyword


def statements(script: str) -> tuple:
    """
    Args:
        script: Shell text.

    Returns:
        (count, keyword): how many commands the text runs one after another
        at its top level, split by `;`, `&`, a line break or every `&&` and
        `||` but its first, outside quotes, comments, substitutions and
        parentheses; a pipeline counts once, the first `&&` or `||` joins
        its fallback to it, a heredoc's lines are its command's input; and
        the first control keyword such as `if`, `case` or `for` where a
        command starts, or None. One pass over the text.
    """
    return Shape(script).measure()
