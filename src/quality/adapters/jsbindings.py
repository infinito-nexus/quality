from dataclasses import dataclass

from quality.adapters.jstokens import DECLARES, OPENS, Tokens

COMBINES = frozenset("+&|?")
COMPARES = ("!", "<", ">")
BRACES = {"[": "]", "{": "}"}
ROUND = {"(": ")"}
LEAVES = frozenset(";)]}")
AHEAD = frozenset("([{,:")
BEHIND = frozenset(",]}=")
STARTS = frozenset("({};=")
HEADED = frozenset({"if", "while", "for"})
BARE = frozenset({"else", "do"})
DECLARED = "declared"
TAKEN = "taken"
SET = "set"


@dataclass(frozen=True)
class Binding:
    """
    Args:
        name: A variable.
        value: The Tokens.expression() it is set to, or the one around it.
            Where a pattern takes only this variable out of a list or an
            object written there, the first of its values, else none.
        form: DECLARED for `const a = value`, TAKEN where a pattern takes it
            out of the value, SET for each other assignment.
    """

    name: str
    value: range
    form: str


class Values:
    """
    Args:
        tokens: JavaScript or TypeScript.
    """

    def __init__(self, tokens: Tokens):
        self.tokens = tokens
        self.stop = 0
        self.last = range(0)

    def at(self, start: int) -> range:
        """
        Args:
            start: Index of the first token of a value, behind that of the
                call before.

        Returns:
            Its Tokens.expression(), or that of the value around it, so that
            no token is read twice.
        """
        if start >= self.stop:
            self.stop = self.tokens.ended(start)
            self.last = self.tokens.expression(start)
        return self.last


class Patterns:
    """
    Args:
        tokens: A test.

    Attributes:
        closed: Its pairs() of square and curly brackets.
        round: Its pairs() of round ones.
        heads: Where the brackets behind an `if` or the head of a loop close.
        entered: The brackets targets() read as a part of another pattern.
        values: The Values its patterns take apart.
    """

    def __init__(self, tokens: Tokens):
        self.tokens = tokens
        self.closed = pairs(tokens, BRACES)
        self.round = pairs(tokens, ROUND)
        self.heads = {last for first, last in self.round.items() if tokens.word(first - 1) in HEADED}
        self.entered = set()
        self.values = Values(tokens)

    def begins(self, index: int) -> bool:
        """
        Returns:
            True where the bracket at the index begins what a value is taken
            apart into: not an index, not a type and not a part of another
            pattern.
        """
        if index in self.entered or not self.sets(self.closed[index] + 1):
            return False
        if self.tokens.word(index - 1) is not None:
            return self.tokens.word(index - 1) in DECLARES | BARE
        return index == 0 or index - 1 in self.heads or self.tokens.sign(index - 1) in STARTS

    def sets(self, index: int) -> bool:
        return self.tokens.word(index) == "of" or assigns(self.tokens, index)

    def bound(self, index: int) -> list:
        """
        Args:
            index: Index of a bracket that opens.

        Returns:
            The Binding of each variable a pattern sets that begins there.
        """
        if not self.begins(index):
            return []
        names = targets(self.tokens, index, self.closed, self.entered)
        written = self.closed[index] + 2
        value = self.values.at(written + 1) if len(names) == 1 and self.takes_first(index, written) else range(0)
        return [Binding(name, value, TAKEN) for name in names]

    def takes_first(self, index: int, written: int) -> bool:
        """
        Args:
            index: Index of a bracket that opens a pattern.
            written: Index of the first token of its value.

        Returns:
            True where the value is a list or an object written there and the
            pattern begins with the first item or the first key of it.
        """
        if written not in self.closed or self.tokens.sign(written) != self.tokens.sign(index):
            return False
        return self.tokens.word(index + 1) is not None and (self.tokens.sign(index) == "[" or self.tokens.word(index + 1) == self.tokens.word(written + 1))


def assigned(tokens: Tokens) -> list:
    """
    Args:
        tokens: A test.

    Returns:
        The Binding of each variable it declares with a value, of each later
        assignment and of the parameter in front of a `=>`, in order.
    """
    found = []
    values = Values(tokens)
    patterns = Patterns(tokens)
    for index in range(len(tokens)):
        if tokens.word(index) in DECLARES and tokens.word(index + 1) is not None:
            found += declared(tokens, index, patterns)
        elif tokens.word(index) is not None and tokens.word(index - 1) not in DECLARES and assigns(tokens, index + 1):
            found.append(Binding(tokens.word(index), values.at(index + 2), SET))
        elif heads_arrow(tokens, index):
            found.append(Binding(tokens.word(index), range(0), TAKEN))
        elif index in patterns.closed:
            found += patterns.bound(index)
    return found


def declared(tokens: Tokens, index: int, patterns: Patterns) -> list:
    """
    Args:
        tokens: A test.
        index: Index of a `const`, `let` or `var` in front of a name.
        patterns: The Patterns of the test.

    Returns:
        The Binding of that name, none where it gets no value there.
    """
    equals = typed_end(tokens, index + 3, patterns) if tokens.sign(index + 2) == ":" else index + 2
    return [Binding(tokens.word(index + 1), tokens.expression(equals + 1), DECLARED)] if tokens.sign(equals) == "=" else []


def typed_end(tokens: Tokens, index: int, patterns: Patterns) -> int:
    """
    Args:
        tokens: A test.
        index: Index of the first token of the type of a variable.
        patterns: The Patterns of the test.

    Returns:
        Index of the `=` behind the type, or of what ends the declaration
        without one.
    """
    while index < len(tokens) and tokens.sign(index) not in LEAVES and tokens.word(index) not in DECLARES:
        if is_equals(tokens, index):
            return index
        around = patterns.round if tokens.sign(index) in ROUND else patterns.closed
        index = (around[index] if index in around else index) + 1
    return len(tokens)


def is_equals(tokens: Tokens, index: int) -> bool:
    return tokens.sign(index) == "=" and not tokens.text.startswith(">", tokens.found[index].end("sign"))


def heads_arrow(tokens: Tokens, index: int) -> bool:
    return tokens.word(index) is not None and tokens.sign(index + 1) == "=" and not is_equals(tokens, index + 1)


def assigns(tokens: Tokens, index: int) -> bool:
    while tokens.sign(index) in COMBINES:
        index += 1
    if not is_equals(tokens, index) or tokens.sign(index + 1) == "=":
        return False
    return not tokens.text.endswith(COMPARES, 0, tokens.found[index].start())


def pairs(tokens: Tokens, kinds: dict) -> dict:
    """
    Args:
        tokens: A test.
        kinds: Each bracket that opens to the one that closes it.

    Returns:
        Index of each such bracket that opens to that of the one that closes
        it.
    """
    found = {}
    opened = []
    for index in range(len(tokens)):
        if tokens.sign(index) in kinds:
            opened.append(index)
        elif opened and tokens.sign(index) == kinds[tokens.sign(opened[-1])]:
            found[opened.pop()] = index
    return found


def targets(tokens: Tokens, start: int, closed: dict, entered: set) -> list:
    """
    Args:
        tokens: A test.
        start: Index of the bracket that opens a pattern.
        closed: The pairs() of the test.
        entered: Takes the brackets that open a part of the pattern.

    Returns:
        The variables the pattern sets, without its keys, its defaults and
        the members of objects it sets.
    """
    found = []
    index = start
    while index < closed[start]:
        index += 1
        if tokens.sign(index) == "=":
            index = default_end(tokens, index, closed, closed[start])
        elif index in closed and (tokens.sign(index - 1) not in AHEAD or tokens.sign(closed[index] + 1) == ":"):
            index = closed[index]
        elif index in closed:
            entered.add(index)
        elif tokens.word(index) is not None and ahead(tokens, index) and tokens.sign(index + 1) in BEHIND:
            found.append(tokens.word(index))
    return found


def ahead(tokens: Tokens, index: int) -> bool:
    spread = tokens.sign(index - 1) == "." and tokens.sign(index - 2) == "."
    return spread or tokens.sign(index - 1) in AHEAD


def default_end(tokens: Tokens, index: int, closed: dict, stop: int) -> int:
    """
    Args:
        tokens: A test.
        index: Index of the `=` in front of a default.
        closed: The pairs() of the test.
        stop: Index of the last token of the pattern around it.

    Returns:
        Index of the last token of the default.
    """
    depth = 0
    while index + 1 < stop:
        sign = tokens.sign(index + 1)
        if depth == 0 and sign in {",", "]", "}"}:
            return index
        depth += (sign in OPENS and index + 1 not in closed) - (sign == ")")
        index = closed[index + 1] if index + 1 in closed else index + 1
    return index
