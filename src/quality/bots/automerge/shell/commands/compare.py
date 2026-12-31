import re
from functools import reduce
from itertools import product
from operator import eq, ge, gt, le, lt, ne, or_

from quality.bots.automerge.owners import OWNER_FILE
from quality.bots.automerge.shell.ends import EITHER, FALSE, TRUE, swapped
from quality.bots.automerge.shell.signature.verdict import (
    BARE,
    FOR_TRUE,
    denied,
    refused,
    same,
)
from quality.bots.automerge.shell.syntax.arithmetic import compared_in
from quality.bots.automerge.shell.texts import (
    ACTOR_TEXT,
    FAILURE,
    PLAIN_WORDS,
    SUCCESS,
    UNSURE,
    number,
)

COMPARED = frozenset({"=", "==", "!="})
MATCHES = "=~"
ORDERS = {"-eq": eq, "-ne": ne, "-gt": gt, "-ge": ge, "-lt": lt, "-le": le}
AND, OR = frozenset({"&&", "-a"}), frozenset({"||", "-o"})
ENDS = AND | OR | {")"}
IN_BETWEEN = COMPARED | ORDERS.keys() | {MATCHES, "-ef", "-nt", "-ot", "<", ">"}
ASKING = re.compile("-[a-zA-Z]")
SIGNS = {"<": "-lt", "<=": "-le", ">": "-gt", ">=": "-ge", "==": "-eq", "!=": "-ne"}
TEST_LENGTH = 3
OCTAL = re.compile("0[0-9]+")
GLOB = re.compile(r"[*?\[(|]")
COMMAND = "$("
UNKNOWN = re.compile(r"\$\(|\$\{\{")


def may_break(words: list) -> bool:
    """
    Args:
        words: What stands inside a `[ ]`.

    Returns:
        Whether an answer of GitHub without quotes, once it is empty, can
        turn the result around: in any other test than `$answer = true`.
    """
    return any(word.startswith(BARE) for word in words) and (len(words) != TEST_LENGTH or words[1] == "!=")


def decimal(text: str) -> int | None:
    """
    Returns:
        As number(), None for one with a 0 in front too, which `[[ ]]` reads
        in another way than `[ ]`.
    """
    return None if OCTAL.fullmatch(text) else number(text)


def held(words: list) -> int:
    """
    Args:
        words: What stands in a test of one word or two, while the job is
            followed for a commit that is not verified.

    Returns:
        How a question whether a text is empty ends.
    """
    *sign, text = words if words else [UNSURE]
    if sign not in ([], ["-n"], ["-z"]) or PLAIN_WORDS.fullmatch(text) is None:
        return EITHER
    return TRUE if bool(text) != (sign == ["-z"]) else FALSE


def alone(words: list) -> int:
    """
    Args:
        words: What stands in a test from some place on.

    Returns:
        How many of them are one question, whatever the variables in it hold:
        an operand may look like an operator. 0 when the first two do not
        tell.
    """
    if words[1:2] and words[1] in IN_BETWEEN and len(words) >= TEST_LENGTH:
        return TEST_LENGTH
    if len(words) == 1:
        return 1
    return 2 if words and ASKING.fullmatch(words[0]) else 0


class Comparisons:
    def __init__(self, operator: re.Pattern, stranger: bool, unsigned: str):
        """
        Args:
            operator: Matches text that names the operator.
            stranger: True when anybody but the operator set the label, so
                who set it and the operator differ.
            unsigned: As in Scope.
        """
        self.operator = operator
        self.stranger = stranger
        self.unsigned = unsigned

    def test(self, words: list) -> int:
        """
        Args:
            words: A `test`, `[ ]` or `[[ ]]`.

        Returns:
            How it can end: TRUE, FALSE or both.
        """
        inside = words[1:-1] if words[-1] in ("]", "]]") else words[1:]
        if words[0] != "[[" and may_break(inside):
            return EITHER
        if self.unsigned and not inside:
            return FALSE
        state, end = self.any_of(inside, 0, words[0] == "[[")
        return state if end == len(inside) else EITHER

    def any_of(self, words: list, place: int, double: bool) -> tuple:
        """
        Args:
            words: The words of a test.
            place: Where to start in them.
            double: True inside `[[ ]]`.

        Returns:
            (how what stands there can end, the place behind it): parts
            joined by `||` or `-o`, each as every_of() reads it.
        """
        state, place = self.every_of(words, place, double)
        while place < len(words) and words[place] in OR:
            other, place = self.every_of(words, place + 1, double)
            state = (state | other) & TRUE | state & other & FALSE
        return state, place

    def every_of(self, words: list, place: int, double: bool) -> tuple:
        state, place = self.one_of(words, place, double)
        while place < len(words) and words[place] in AND:
            other, place = self.one_of(words, place + 1, double)
            state = state & other & TRUE | (state | other) & FALSE
        return state, place

    def one_of(self, words: list, place: int, double: bool) -> tuple:
        size = alone(words[place:]) if self.unsigned else 0
        if size:
            return self.compared(words[place : place + size], double), place + size
        first = words[place] if place < len(words) else ""
        if first == "!":
            state, place = self.one_of(words, place + 1, double)
            return swapped(state), place
        if first == "(":
            state, place = self.any_of(words, place + 1, double)
            return state, place + (words[place : place + 1] == [")"])
        end = next((at for at in range(place, len(words)) if words[at] in ENDS), len(words))
        return self.compared(words[place:end], double), end

    def compared(self, words: list, double: bool) -> int:
        if len(words) != TEST_LENGTH:
            return held(words) if self.unsigned else EITHER
        left, sign, right = words
        if sign not in COMPARED:
            return self.ordered(left, sign, right, double) if self.unsigned else EITHER
        alike = TRUE if self.unsigned and same(left, right) else EITHER
        alike = FALSE if self.opposed(left, right, double) else alike
        return swapped(alike) if sign == "!=" else alike

    def ordered(self, left: str, sign: str, right: str, double: bool) -> int:
        """
        Args:
            left: One operand of a test, while the job is followed for a
                commit that is not verified.
            sign: What stands between the two.
            right: The other one.
            double: As in any_of().

        Returns:
            How a search for `true` with `=~` or a comparison of two numbers
            ends. The status of a failure is a number past 0.
        """
        if double and sign == MATCHES and right in FOR_TRUE and refused(left, self.unsigned):
            return FALSE
        numbers = [1, 0] if (left, right) == (FAILURE, SUCCESS) else [*map(decimal, (left, right))]
        if sign not in ORDERS or None in numbers:
            return EITHER
        return TRUE if ORDERS[sign](*numbers) else FALSE

    def reckoned(self, lefts: tuple, sign: str, rights: tuple) -> int:
        """
        Args:
            lefts: Every number the one side of a comparison in `(( ))` may
                be, while the job is followed for a commit.
            sign: One of SIGNS.
            rights: The same for the other side.

        Returns:
            How it ends.
        """
        return reduce(or_, (self.ordered(left, SIGNS[sign], right, False) for left, right in product(lefts, rights)))

    def numbers(self, text: str, scope) -> int:
        """
        Args:
            text: The first word of a command.
            scope: What the variables hold.

        Returns:
            How a `(( ))` that compares two numbers ends, 0 for any other
            command and while no commit is followed.
        """
        found = compared_in(text) if self.unsigned else None
        if found is None:
            return 0
        left, sign, right = found
        texts = [(name,) if name.isdecimal() else scope.readings(name) for name in (left, right)]
        return self.reckoned(texts[0], sign, texts[1])

    def opposed(self, left: str, right: str, pattern: bool) -> bool:
        """
        Args:
            left: One operand of a comparison.
            right: The other one.
            pattern: True when the right one is a pattern.

        Returns:
            Whether they differ because one names only who set the label and
            the other one only the operator, or as denied() tells while the
            job is followed for a commit that is not verified.
        """
        if self.unsigned:
            return denied(left, right, self.unsigned)
        if not self.stranger or (pattern and not right.startswith(COMMAND) and GLOB.search(right)):
            return False
        return {self.named(left), self.named(right)} == {(True, False), (False, True)}

    def named(self, text: str) -> tuple:
        """
        Args:
            text: One operand of a comparison.

        Returns:
            Whether it names who set the label, and whether the operator.
            What a command prints or an expression gives that nobody worked
            out is unknown, so a login in it does not count, only the
            CODEOWNERS file the operator alone owns.
        """
        written, *unknown = UNKNOWN.split(text, maxsplit=1)
        owners = any(hit.group() == OWNER_FILE for part in unknown for hit in self.operator.finditer(part))
        return ACTOR_TEXT.search(text) is not None, owners or self.operator.search(written) is not None

    def both(self, text: str) -> bool:
        """
        Returns:
            Whether the text names who set the label and the operator while
            the two differ.
        """
        return bool(self.stranger and ACTOR_TEXT.search(text) and self.operator.search(text))
