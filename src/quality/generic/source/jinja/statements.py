from difflib import get_close_matches

from quality.generic.source.jinja.expressions import CALL, Expressions
from quality.generic.source.jinja.lexer import (
    BLOCK_BEGIN,
    BLOCK_END,
    DATA,
    END,
    NAME,
    NEWLINE,
    VARIABLE_BEGIN,
    VARIABLE_END,
    JinjaError,
    tokens,
)

OWN_OPTIONS = "#jinja2:"
OWN_DELIMITER = "_string"
CONTEXT = ("with", "without")
NEARNESS = 0.75


class UnknownTag(Exception):
    pass


class Template(Expressions):
    """
    Args:
        source: Source of a template, its line breaks as `\\n`.
    """

    def __init__(self, source: str):
        self.source = source
        super().__init__(tokens(source))

    def parse_body(self, ends: tuple) -> None:
        """
        Args:
            ends: The words that end the body, none for a whole template.
        """
        while not self.at(END):
            opening = self.advance().kind
            if opening == VARIABLE_BEGIN:
                self.parse_tuple(self.parse_expression, ())
                self.expect(VARIABLE_END)
            elif opening == BLOCK_BEGIN:
                if self.at_word(*ends):
                    return
                self.parse_statement(ends)
                self.expect(BLOCK_END)
        if ends:
            self.fail()

    def parse_block(self, *ends: str) -> str:
        """
        Args:
            ends: The words that end the body behind this tag.

        Returns:
            The one that does.
        """
        self.skip(":")
        self.expect(BLOCK_END)
        self.parse_body(ends)
        return self.advance().value

    def parse_statement(self, ends: tuple) -> None:
        if not self.at(NAME):
            self.fail()
        tag = self.current.value
        if tag not in STATEMENTS:
            known = {*STATEMENTS, *ENDINGS}
            if tag in known or self.mistyped(tag, known):
                self.fail()
            raise UnknownTag(tag)
        self.advance()
        STATEMENTS[tag](self)

    def mistyped(self, tag: str, known: set) -> bool:
        """
        Args:
            tag: The name of an unknown tag.
            known: The names of the known ones.

        Returns:
            Whether it reads like one of them, and the template closes no
            block of that name as it does for an extension.
        """
        return f"end{tag}" not in self.source and bool(get_close_matches(tag, known, n=1, cutoff=NEARNESS))

    def parse_for(self) -> None:
        self.parse_target(("in",), False)
        self.expect_word("in")
        self.parse_tuple(self.parse_or, ("recursive",))
        if self.skip_word("if"):
            self.parse_expression()
        self.skip_word("recursive")
        if self.parse_block("endfor", "else") == "else":
            self.parse_block("endfor")

    def parse_if(self) -> None:
        self.parse_tuple(self.parse_or, ())
        ended = self.parse_block("elif", "else", "endif")
        while ended == "elif":
            self.parse_tuple(self.parse_or, ())
            ended = self.parse_block("elif", "else", "endif")
        if ended == "else":
            self.parse_block("endif")

    def parse_set(self) -> None:
        self.parse_target((), True)
        if self.skip("="):
            self.parse_tuple(self.parse_expression, ())
            return
        while self.skip("|"):
            self.parse_filter()
        self.parse_block("endset")

    def parse_with(self) -> None:
        first = True
        while not self.at(BLOCK_END):
            if not first:
                self.expect(",")
            first = False
            self.parse_target((), False)
            self.expect("=")
            self.parse_expression()
        self.parse_block("endwith")

    def parse_autoescape(self) -> None:
        self.parse_expression()
        self.parse_block("endautoescape")

    def parse_named_block(self) -> None:
        name = self.expect(NAME).value
        self.skip_word("scoped")
        required = self.skip_word("required")
        self.skip(":")
        self.expect(BLOCK_END)
        if required and self.at(DATA) and self.current.value.strip():
            self.fail()
        self.parse_body(("endblock",))
        self.advance()
        self.skip_word(name)

    def parse_context(self) -> bool:
        found = self.at_word(*CONTEXT) and self.following().value == "context"
        if found:
            self.advance()
            self.advance()
        return found

    def parse_include(self) -> None:
        self.parse_expression()
        if self.at_word("ignore") and self.following().value == "missing":
            self.advance()
            self.advance()
        self.parse_context()

    def parse_import(self) -> None:
        self.parse_expression()
        self.expect_word("as")
        self.parse_name()
        self.parse_context()

    def parse_from(self) -> None:
        self.parse_expression()
        self.expect_word("import")
        while not self.parse_context():
            if self.parse_name().startswith("_"):
                self.fail()
            if self.skip_word("as"):
                self.parse_name()
            if self.parse_context() or not self.skip(","):
                return

    def parse_signature(self) -> None:
        self.expect("(")
        optional = False
        while not self.at(")"):
            self.parse_name()
            if self.skip("="):
                optional = True
                self.parse_expression()
            elif optional:
                self.fail()
            if not self.at(")"):
                self.expect(",")
                if self.at(")"):
                    self.fail()
        self.advance()

    def parse_macro(self) -> None:
        self.parse_name()
        self.parse_signature()
        self.parse_block("endmacro")

    def parse_call(self) -> None:
        if self.at("("):
            self.parse_signature()
        if self.parse_expression() != CALL:
            self.fail()
        self.parse_block("endcall")

    def parse_filtered(self) -> None:
        self.parse_filter()
        while self.skip("|"):
            self.parse_filter()
        self.parse_block("endfilter")

    def parse_print(self) -> None:
        first = True
        while not self.at(BLOCK_END):
            if not first:
                self.expect(",")
            first = False
            self.parse_expression()

    def parse_items_of_do(self) -> None:
        self.parse_tuple(self.parse_expression, ())

    def parse_trans(self) -> None:
        while not (self.at(BLOCK_END) or self.at(END)):
            self.advance()
        if self.parse_block("pluralize", "endtrans") == "pluralize":
            self.skip(NAME)
            self.parse_block("endtrans")

    def parse_word(self) -> None:
        pass


STATEMENTS = {
    "autoescape": Template.parse_autoescape,
    "block": Template.parse_named_block,
    "break": Template.parse_word,
    "call": Template.parse_call,
    "continue": Template.parse_word,
    "debug": Template.parse_word,
    "do": Template.parse_items_of_do,
    "extends": Template.parse_expression,
    "filter": Template.parse_filtered,
    "for": Template.parse_for,
    "from": Template.parse_from,
    "if": Template.parse_if,
    "import": Template.parse_import,
    "include": Template.parse_include,
    "macro": Template.parse_macro,
    "print": Template.parse_print,
    "set": Template.parse_set,
    "trans": Template.parse_trans,
    "with": Template.parse_with,
}
ENDINGS = frozenset({"elif", "else", "endautoescape", "endblock", "endcall", "endfilter", "endfor", "endif", "endmacro", "endraw", "endset", "endtrans", "endwith", "pluralize", "raw"})


def broken_template(text: str) -> list:
    """
    Args:
        text: Source of a Jinja template.

    Returns:
        [line] where its syntax breaks, else nothing. A template that sets
        delimiters of its own, uses the tag of an unknown extension or nests
        deeper than the reader follows is not judged.
    """
    header = text.partition("\n")[0]
    if header.startswith(OWN_OPTIONS) and OWN_DELIMITER in header:
        return []
    try:
        Template(NEWLINE.sub("\n", text)).parse_body(())
    except JinjaError as error:
        return [error.line]
    except (UnknownTag, RecursionError):
        return []
    return []
