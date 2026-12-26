import functools
from re import Pattern, _compiler, _parser, error
from re import _constants as sre

CHARACTERS = (sre.LITERAL, sre.NOT_LITERAL, sre.ANY, sre.IN)
REPEATS = (sre.MAX_REPEAT, sre.MIN_REPEAT)
STARTS = (sre.AT_BEGINNING, sre.AT_BEGINNING_STRING)
KEPT_PROGRAMS = 256
LONGEST = 10_000


class Unsupported(ValueError):
    pass


class Overworked(ValueError):
    pass


class Automaton:
    """
    Args:
        patterns: Regexes program() accepts under the cap, searched for in one
            pass.
        cap: Most steps one pattern may expand to, as program() takes it.
        work: Most steps the automaton may compute in its life.

    Raises:
        Overworked: The patterns alone expand to more steps than `work`.
    """

    def __init__(self, patterns: tuple, cap: int, work: int):
        self.steps = []
        self.starts = []
        self.owners = {}
        self.moves = {}
        self.states = {}
        self.left = work
        for number, pattern in enumerate(patterns):
            steps = program(pattern, cap)
            self.spend(len(steps))
            self.starts.append(len(self.steps))
            self.steps += shifted(steps, len(self.steps))
            self.owners[len(self.steps) - 1] = number
        self.loose = [start for start in self.starts if self.steps[start][0] != "start"]

    def spend(self, steps: int) -> None:
        self.left -= steps
        if self.left < 0:
            raise Overworked

    def matches(self, text: str) -> frozenset:
        """
        Args:
            text: The text searched.

        Returns:
            The position of each pattern re.search() finds in the text,
            decided by stepping every thread of every pattern at once. A step
            taken before from the same threads over the same character is
            looked up, so what counts against `work` is what is new.

        Raises:
            Overworked: The automaton computed more than `work` steps.
        """
        threads = frozenset()
        found = frozenset()
        for index in range(len(text) + 1):
            if len(found) == len(self.starts) or (index and not threads and not self.loose):
                break
            key = (threads, *surroundings(text, index))
            if key not in self.moves:
                self.moves[key] = self.moved(threads, text, index)
            threads, closed = self.moves[key]
            found |= closed
        return found

    def moved(self, threads: frozenset, text: str, index: int) -> tuple:
        reached, visited = closure(self.steps, [*threads, *(self.loose if index else self.starts)], text, index)
        self.spend(visited)
        closed = frozenset(self.owners[step] for step in reached if step in self.owners)
        passed = frozenset(step + 1 for step in reached if step not in self.owners and self.steps[step][1].match(text, index))
        return self.states.setdefault(passed, passed), closed


def surroundings(text: str, index: int) -> tuple:
    """
    Args:
        text: The text searched.
        index: A position in it, its end included.

    Returns:
        All that decides an anchor or a character test there: the kind of the
        character before it, the character itself, and whether that is the
        line break ending the text.
    """
    before = text[index - 1] if index else None
    kind = before if before in (None, "\n") else (before.isalnum() or before == "_", before.isascii())
    here = text[index] if index < len(text) else None
    return kind, here, here == "\n" and index == len(text) - 1


def closure(steps: list, starts: list, text: str, index: int) -> tuple:
    """
    Args:
        steps: The steps of an Automaton.
        starts: The steps its threads stand on.
        text: The text searched.
        index: The position in it.

    Returns:
        The character and match steps they reach without consuming anything,
        and how many steps that took.
    """
    seen = set()
    reached = set()
    pending = list(starts)
    while pending:
        step = pending.pop()
        if step in seen:
            continue
        seen.add(step)
        kind, *operands = steps[step]
        if kind in ("fork", "jump"):
            pending.extend(operands)
        elif kind in ("start", "assert"):
            if operands[0].match(text, index) is not None:
                pending.append(step + 1)
        else:
            reached.add(step)
    return reached, len(seen)


def shifted(steps, offset: int) -> list:
    """
    Args:
        steps: Steps whose fork and jump targets count from their first.
        offset: Where they are placed.

    Returns:
        The steps with those targets moved by the offset.
    """
    return [(step[0], *(target + offset for target in step[1:])) if step[0] in ("fork", "jump") else step for step in steps]


def check_regex(pattern: str) -> None:
    """
    Args:
        pattern: A regex a settings file declares.

    Raises:
        re.error: It is no regex.
        ValueError: It is longer than LONGEST or its flags contradict each
            other.
        OverflowError: A repeat count is too large.
        RecursionError: Its groups nest too deep.
    """
    if len(pattern) > LONGEST:
        raise Unsupported(f"it is longer than {LONGEST} characters")
    _parser.parse(pattern, 0)


@functools.lru_cache(maxsize=KEPT_PROGRAMS)
def program(pattern: str, cap: int) -> tuple:
    """
    Args:
        pattern: A regex string.
        cap: Most steps the pattern may expand to: `pattern_steps` of
            comments.yml.

    Returns:
        Its steps: `char`, `start` and `assert` steps holding a one-item
        compiled regex, a `start` one matching nowhere but at the start of
        the text, `fork` and `jump` steps, and a closing `match` step.

    Raises:
        Unsupported: The pattern does not compile, uses a construct Rust's
            regex crate lacks, such as a backreference or a look-around, or
            expands to more than cap steps.
    """
    try:
        parsed = _parser.parse(pattern, 0)
    except error as failure:
        raise Unsupported(f"does not compile: {failure}") from failure
    if size(parsed) > cap:
        raise Unsupported(f"expands to more than {cap} steps")
    steps = []
    emit(parsed, parsed.state, parsed.state.flags, steps)
    steps.append(("match", None))
    return tuple(steps)


def size(items) -> int:
    total = 0
    for op, operand in items:
        if op == sre.SUBPATTERN:
            total += size(operand[3])
        elif op == sre.BRANCH:
            total += sum(size(alternative) + 2 for alternative in operand[1])
        elif op in REPEATS:
            low, high, item = operand
            copies = low + 1 if high == sre.MAXREPEAT else high
            total += (size(item) + 1) * max(copies, 1) + 1
        else:
            total += 1
    return total


def emit(items, state, flags: int, steps: list) -> None:
    for op, operand in items:
        if op in CHARACTERS:
            steps.append(("char", single(op, operand, state, flags)))
        elif op == sre.AT:
            start = operand in STARTS and (operand == sre.AT_BEGINNING_STRING or not flags & sre.SRE_FLAG_MULTILINE)
            steps.append(("start" if start else "assert", single(op, operand, state, flags)))
        elif op == sre.SUBPATTERN:
            emit(operand[3], state, (flags | operand[1]) & ~operand[2], steps)
        elif op == sre.BRANCH:
            branch(operand[1], state, flags, steps)
        elif op in REPEATS:
            repeat(operand, state, flags, steps)
        else:
            raise Unsupported(f"uses {op}, which Rust's regex crate lacks")


def single(op, operand, state, flags: int) -> Pattern:
    item = _parser.SubPattern(state, [(op, operand)])
    scoped = (sre.SUBPATTERN, (None, flags & ~state.flags, state.flags & ~flags, item))
    return _compiler.compile(_parser.SubPattern(state, [scoped]), 0)


def branch(alternatives: list, state, flags: int, steps: list) -> None:
    exits = []
    for alternative in alternatives[:-1]:
        fork = len(steps)
        steps.append(None)
        emit(alternative, state, flags, steps)
        exits.append(len(steps))
        steps.append(None)
        steps[fork] = ("fork", fork + 1, len(steps))
    emit(alternatives[-1], state, flags, steps)
    for jump in exits:
        steps[jump] = ("jump", len(steps))


def repeat(operand: tuple, state, flags: int, steps: list) -> None:
    low, high, item = operand
    body = []
    emit(item, state, flags, body)
    for _ in range(low):
        steps.extend(shifted(body, len(steps)))
    if high == sre.MAXREPEAT:
        fork = len(steps)
        steps.append(("fork", fork + 1, fork + len(body) + 2))
        steps.extend(shifted(body, fork + 1))
        steps.append(("jump", fork))
        return
    end = len(steps) + (high - low) * (len(body) + 1)
    for _ in range(high - low):
        steps.append(("fork", len(steps) + 1, end))
        steps.extend(shifted(body, len(steps)))
