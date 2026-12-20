import re

from quality.embedded.logic import KEYWORDS, NEGATION

WORD = re.compile(r"""(?:[^\s;&|<>()'"`\\$]|\$(?![{('"]))+""")
HEREDOC = re.compile(r"""<<(-?)[ \t]*((?:'[^'\n]*'|"[^"\n]*"|\\.|[^\s;&|<>()'"\\])+)""")
UNQUOTE = re.compile(r"""'([^']*)'|"([^"]*)"|\\(.)""")
OPEN = {"$'": "$'", '$"': '"', "$(": "(", "${": "{", "'": "'", '"': '"', "`": "`", "(": "("}
CLOSE = {"'": "'", "$'": "'", '"': '"', "`": "`", "(": ")", "{": "}"}
LITERAL = frozenset({"'", "$'", "`"})
COMMENT_AFTER = frozenset(" \t\n;&|(")
BRACES = frozenset("{}")


def closing(text: str, pos: int, opener: str) -> int:
    """
    Args:
        text: Shell text.
        pos: Position right after the opener.
        opener: A key of CLOSE: a quote, `$'`, `(` or `{`.

    Returns:
        The position after the character that closes it, the end of the
        text when none does. Quotes, `$( )`, `${ }` and backticks nested in
        it open contexts of their own; a backslash escapes everywhere but
        inside single quotes, and a `#` that starts a word inside `( )`
        comments out the rest of its line. One pass, no recursion.
    """
    stack = [opener]
    while pos < len(text):
        top, char = stack[-1], text[pos]
        if char == "\\" and top != "'":
            pos += 2
        elif char == CLOSE[top]:
            pos += 1
            stack.pop()
        elif commented(text, pos, top):
            pos = line_end(text, pos)
        else:
            pos, inner = opened(text, pos, top)
            if inner is not None:
                stack.append(inner)
        if not stack:
            return pos
    return len(text)


def commented(text: str, pos: int, top: str) -> bool:
    return top == "(" and text[pos] == "#" and text[pos - 1] in COMMENT_AFTER


def line_end(text: str, pos: int) -> int:
    end = text.find("\n", pos)
    return len(text) if end < 0 else end


def opened(text: str, pos: int, top: str) -> tuple:
    """
    Args:
        text: Shell text.
        pos: Position of a character that does not close top.
        top: The innermost open context.

    Returns:
        (position after the character or the opener there, the context it
        opens or None).
    """
    if top in LITERAL:
        return pos + 1, None
    pair = text[pos : pos + 2]
    if pair in ("$(", "${") or (pair == "$'" and top != '"'):
        return pos + 2, OPEN[pair]
    char = text[pos]
    if char == "`" or (top != '"' and char in "'\"") or (top == "(" and char == "("):
        return pos + 1, char
    return pos + 1, None


def unquoted(word: str) -> str:
    return UNQUOTE.sub(lambda hit: next(group for group in hit.groups() if group is not None), word)


class Shape:
    def __init__(self, script: str):
        """
        Args:
            script: Shell text.
        """
        self.text = script
        self.pos = 0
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

    def filled(self) -> None:
        self.pending, self.joined, self.command = True, False, False

    def past_heredocs(self) -> None:
        pos = self.pos
        for word, strip in self.heredocs:
            while pos < len(self.text):
                end = self.text.find("\n", pos)
                end = len(self.text) if end < 0 else end
                line = self.text[pos:end]
                pos = end + 1
                if (line.lstrip("\t") if strip else line) == word:
                    break
        self.heredocs = []
        self.pos = pos

    def redirect(self) -> bool:
        text, pos = self.text, self.pos
        return text.startswith(">", pos + 1) or text[pos - 1 : pos] in ("<", ">")

    def pipe(self) -> None:
        self.joined, self.command = True, True
        self.pos += 2 if self.text.startswith("|&", self.pos) else 1

    def operator(self, char: str) -> None:
        pos = self.pos
        doubled = self.text.startswith(char * 2, pos)
        if char == "|" and not doubled:
            self.pipe()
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
        word = found.group()
        self.pos = found.end()
        if self.command and word in BRACES:
            return
        if self.command and self.keyword is None and word in KEYWORDS:
            self.keyword = word
        command = word == NEGATION and self.command
        self.filled()
        self.command = command

    def escape(self) -> None:
        if self.text[self.pos + 1 : self.pos + 2] not in ("\n", ""):
            self.filled()
        self.pos += 2

    def comment(self) -> None:
        self.pos = line_end(self.text, self.pos)

    def enclosed(self, token: str) -> None:
        self.pos = closing(self.text, self.pos + len(token), OPEN[token])
        self.filled()

    def step(self) -> None:
        char = self.text[self.pos]
        pair = self.text[self.pos : self.pos + 2]
        if char == "\\":
            self.escape()
        elif pair in OPEN or char in OPEN:
            self.enclosed(pair if pair in OPEN else char)
        elif char == "#" and (self.pos == 0 or self.text[self.pos - 1] in COMMENT_AFTER):
            self.comment()
        else:
            self.top(char)

    def top(self, char: str) -> None:
        if self.text.startswith("<<<", self.pos):
            self.pending, self.pos = True, self.pos + 3
            return
        heredoc = HEREDOC.match(self.text, self.pos)
        if heredoc is not None:
            self.heredocs.append((unquoted(heredoc.group(2)), heredoc.group(1) == "-"))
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
        `||` but its first, outside quotes, comments, escapes, substitutions,
        parameter expansions and parentheses; a pipeline counts once, the
        first `&&` or `||` joins its fallback to it, a heredoc's lines are
        its command's input, a group's `{` or `}` is no command; and the first
        control keyword such as `if`, `case` or `for` where a command
        starts, or None. One pass over the text.
    """
    return Shape(script).measure()
