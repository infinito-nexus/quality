import re

BODY = r"/(?![*/])(?:[^/\\\[\n]|\\[^\n]|\[(?:[^\]\\\n]|\\[^\n])*\]?)+/?"
TOKEN = re.compile(
    r"""\\.|//[^\n]*|/\*(?:[^*]|\*(?!/))*"""
    rf"""|(?:(?<![.\w$])return\b|=>|!)\s*{BODY}"""
    r"""|(?:(?P<tick>`)|(?P<quote>["']))"""
    r"""(?P<name>(?(tick)(?:[^`\\]|\\[\s\S])*|(?:(?!(?P=quote))[^\\\n]|\\[^\n])*))"""
    r"""(?(tick)`|(?P=quote))"""
    r"""|(?P<word>[A-Za-z_$][\w$]*)"""
    rf"""|(?P<sign>[(\[{{,;+=.?:&|])(?:\s*{BODY})?|(?P<close>[)\]}}])"""
)
READS = frozenset({"readFile", "readFileSync", "readTextFile", "readTextFileSync"})
DECLARES = frozenset({"const", "let", "var"})
OPENS = frozenset("([")
CLOSES = frozenset(")]")
ENDS = CLOSES | frozenset(",;}")
GOES_ON = frozenset("([,+=.?:&|")


class Tokens:
    """
    Args:
        text: JavaScript or TypeScript.

    Attributes:
        found: A match per string, word and sign, in order. Comments and
            regex literals are left out.
    """

    def __init__(self, text: str):
        self.text = text
        self.found = [found for found in TOKEN.finditer(text) if found.lastgroup is not None]

    def __len__(self) -> int:
        return len(self.found)

    def group(self, index: int, name: str) -> str | None:
        return self.found[index][name] if 0 <= index < len(self.found) else None

    def sign(self, index: int) -> str | None:
        return self.group(index, "sign") or self.group(index, "close")

    def word(self, index: int) -> str | None:
        return self.group(index, "word")

    def name(self, index: int) -> str | None:
        """
        Returns:
            The text of the string at the index without its quotes, None
            where another token stands there.
        """
        return self.group(index, "name")

    def expression(self, start: int) -> range:
        """
        Args:
            start: Index of the first token of an expression.

        Returns:
            The indexes of its tokens, none where it holds a block, a
            declaration or a read of its own.
        """
        stop = self.ended(start)
        return range(0) if self.breaks_off(stop) else range(start, stop)

    def ended(self, start: int) -> int:
        """
        Args:
            start: Index of the first token of an expression.

        Returns:
            The index behind its last token, or that of the block, the
            declaration or the read it holds.
        """
        depth = 0
        for index in range(start, len(self)):
            sign = self.sign(index)
            if self.breaks_off(index) or (depth == 0 and (sign in ENDS or (index > start and self.starts_anew(index)))):
                return index
            depth += (sign in OPENS) - (sign in CLOSES)
        return len(self)

    def breaks_off(self, index: int) -> bool:
        return self.sign(index) == "{" or self.word(index) in READS | DECLARES

    def starts_anew(self, index: int) -> bool:
        """
        Returns:
            True where the token begins a statement on a line of its own
            that no semicolon parts from the one before.
        """
        if self.sign(index) is not None or self.sign(index - 1) in GOES_ON:
            return False
        return "\n" in self.text[self.found[index - 1].end() : self.found[index].start()]
