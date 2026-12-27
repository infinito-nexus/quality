import re
from functools import partial
from itertools import product
from math import inf

from quality.bots.automerge.calls import feeds, program
from quality.bots.automerge.shell.ends import (
    EITHER,
    FALSE,
    JUMPED,
    REFUSED,
    RETURNED,
    TRUE,
    swapped,
)
from quality.bots.automerge.shell.scope import UNDEFINED
from quality.bots.automerge.shell.signature.files import loosen
from quality.bots.automerge.shell.signature.speech import note, staged
from quality.bots.automerge.shell.signature.verdict import same
from quality.bots.automerge.shell.syntax.arithmetic import (
    OPENED,
    has_round,
    set_in,
)
from quality.bots.automerge.shell.syntax.grammar import (
    SUCCESS,
    Case,
    Chain,
    If,
    Loop,
    Pipe,
)
from quality.bots.automerge.shell.syntax.names import TEE
from quality.bots.automerge.shell.syntax.parts import plain
from quality.bots.automerge.shell.texts import Unreadable

ROUNDS = 5
DRAINS = frozenset({TEE, "cat"})
SEQ, SOURCE = "seq", "source"
NESTING = "FUNCNEST"
COUNTING = re.compile(rf"{SEQ}\s+(?:1\s+)?[1-9][0-9]*")


def choice(shell, node: If, tested: bool) -> int:
    done = 0
    ends = []
    sure = True
    for place, (test, body) in enumerate((*node.branches, ((), node.other))):
        with shell.outputs.only(not place):
            state = shell.body(test, True)
        done |= state & ~EITHER
        if state & TRUE:
            done |= shell.arm(partial(shell.body, body, tested), TRUE if test else shell.last, ends, sure and state == TRUE)
        if not state & FALSE:
            break
        sure = sure and state == FALSE
        shell.last = FALSE
    shell.after(ends)
    return done


def loop(shell, node: Loop, tested: bool) -> int:
    """
    Returns:
        As run(): a loop ends as its last round does, and well when it
        has none or is left by `break`.
    """
    shell.filled_in(node.values, ())
    shell.scope.gather("" if node.name.startswith(OPENED) else node.name, node.values)
    shell.promised = {}
    mark = len(shell.exits)
    moving = moved_by(shell, node)
    shell.scope.doubt(moving)
    outer, shell.changed = shell.changed, {node.name, *moving}
    shell.loops += 1
    done, endless = rounds(shell, node, tested, mark)
    shell.scope.doubt(moving)
    shell.changed |= outer
    shell.loops -= 1
    levels = {level for level, _scope in shell.exits[mark:]}
    if endless:
        done = done & ~EITHER | (TRUE if 1 in levels else 0)
    shell.exits[mark:] = [(level - 1, scope) for level, scope in shell.exits[mark:] if level > 1]
    return done | (JUMPED if levels - {1, inf} else 0)


def moved_by(shell, node: Loop) -> set:
    """
    Returns:
        The variables the head of a loop leaves unknown: those its `(( ))`
        sets, or the one of a `for` that no longer holds what it is given.
        None while no commit is followed.
    """
    if not shell.scope.unsigned:
        return set()
    return set_in([node.name]) if node.name.startswith(OPENED) else shell.bent & {node.name}


def rounds(shell, node: Loop, tested: bool, mark: int) -> tuple:
    """
    Args:
        node: The loop.
        tested: As in run().
        mark: How many `exits` there were before the loop.

    Returns:
        (how the loop can end as loop() tells, True when its test never
        fails, so that only a `break` ends it). Its rounds are run until one
        changes nothing; the last of ROUNDS starts with every variable
        unknown that those before it assigned.
    """
    entered = any(map(plain, node.values)) or counted(shell, node)
    endless = bool(node.test and shell.scope.unsigned)
    done = 0 if entered or endless else TRUE
    args = shell.scope.args
    for left in reversed(range(ROUNDS)):
        if not left:
            unsettle(shell, args)
        before = shell.scope.copy(), shell.last
        over, ended = round_of(shell, node, tested, not entered and not endless, mark)
        entered, endless, done = False, endless and not over, done | ended
        shell.last |= before[1]
        if before == (shell.scope, shell.last):
            break
    return done, endless


def unsettle(shell, args: tuple | None) -> None:
    """
    Args:
        shell: The Shell that runs a loop. Its variables get unknown that the
            rounds assigned, and while the job is followed for a commit the
            arguments when the rounds changed them.
        args: The arguments in front of the loop.
    """
    shell.scope.doubt(shell.changed)
    if shell.scope.unsigned and args != shell.scope.args:
        shell.scope.args = None


def counted(shell, node: Loop) -> bool:
    """
    Args:
        shell: The Shell that runs the loop.
        node: The loop.

    Returns:
        Whether it surely has a round because it counts, with a `seq` that
        prints a number or in its `(( ))`. That is read only while the job is
        followed for a commit.
    """
    if not shell.scope.unsigned:
        return False
    listed = SEQ not in shell.scope.functions and any(len(word) == 1 and COUNTING.fullmatch(word[0].text) for word in node.values)
    return listed or has_round(node.name)


def round_of(shell, node: Loop, tested: bool, over: bool, mark: int) -> tuple:
    """
    Args:
        node: The loop.
        tested: As in run().
        over: False when the round takes place for sure, unless the test in
            front of it can fail.
        mark: As in rounds().

    Returns:
        (whether the loop can be over in front of the round, how it can end
        as loop() tells). The scope is then the one for the next round and
        for what follows the loop.
    """
    state = shell.body(node.test, True)
    fails = bool(state & FALSE)
    over = over or fails
    ends = [shell.scope] if over else []
    done = state & ~EITHER
    if state & TRUE:
        done |= shell.arm(partial(shell.body, node.body, tested), TRUE if node.test else shell.last, ends, False)
    left = [scope for levels, scope in shell.exits[mark:] if levels == 1]
    shell.after(ends + left)
    ended = bool(left) or (fails and bool(shell.scope.unsigned))
    return over, done & ~JUMPED | TRUE * ended


def met(shell, subjects: tuple, patterns: tuple) -> bool:
    """
    Args:
        shell: The Shell that runs a `case`.
        subjects: Every text it looks at.
        patterns: The patterns of one of its arms.

    Returns:
        Whether that arm surely takes each of them: with `*`, and with the
        same words while the job is followed for a commit.
    """
    if any(plain(pattern) == "*" for pattern in patterns):
        return True
    if not shell.scope.unsigned:
        return False
    texts = [found[0] for found in map(shell.scope.text, patterns) if len(found) == 1]
    return all(any(same(subject, text) for text in texts) for subject in subjects)


def case(shell, node: Case, tested: bool) -> int:
    shell.filled_in([node.subject, *(pattern for patterns, _body in node.arms for pattern in patterns)], ())
    subjects = shell.scope.text(node.subject)
    last = shell.last
    done = 0
    ends = []
    for patterns, body in node.arms:
        pairs = product(subjects, [text for pattern in patterns for text in shell.scope.text(pattern)])
        if not all(shell.compare.opposed(*pair, True) for pair in pairs):
            done |= shell.arm(partial(shell.body, body, tested), last, ends, False)
        if met(shell, subjects, patterns):
            break
    else:
        done |= TRUE
        ends.append(shell.scope)
    shell.after(ends)
    return done


def chain(shell, node: Chain, tested: bool) -> int:
    writes = dict(shell.scope.writes)
    state = shell.run(node.first, True)
    if shell.scope.unsigned and node.rest[-1][1] is SUCCESS:
        loosen(shell.scope, writes)
    for place, (sign, part) in enumerate(node.rest, start=1):
        wanted = TRUE if sign == "&&" else FALSE
        if state & wanted:
            skipped = state & ~wanted
            ends = [shell.kept_promise(skipped & EITHER)] if skipped & EITHER else []
            state = skipped | shell.arm(partial(shell.run, part, tested or place < len(node.rest)), wanted, ends, not skipped)
            shell.after(ends)
    return state


def readers(shell, stages: tuple) -> list:
    """
    Args:
        shell: The Shell that runs the pipe.
        stages: The stages of a pipe.

    Returns:
        (stage, whether one behind it can run what it prints, whether
        they read all of it, the files of GitHub it gets to) per stage.
    """
    runs, drained, sinks = shell.fed, True, shell.outputs.sinks
    found = []
    for stage in reversed(stages):
        found.append((stage, runs, drained, sinks))
        words = getattr(stage, "words", ())
        ways = shell.scope.called(words)
        runs = runs or any(map(feeds, ways))
        drained = drained and all(program(way) in DRAINS for way in ways)
        sinks = sinks | shell.outputs.copied(words, shell.scope)
    return found[::-1]


def pipe(shell, node: Pipe, tested: bool) -> int:
    """
    Returns:
        As run(). A stage in front of one that may end early can be cut
        off before it writes.
    """
    tested = tested or node.negated
    first, final = node.stages[0], node.stages[-1]
    if first is final:
        return swapped(shell.run(first, tested))
    outer, last = (shell.fed, shell.piped), shell.last
    scopes, wrote = staged(node.stages, shell.scope)
    for scope, (stage, runs, drained, sinks) in zip(scopes, readers(shell, node.stages), strict=True):
        shell.served = None if stage is first else stage
        shell.fed, shell.piped, shell.last = runs, outer[1] or stage is not final, last
        with shell.outputs.into(sinks), shell.outputs.only(drained):
            state = shell.aside((stage,), tested, scope, 0)
    shell.fed, shell.piped = outer
    note(wrote, shell.scope, False)
    return swapped(state) if node.negated else shell.settled(state, tested)


def entered(shell, nodes: tuple, args: tuple | None, tested: bool) -> int:
    """
    Args:
        shell: The Shell that runs them.
        nodes: The commands of a function or of a sourced file.
        args: The arguments it is given.
        tested: As in run().

    Returns:
        As run(). A call of itself adds nothing that is not known yet, but
        while the job is followed for a commit it is repeated(), and one of
        UNDEFINED adds nothing at all.
    """
    key = id(nodes)
    if nodes is UNDEFINED or (key in shell.active and not shell.scope.unsigned):
        return EITHER
    if key in shell.again:
        return shell.again[key]
    if key in shell.active:
        return repeated(shell, nodes, tested)
    shell.active.add(key)
    state = through(shell, nodes, args, tested)
    shell.active.discard(key)
    return state


def through(shell, nodes: tuple, args: tuple | None, tested: bool) -> int:
    """
    Returns:
        How the commands end, as entered() takes them. A sourced file can
        leave the loop around it.
    """
    mark = len(shell.exits)
    outer, shell.scope.args = shell.scope.args, args
    returns, shell.returns = shell.returns, True
    with shell.trail.into(nodes):
        state = shell.body(nodes, tested)
    shell.after(([shell.scope] if state & EITHER else []) + [scope for levels, scope in shell.exits[mark:] if levels == inf])
    shell.exits[mark:] = [(levels, scope) for levels, scope in shell.exits[mark:] if levels < inf]
    shell.ending, shell.scope.args, shell.returns = shell.scope.args, outer, returns
    returned = (TRUE if state & RETURNED else 0) | (FALSE if state & REFUSED else 0)
    return state & ~(RETURNED | REFUSED) | returned


def repeated(shell, nodes: tuple, tested: bool) -> int:
    """
    Args:
        shell: As in entered().
        nodes: The commands of a function that calls itself.
        tested: As in run().

    Returns:
        How such a call ends, whatever the arguments are and whatever the
        variables hold that it sets. One that only ever calls itself again
        has no end, unless NESTING gives it one.

    Raises:
        Unreadable: Where the variable NESTING is set.
    """
    if NESTING in shell.scope.texts:
        raise Unreadable
    key, start, moving, stable = id(nodes), shell.scope, set(), False
    outer, shell.changed, shell.again[key] = shell.changed, set(), 0
    while not stable:
        shell.scope = start.copy()
        shell.scope.doubt(moving)
        state = through(shell, nodes, None, tested)
        stable = shell.changed <= moving and not state & ~shell.again[key]
        shell.again[key] |= state
        moving |= shell.changed
    del shell.again[key]
    shell.scope.doubt(moving)
    shell.changed = outer | moving
    return state


def source(shell, words: list, tested: bool) -> int:
    trees = [shell.files.tree(path) for path, _place in shell.files.run_by([SOURCE, *words[1:]], False)]
    if len(trees) != 1 or trees[0] is None:
        shell.outputs.complete = False
        shell.outputs.foreign()
        shell.scope.doubt(shell.scope.texts)
        shell.scope.args = None if shell.scope.unsigned else shell.scope.args
        return EITHER
    given, outer = tuple(words[2:]), shell.scope.args
    mark, shell.ending = len(shell.exits), None
    state = entered(shell, trees[0], given or outer, tested)
    if shell.scope.unsigned:
        handed_back(shell, given, outer, shell.exits[mark:])
    return state


def handed_back(shell, given: tuple, outer: tuple | None, exits: list) -> None:
    """
    Args:
        shell: The Shell behind a sourced file.
        given: The arguments of the file. Nobody can tell what is left of
            the ones around it when the file changes its own, and without
            any it changes those.
        outer: The arguments in front of it.
        exits: The exits() by which the file leaves a loop around it.
    """
    if shell.ending != (given or outer):
        shell.scope.args = None if given else shell.ending
    for _levels, scope in exits if given else ():
        scope.args = None
