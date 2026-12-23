import re

from quality.bots.automerge.shell.ends import EITHER, FALSE, TRUE, swapped
from quality.bots.automerge.shell.scope import ACTOR_TEXT

COMPARED = frozenset({"=", "==", "!="})
AND, OR = frozenset({"&&", "-a"}), frozenset({"||", "-o"})
ENDS = AND | OR | {")"}
GLOB = re.compile(r"[*?\[(|]")


class Comparisons:
    def __init__(self, operator: re.Pattern, stranger: bool):
        """
        Args:
            operator: Matches text that names the operator.
            stranger: True when anybody but the operator set the label, so
                who set it and the operator differ.
        """
        self.operator = operator
        self.stranger = stranger

    def test(self, words: list) -> int:
        """
        Args:
            words: A `test`, `[ ]` or `[[ ]]`.

        Returns:
            How it can end: TRUE, FALSE or both.
        """
        inside = words[1:-1] if words[-1] in ("]", "]]") else words[1:]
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
        if len(words) != 3 or words[1] not in COMPARED or not self.opposed(words[0], words[2], double):
            return EITHER
        return TRUE if words[1] == "!=" else FALSE

    def opposed(self, left: str, right: str, pattern: bool) -> bool:
        """
        Args:
            left: One operand of a comparison.
            right: The other one.
            pattern: True when the right one is a pattern.

        Returns:
            Whether they differ because one names who set the label and the
            other one the operator.
        """
        if not self.stranger or (pattern and not right.startswith("$(") and GLOB.search(right)):
            return False
        named = self.operator.search
        return bool((ACTOR_TEXT.search(left) and named(right)) or (ACTOR_TEXT.search(right) and named(left)))

    def both(self, text: str) -> bool:
        """
        Returns:
            Whether the text names who set the label and the operator while
            the two differ.
        """
        return bool(self.stranger and ACTOR_TEXT.search(text) and self.operator.search(text))
