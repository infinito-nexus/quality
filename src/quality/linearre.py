import functools
from re import Pattern, _compiler, _parser, error
from re import _constants as sre

CHARACTERS = (sre.LITERAL, sre.NOT_LITERAL, sre.ANY, sre.IN)
REPEATS = (sre.MAX_REPEAT, sre.MIN_REPEAT)


class Unsupported(ValueError):
    pass


def searches(pattern: str, text: str, cap: int) -> bool:
    """
    Args:
        pattern: A regex program() accepts under the cap.
        text: The text searched.
        cap: Most steps the pattern may expand to, as program() takes it.

    Returns:
        Whether re.search(pattern, text) finds a match, decided by stepping
        every thread at once, so the time is linear in the text's length
        whatever the pattern's nesting.
    """
    steps = program(pattern, cap)
    final = len(steps) - 1
    threads = []
    for index in range(len(text) + 1):
        reached = closure(steps, [*threads, 0], text, index)
        if final in reached:
            return True
        threads = [step + 1 for step in reached if step != final and steps[step][1].match(text, index)]
    return False


def closure(steps: tuple, starts: list, text: str, index: int) -> set:
    seen = set()
    reached = set()
    pending = list(starts)
    while pending:
        step = pending.pop()
        if step in seen:
            continue
        seen.add(step)
        kind, *operands = steps[step]
        if kind == "fork":
            pending.extend(operands)
        elif kind == "jump":
            pending.append(operands[0])
        elif kind == "assert":
            if operands[0].match(text, index) is not None:
                pending.append(step + 1)
        else:
            reached.add(step)
    return reached


@functools.cache
def program(pattern: str, cap: int) -> tuple:
    """
    Args:
        pattern: A regex string.
        cap: Most steps the pattern may expand to: `pattern_steps` of
            comments.yml.

    Returns:
        Its steps: `char` and `assert` steps holding a one-item compiled
        regex, `fork` and `jump` steps, and a closing `match` step.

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
            total += (size(item) + 1) * copies + 1
        else:
            total += 1
    return total


def emit(items, state, flags: int, steps: list) -> None:
    for op, operand in items:
        if op in CHARACTERS:
            steps.append(("char", single(op, operand, state, flags)))
        elif op == sre.AT:
            steps.append(("assert", single(op, operand, state, flags)))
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
    for _ in range(low):
        emit(item, state, flags, steps)
    if high == sre.MAXREPEAT:
        fork = len(steps)
        steps.append(None)
        emit(item, state, flags, steps)
        steps.append(("jump", fork))
        steps[fork] = ("fork", fork + 1, len(steps))
        return
    forks = []
    for _ in range(high - low):
        forks.append(len(steps))
        steps.append(None)
        emit(item, state, flags, steps)
    for fork in forks:
        steps[fork] = ("fork", fork + 1, len(steps))
