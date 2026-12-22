from quality.generic.source.jinja.lexer import (
    BLOCK_END,
    END,
    FLOAT,
    INTEGER,
    NAME,
    TEXT,
    VARIABLE_END,
    JinjaError,
    Token,
)

CONSTANTS = frozenset({"true", "false", "none", "True", "False", "None"})
COMPARISONS = frozenset({"==", "!=", "<", "<=", ">", ">="})
SUMS, PRODUCTS = frozenset({"+", "-"}), frozenset({"*", "/", "//", "%"})
LEVELS = (SUMS, frozenset({"~"}), PRODUCTS, frozenset({"**"}))
STARTS = frozenset({NAME, TEXT, INTEGER, FLOAT, "(", "[", "{"})
AFTER_TEST = frozenset({"else", "or", "and"})
TUPLE_END = frozenset({VARIABLE_END, BLOCK_END, ")"})
CALL, TARGET, OTHER = "call", "target", "other"
PLAIN, NAMED, STARS = "plain", "=", ("*", "**")
BARRED = {PLAIN: {NAMED, *STARS}, NAMED: {"**"}, "*": set(STARS), "**": {"**"}}


class Expressions:
    """
    Args:
        stream: Iterator of the tokens of a template.

    Attributes:
        current: The token the parser stands on.

    Each `parse_*` method reads one form from the current token on and stands
    behind it afterwards. It returns what the form is: TARGET for a name or a
    tuple of names, which a tag may assign to, CALL for a call, else OTHER.
    """

    def __init__(self, stream):
        self.stream = stream
        self.waiting = []
        self.current = Token(END, "", 1)
        self.advance()

    def advance(self) -> Token:
        passed = self.current
        self.current = self.waiting.pop() if self.waiting else next(self.stream, Token(END, "", passed.line))
        return passed

    def following(self) -> Token:
        if not self.waiting:
            self.waiting.append(next(self.stream, Token(END, "", self.current.line)))
        return self.waiting[0]

    def fail(self) -> None:
        raise JinjaError(self.current.line)

    def at(self, kind: str) -> bool:
        return self.current.kind == kind

    def at_word(self, *words: str) -> bool:
        return self.at(NAME) and self.current.value in words

    def skip(self, kind: str) -> bool:
        found = self.at(kind)
        if found:
            self.advance()
        return found

    def skip_word(self, word: str) -> bool:
        found = self.at_word(word)
        if found:
            self.advance()
        return found

    def expect(self, kind: str) -> Token:
        if not self.at(kind):
            self.fail()
        return self.advance()

    def expect_word(self, word: str) -> None:
        if not self.skip_word(word):
            self.fail()

    def parse_target(self, ends: tuple, attribute: bool) -> None:
        """
        Args:
            ends: Words that end the list of names.
            attribute: Whether `namespace.name` is a target too.

        Raises:
            JinjaError: Where something else than names stands here.
        """
        line = self.current.line
        if self.parse_tuple(lambda: self.parse_primary(attribute), ends) != TARGET:
            raise JinjaError(line)

    def parse_name(self) -> str:
        name = self.expect(NAME).value
        if name in CONSTANTS:
            self.fail()
        return name

    def parse_tuple(self, parse, ends: tuple) -> str:
        """
        Args:
            parse: Method that reads one item.
            ends: Words that end the tuple.

        Returns:
            What the only item is; TARGET for several that all are, else
            OTHER.
        """
        found, several = [], False
        while not (self.current.kind in TUPLE_END or self.at_word(*ends)):
            found.append(parse())
            if not self.skip(","):
                break
            several = True
        if not found:
            self.fail()
        return found[0] if not several else TARGET if set(found) == {TARGET} else OTHER

    def parse_expression(self) -> str:
        kind = self.parse_or()
        while self.skip_word("if"):
            kind = OTHER
            self.parse_or()
            if self.skip_word("else"):
                self.parse_expression()
        return kind

    def parse_or(self) -> str:
        kind = self.parse_not()
        while self.at_word("or", "and"):
            self.advance()
            kind = OTHER
            self.parse_not()
        return kind

    def parse_not(self) -> str:
        negated = False
        while self.skip_word("not"):
            negated = True
        kind = self.parse_level(0)
        while self.skip_comparison():
            kind = OTHER
            self.parse_level(0)
        return OTHER if negated else kind

    def skip_comparison(self) -> bool:
        if self.at_word("not"):
            following = self.following()
            if following.kind != NAME or following.value != "in":
                return False
            self.advance()
        elif self.current.kind not in COMPARISONS and not self.at_word("in"):
            return False
        self.advance()
        return True

    def parse_level(self, level: int) -> str:
        """
        Args:
            level: Index into LEVELS, the operators that bind weakest first.

        Returns:
            What the expression of that level is.
        """
        if level == len(LEVELS):
            return self.parse_unary(True)
        kind = self.parse_level(level + 1)
        while self.current.kind in LEVELS[level]:
            self.advance()
            kind = OTHER
            self.parse_level(level + 1)
        return kind

    def parse_unary(self, filtered: bool) -> str:
        signed = self.current.kind in SUMS
        if signed:
            self.advance()
            self.parse_unary(False)
        kind = self.parse_postfix(OTHER if signed else self.parse_primary(False))
        while filtered and (self.at("|") or self.at("(") or self.at_word("is")):
            kind = self.parse_applied()
        return kind

    def parse_applied(self) -> str:
        if self.at("("):
            self.parse_arguments()
            return CALL
        if self.at("|"):
            self.advance()
            self.parse_filter()
        else:
            self.advance()
            self.parse_test()
        return OTHER

    def parse_primary(self, attribute: bool) -> str:
        """
        Args:
            attribute: Whether `namespace.name` is a target too.

        Returns:
            What the name, constant or bracketed form is.
        """
        opening = self.current
        if opening.kind not in STARTS:
            self.fail()
        if opening.kind in "[{":
            return self.parse_items()
        self.advance()
        if opening.kind == "(":
            kind = OTHER if self.at(")") else self.parse_tuple(self.parse_expression, ())
            self.expect(")")
            return kind
        while opening.kind == TEXT and self.skip(TEXT):
            continue
        return self.parse_member(attribute) if opening.kind == NAME and opening.value not in CONSTANTS else OTHER

    def parse_member(self, attribute: bool) -> str:
        if attribute and self.skip("."):
            self.expect(NAME)
        return TARGET

    def parse_items(self) -> str:
        keyed = self.advance().kind == "{"
        closing = "}" if keyed else "]"
        while not self.at(closing):
            self.parse_expression()
            if keyed:
                self.expect(":")
                self.parse_expression()
            if not self.at(closing):
                self.expect(",")
        self.advance()
        return OTHER

    def parse_postfix(self, kind: str) -> str:
        while self.current.kind in ".[(":
            if self.at("("):
                self.parse_arguments()
                kind = CALL
                continue
            kind = OTHER
            if self.advance().kind == "[":
                self.parse_subscript()
            elif self.current.kind in (NAME, INTEGER):
                self.advance()
            else:
                self.advance()
                self.fail()
        return kind

    def parse_subscript(self) -> None:
        first = True
        while not self.at("]"):
            if not first:
                self.expect(",")
            first = False
            if not self.at(":"):
                self.parse_expression()
            for _ in range(2):
                if self.skip(":") and self.current.kind not in "]:,":
                    self.parse_expression()
        self.advance()

    def parse_arguments(self) -> None:
        """
        Raises:
            JinjaError: Also where a plain argument follows a named one, or
                any but `**` a `*`.
        """
        opening, passed = self.expect("("), set()
        while not self.at(")"):
            kind = self.skip_marks()
            if not passed.isdisjoint(BARRED[kind]):
                raise JinjaError(opening.line)
            passed.add(kind)
            self.parse_expression()
            if not self.at(")"):
                self.expect(",")
        self.advance()

    def skip_marks(self) -> str:
        """
        Returns:
            The kind of the argument that starts here, a key of BARRED; the
            parser stands on its value.
        """
        if self.current.kind in STARS:
            return self.advance().kind
        if not self.at(NAME) or self.following().kind != "=":
            return PLAIN
        self.advance()
        return self.advance().kind

    def parse_dotted(self) -> None:
        self.expect(NAME)
        while self.skip("."):
            self.expect(NAME)

    def parse_filter(self) -> None:
        self.parse_dotted()
        if self.at("("):
            self.parse_arguments()

    def parse_test(self) -> None:
        self.skip_word("not")
        self.parse_dotted()
        if self.at("("):
            self.parse_arguments()
        elif self.current.kind in STARTS and not self.at_word(*AFTER_TEST):
            if self.at_word("is"):
                self.fail()
            self.parse_postfix(self.parse_primary(False))
