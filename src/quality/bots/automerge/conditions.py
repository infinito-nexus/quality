import re
from dataclasses import dataclass
from itertools import accumulate

TOKEN = re.compile(
    r"""\s*(?:
        (?P<text>'[^']*(?:''[^']*)*')
        |(?P<number>-?(?:0x[0-9a-fA-F]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?))
        |(?P<name>[A-Za-z_][\w-]*)
        |(?P<sign>\|\||&&|[=!<>]=|[!<>()\[\].,*])
    )""",
    re.VERBOSE,
)
NAME = re.compile(r"[A-Za-z_][\w-]*")
LEVELS = {"||": 1, "&&": 2, "==": 3, "!=": 3, "<": 4, "<=": 4, ">": 4, ">=": 4}
LOWEST = 1
SHIFTS = {"(": 1, "[": 1, ")": -1, "]": -1}
NESTING_LIMIT = 40
LENGTH_LIMIT = 21000
EMPTY = "''"
CONSTANTS = {"true": ("true", True), "false": ("false", False), "null": (EMPTY, False)}
ALIASES = {
    "github.base_ref": "github.event.pull_request.base.ref",
    "github.event.pull_request.base.repo.default_branch": "github.event.repository.default_branch",
}
STATUS = re.compile(r"\b(?:success|always|failure|cancelled)\s*\(", re.IGNORECASE)
SUCCESS = re.compile(r"('[^']*')|\bsuccess\s*\(\s*\)", re.IGNORECASE)
BROKEN = re.compile(r"('[^']*')|\b(?:failure|cancelled)\s*\(\s*\)", re.IGNORECASE)
USUAL = frozenset({"always()", "success()", "!cancelled()"})
LITERAL_OR_BLANK = re.compile(r"('[^']*')|\s+")


class Unreadable(Exception):
    pass


@dataclass(frozen=True)
class Facts:
    """
    Args:
        values: Context path in lower case to the literal it holds, as
            quoted() writes it.
        differ: Pairs of context paths or literals known to be unequal.
    """

    values: dict
    differ: frozenset


@dataclass(frozen=True)
class Value:
    """
    Args:
        key: A context path in lower case, a literal as quoted() writes it,
            or None for a computed value.
        yes: The cases in which it can be true, one bit each.
        no: The cases in which it can be false.
    """

    key: str | None
    yes: int
    no: int


NOTHING = Facts({}, frozenset())


def quoted(text: str) -> str:
    return f"'{text.lower()}'"


def pair(left: str, right: str) -> frozenset:
    return frozenset((left, right))


class Cases:
    def __init__(self, facts: list):
        """
        Args:
            facts: The Facts of every case a condition is judged for.
        """
        self.facts = facts
        self.every = (1 << len(facts)) - 1
        self.known = {key for each in facts for key in (*each.values, *(key for two in each.differ for key in two))}
        self.found = {}

    def constant(self, key: str, true: bool) -> Value:
        return Value(key, self.every if true else 0, 0 if true else self.every)

    def open(self, key: str | None) -> Value:
        return Value(key, self.every, self.every)

    def path(self, key: str) -> Value:
        if key not in self.known:
            return self.open(key)
        if key not in self.found:
            held = [each.values.get(key) for each in self.facts]
            yes = sum((value != EMPTY) << place for place, value in enumerate(held))
            no = sum((value in (None, EMPTY)) << place for place, value in enumerate(held))
            self.found[key] = Value(key, yes, no)
        return self.found[key]

    def equal(self, left: Value, right: Value) -> Value:
        """
        Returns:
            Where `left == right` can be true and where false. GitHub compares
            text without case; two operands nobody knows can be equal or not.
        """
        keys = (left.key, right.key)
        if None in keys or (keys[0] != keys[1] and self.known.isdisjoint(keys) and not all(key[0] == "'" for key in keys)):
            return self.open(None)
        if keys not in self.found:
            results = [self.compared(keys, each) for each in self.facts]
            yes, no = (sum((value in results[place]) << place for place in range(len(results))) for value in (True, False))
            self.found[keys] = Value(None, yes, no)
        return self.found[keys]

    def compared(self, keys: tuple, facts: Facts) -> tuple:
        left, right = (facts.values[key] if key in facts.values else key for key in keys)
        if left == right:
            return (True,)
        differ = (left[0] == "'" and right[0] == "'") or pair(left, right) in facts.differ
        return (False,) if differ else (True, False)

    def joined(self, sign: str, left: Value, right: Value) -> Value:
        if sign == "&&":
            return Value(None, left.yes & right.yes, left.no | right.no)
        if sign == "||":
            return Value(None, left.yes | right.yes, left.no & right.no)
        if LEVELS[sign] != LEVELS["=="]:
            return self.open(None)
        same = self.equal(left, right)
        return Value(None, same.no, same.yes) if sign == "!=" else same


class Reader:
    def __init__(self, tokens: list, cases: Cases):
        self.tokens = tokens
        self.pos = 0
        self.cases = cases

    def peek(self) -> str:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else ""

    def take(self) -> str:
        token = self.peek()
        self.pos += 1
        return token

    def expect(self, sign: str) -> None:
        if self.take() != sign:
            raise Unreadable

    def whole(self) -> Value:
        value = self.expression(LOWEST)
        self.expect("")
        return value

    def expression(self, level: int) -> Value:
        left = self.negated()
        while self.peek() in LEVELS and LEVELS[self.peek()] >= level:
            sign = self.take()
            left = self.cases.joined(sign, left, self.expression(LEVELS[sign] + 1))
        return left

    def negated(self) -> Value:
        count = 0
        while self.peek() == "!":
            self.take()
            count += 1
        value = self.operand()
        if not count:
            return value
        return Value(None, value.no, value.yes) if count % 2 else Value(None, value.yes, value.no)

    def operand(self) -> Value:
        token = self.take()
        if token[:1] == "'":
            return self.cases.constant(token.lower(), token != EMPTY)
        if token[:1].isdigit() or token[:1] == "-":
            return self.cases.open(None)
        if token == "(":
            value = self.expression(LOWEST)
            self.expect(")")
            return value if self.path("") == "" else self.cases.open(None)
        if NAME.fullmatch(token) is None:
            raise Unreadable
        return self.named(token.lower())

    def named(self, name: str) -> Value:
        if self.peek() == "(":
            self.arguments()
            self.path("")
            return self.cases.constant(*CONSTANTS["true"]) if name == "always" else self.cases.open(None)
        if name in CONSTANTS:
            return self.cases.constant(*CONSTANTS[name])
        path = self.path(name)
        return self.cases.open(None) if path is None else self.cases.path(ALIASES[path] if path in ALIASES else path)

    def arguments(self) -> None:
        self.expect("(")
        while self.peek() != ")":
            self.expression(LOWEST)
            if self.peek() != ")":
                self.expect(",")
        self.expect(")")

    def path(self, start: str) -> str | None:
        """
        Args:
            start: The name read so far, empty after a call or a group.

        Returns:
            The name with every `.name` and `['name']` behind it, None when
            a filter or a computed index makes it no fixed path.
        """
        found = [start]
        while self.peek() in (".", "["):
            found.append(self.index() if self.take() == "[" else self.step())
        return None if None in found else ".".join(found)

    def step(self) -> str | None:
        token = self.take()
        if token == "*":
            return None
        if NAME.fullmatch(token) is None:
            raise Unreadable
        return token.lower()

    def index(self) -> str | None:
        if self.peek() == "*":
            self.take()
            key = None
        else:
            key = self.expression(LOWEST).key
        self.expect("]")
        return key[1:-1] if key is not None and key[0] == "'" else None


UNKNOWN = Cases([NOTHING])


def tokens_of(text: str) -> list:
    found = []
    pos = 0
    end = len(text.rstrip())
    while pos < end:
        hit = TOKEN.match(text, pos)
        if hit is None:
            raise Unreadable
        found.append(hit.group(hit.lastgroup))
        pos = hit.end()
    if max(accumulate(SHIFTS[token] if token in SHIFTS else 0 for token in found), default=0) > NESTING_LIMIT:
        raise Unreadable
    return found


def inner(text: str) -> str | None:
    """
    Returns:
        What stands inside a text that is one `${{ }}`, else None. A blank or
        a line break around it, as `|` leaves one, is text of its own.
    """
    return text[3:-2] if text.startswith("${{") and text.endswith("}}") else None


def judged(condition: str, cases: Cases) -> Value:
    """
    Args:
        condition: The text of an `if:`, empty without one.
        cases: What is known when it is evaluated.

    Returns:
        In which cases it can be true and in which false: in all of them for
        a text that is no readable expression.
    """
    body = inner(condition)
    text = condition if body is None else body
    try:
        tokens = tokens_of(text) if len(text) <= LENGTH_LIMIT else []
        return Reader(tokens, cases).whole() if tokens else cases.open(None)
    except Unreadable:
        return cases.open(None)


def open_cases(condition: str, cases: Cases) -> int:
    """
    Args:
        condition: As in judged().
        cases: As in judged().

    Returns:
        The cases in which it can be true, one bit each. A text that is no
        readable expression can in all of them: GitHub takes one with text
        around its `${{ }}` as true.
    """
    return judged(condition, cases).yes


def may_hold(condition: str, facts: Facts) -> bool:
    return bool(open_cases(condition, Cases([facts])))


def must_hold(condition: str, facts: Facts) -> bool:
    return not judged(condition, Cases([facts])).no


def reference(text: str) -> str | None:
    """
    Args:
        text: A value of a workflow.

    Returns:
        The context path in lower case when the text is one `${{ }}` that
        names nothing else, else None.
    """
    body = inner(text.strip())
    if body is None or len(body) > LENGTH_LIMIT:
        return None
    try:
        key = Reader(tokens_of(body), UNKNOWN).whole().key
    except Unreadable:
        return None
    return key if key is not None and key[0] != "'" else None


def normal(condition: str) -> str:
    """
    Args:
        condition: The text of an `if:`.

    Returns:
        It without `${{ }}` and with one blank for each run of blanks, but
        for those inside a literal, which GitHub compares as they stand.
    """
    body = inner(condition)
    text = condition if body is None else body
    return LITERAL_OR_BLANK.sub(lambda found: " " if found[1] is None else found[1], text).strip()


def told(condition: str, call: re.Pattern, result: str) -> str:
    """
    Args:
        condition: The text of an `if:`.
        call: SUCCESS or BROKEN.
        result: What these calls return.

    Returns:
        The condition with that in place of them.
    """
    return call.sub(lambda found: found[1] or result, condition)


def parts_of(condition: str) -> set:
    """
    Args:
        condition: The normal() text of an `if:`.

    Returns:
        The tokens of each part that has to hold, those between its outer
        `&&`. A condition with an outer `||` is one part, and one that nobody
        can read has none.
    """
    try:
        tokens = tokens_of(condition)
    except Unreadable:
        return set()
    found, depth = [[]], 0
    for token in tokens:
        depth += SHIFTS[token] if token in SHIFTS else 0
        if token == "||" and not depth:
            return {tuple(tokens)}
        if token == "&&" and not depth:
            found.append([])
        else:
            found[-1].append(token)
    return {bare(part) for part in found}


def bare(tokens: list) -> tuple:
    """
    Args:
        tokens: The tokens of a part.

    Returns:
        The tokens without parentheses around all of them.
    """
    while tokens[:1] == ["("] and tokens[-1] == ")" and min(accumulate(SHIFTS[token] if token in SHIFTS else 0 for token in tokens[:-1])) > 0:
        tokens = tokens[1:-1]
    return tuple(tokens)


def includes(condition: str, guard: str) -> bool:
    """
    Args:
        condition: The normal() text of the `if:` of a step that needs a good
            end of all before it.
        guard: That of a step before it.

    Returns:
        Whether the first holds only where the second does, as far as both
        read the same: each part of the second is one of the first, or USUAL.
    """
    wanted = {part for part in parts_of(guard) if "".join(part).lower() not in USUAL}
    return condition == guard or (bool(wanted) and wanted <= parts_of(condition))


def survives(condition: str) -> bool:
    """
    Args:
        condition: The text of a step's `if:`, empty without one.

    Returns:
        Whether the step can run after an earlier one failed, which only a
        status function in its condition allows.
    """
    return STATUS.search(condition) is not None and may_hold(told(condition, SUCCESS, "false"), NOTHING)


def due(condition: str, facts: Facts) -> bool:
    """
    Args:
        condition: The text of a step's `if:`.
        facts: The known() of it.

    Returns:
        Whether it surely runs while every step before it ended well and
        nobody cancelled the job, by what GitHub answered.
    """
    return must_hold(told(told(condition, SUCCESS, "true"), BROKEN, "false"), facts)
