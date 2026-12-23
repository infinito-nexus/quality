from dataclasses import replace
from functools import partial
from itertools import dropwhile, product, takewhile
from math import inf

from quality.bots.automerge.calls import feeds, program, start_of
from quality.bots.automerge.conditions import Unreadable
from quality.bots.automerge.shell.builtins import BUILTINS
from quality.bots.automerge.shell.compare import Comparisons
from quality.bots.automerge.shell.ends import (
    EITHER,
    FAILED,
    FAILS,
    FALSE,
    JUMPED,
    REFUSED,
    RETURNED,
    SUCCEEDS,
    TRUE,
    swapped,
)
from quality.bots.automerge.shell.grammar import (
    Case,
    Chain,
    Function,
    Group,
    If,
    Loop,
    Pipe,
    Simple,
)
from quality.bots.automerge.shell.outputs import Outputs
from quality.bots.automerge.shell.programs import external
from quality.bots.automerge.shell.scope import (
    UNDEFINED,
    Scope,
    assigned,
    joined,
)
from quality.bots.automerge.shell.words import plain, substitutions

ROUNDS = 5
COMMAND_LIMIT = 10000
NAMES_PER_COMMAND = 100
SOURCE = "source"
LOCAL = frozenset({"local", "declare", "typeset"})
DECLARING = LOCAL | {"export", "readonly"}
IN_FRONT = frozenset({"command", "builtin"})
DRAINS = frozenset({"tee", "cat"})


def in_front(word: tuple) -> bool:
    return assigned(word) is not None or plain(word) in IN_FRONT


class Shell:
    def __init__(self, files, scope: Scope, stranger: bool):
        """
        Args:
            files: The tracked files of the side.
            scope: What the variables hold when the script starts.
            stranger: True to run it as if anybody but the operator had set
                the label, False to run it as if every test could pass.
        """
        self.files = files
        self.scope = scope.copy()
        self.compare = Comparisons(scope.operator, stranger)
        self.outputs = Outputs()
        self.merges = []
        self.fed = False
        self.piped = False
        self.served = None
        self.exits = []
        self.loops = 0
        self.saved = None
        self.changed = set()
        self.last = TRUE
        self.count = 0
        self.active = set()
        self.known = {}

    def run(self, node, tested: bool) -> int:
        """
        Args:
            node: A command as grammar.parsed() returns it.
            tested: True where its failure does not stop a strict shell.

        Returns:
            How it can end, as a sum of TRUE and FALSE when the script goes
            on, LEFT and FAILED when it exits, RETURNED and REFUSED when it
            returns, and JUMPED when it leaves a round of a loop.
        """
        state = RUNNERS[type(node)](self, node, tested)
        self.last = state & EITHER or self.last
        return state

    def body(self, nodes: tuple, tested: bool) -> int:
        done = 0
        state = TRUE
        for node in nodes:
            with self.outputs.only(not done & SUCCEEDS):
                state = self.run(node, tested)
            done |= state & ~EITHER
            if not state & EITHER:
                break
        return done | state & EITHER

    def settled(self, state: int, tested: bool) -> int:
        if self.scope.strict and not tested and state & FALSE:
            return state & ~FALSE | FAILED
        return state

    def arm(self, run, last: int, ends: list) -> int:
        """
        Args:
            run: Runs the commands of one of several ways to go on.
            last: How the command before them ended.
            ends: Gets the scope in which this way ends, when it goes on.
        """
        self.last = last
        start, self.scope = self.scope, self.scope.copy()
        with self.outputs.only(False):
            state = run()
        if state & EITHER:
            ends.append(self.scope)
        self.scope = start
        return state

    def after(self, ends: list) -> None:
        if ends:
            self.scope = joined(ends)

    def any_of(self, runs: list) -> int:
        """
        Args:
            runs: Each runs one of the commands that a command may stand for.

        Returns:
            The sum of how they can end.
        """
        if len(runs) == 1:
            return runs[0]()
        done = 0
        ends = []
        last = self.last
        for run in runs:
            done |= self.arm(run, last, ends)
        self.after(ends)
        return done

    def aside(self, nodes: tuple, tested: bool, scope: Scope, loops: int) -> int:
        """
        Args:
            nodes: The commands of a subshell, a substitution or a script.
            tested: As in run().
            scope: The scope it starts with.
            loops: How many loops it can leave by `break`, which ends it.

        Returns:
            TRUE, FALSE or both: `exit` ends only this shell, and nothing it
            sets comes back.
        """
        outer = self.scope, self.exits, self.loops, self.saved
        self.scope, self.exits, self.loops = scope, [], loops
        self.saved = None if self.saved is None else {}
        state = self.body(nodes, tested)
        self.scope, self.exits, self.loops, self.saved = outer
        return (TRUE if state & SUCCEEDS else 0) | (FALSE if state & FAILS else 0)

    def chain(self, node: Chain, tested: bool) -> int:
        state = self.run(node.first, True)
        for place, (sign, part) in enumerate(node.rest, start=1):
            wanted = TRUE if sign == "&&" else FALSE
            if state & wanted:
                skipped = state & ~wanted
                ends = [self.scope] if skipped & EITHER else []
                state = skipped | self.arm(partial(self.run, part, tested or place < len(node.rest)), wanted, ends)
                self.after(ends)
        return state

    def readers(self, stages: tuple) -> list:
        """
        Args:
            stages: The stages of a pipe.

        Returns:
            (stage, whether one behind it can run what it prints, whether
            they read all of it, the files of GitHub it gets to) per stage.
        """
        fed, drained, sinks = self.fed, True, self.outputs.sinks
        found = []
        for stage in reversed(stages):
            found.append((stage, fed, drained, sinks))
            words = getattr(stage, "words", ())
            ways = self.scope.called(words)
            fed = fed or any(map(feeds, ways))
            drained = drained and all(program(way) in DRAINS for way in ways)
            sinks = sinks | self.outputs.copied(words, self.scope)
        return found[::-1]

    def pipe(self, node: Pipe, tested: bool) -> int:
        """
        Returns:
            As run(). A stage in front of one that may end early can be cut
            off before it writes.
        """
        tested = tested or node.negated
        first, final = node.stages[0], node.stages[-1]
        if first is final:
            return swapped(self.run(first, tested))
        outer, last = (self.fed, self.piped), self.last
        for stage, fed, drained, sinks in self.readers(node.stages):
            self.served = None if stage is first else stage
            self.fed, self.piped, self.last = fed, outer[1] or stage is not final, last
            with self.outputs.into(sinks), self.outputs.only(drained):
                state = self.aside((stage,), tested, self.scope.copy(), 0)
        self.fed, self.piped = outer
        return swapped(state) if node.negated else self.settled(state, tested)

    def group(self, node: Group, tested: bool) -> int:
        self.filled_in((), node.files)
        with self.outputs.into(self.outputs.opened(node.files, self.scope)):
            if node.apart:
                return self.settled(self.aside(node.body, tested, self.scope.copy(), 0), tested)
            return self.body(node.body, tested)

    def choice(self, node: If, tested: bool) -> int:
        done = 0
        ends = []
        for place, (test, body) in enumerate((*node.branches, ((), node.other))):
            with self.outputs.only(not place):
                state = self.body(test, True)
            done |= state & ~EITHER
            if state & TRUE:
                done |= self.arm(partial(self.body, body, tested), TRUE if test else self.last, ends)
            if not state & FALSE:
                break
            self.last = FALSE
        self.after(ends)
        return done

    def loop(self, node: Loop, tested: bool) -> int:
        """
        Returns:
            As run(): a loop ends as its last round does, and well when it
            has none or is left by `break`. Its rounds are run until one
            changes nothing; the last of ROUNDS starts with every variable
            unknown that those before it assigned.
        """
        self.filled_in(node.values, ())
        self.scope.gather(node.name, node.values)
        entered = any(map(plain, node.values))
        done = 0 if entered else TRUE
        mark = len(self.exits)
        outer, self.changed = self.changed, {node.name}
        self.loops += 1
        for left in reversed(range(ROUNDS)):
            if not left:
                self.scope.doubt(self.changed)
            before = self.scope.copy(), self.last
            done |= self.round(node, tested, entered, mark)
            entered = False
            self.last |= before[1]
            if before == (self.scope, self.last):
                break
        self.changed |= outer
        self.loops -= 1
        self.exits[mark:] = [(levels - 1, scope) for levels, scope in self.exits[mark:] if levels > 1]
        return done | (JUMPED if any(levels < inf for levels, _scope in self.exits[mark:]) else 0)

    def round(self, node: Loop, tested: bool, entered: bool, mark: int) -> int:
        """
        Args:
            node: The loop.
            tested: As in run().
            entered: True when the round takes place for sure.
            mark: How many `exits` there were before the loop.

        Returns:
            As loop(). The scope is then the one for the next round and for
            what follows the loop.
        """
        state = self.body(node.test, True)
        ends = [] if entered else [self.scope]
        done = state & ~EITHER
        if state & TRUE:
            done |= self.arm(partial(self.body, node.body, tested), TRUE if node.test else self.last, ends)
        left = [scope for levels, scope in self.exits[mark:] if levels == 1]
        self.after(ends + left)
        return done & ~JUMPED | (TRUE if left else 0)

    def case(self, node: Case, tested: bool) -> int:
        self.filled_in([node.subject, *(pattern for patterns, _body in node.arms for pattern in patterns)], ())
        subjects = self.scope.text(node.subject)
        last = self.last
        done = 0
        ends = []
        for patterns, body in node.arms:
            pairs = product(subjects, [text for pattern in patterns for text in self.scope.text(pattern)])
            if not all(self.compare.opposed(*pair, True) for pair in pairs):
                done |= self.arm(partial(self.body, body, tested), last, ends)
            if any(plain(pattern) == "*" for pattern in patterns):
                break
        else:
            done |= TRUE
            ends.append(self.scope)
        self.after(ends)
        return done

    def function(self, node: Function, _tested: bool) -> int:
        self.scope.functions[node.name] = (node.body,)
        return TRUE

    def simple(self, node: Simple, tested: bool) -> int:
        """
        Returns:
            As run(). A command that can be read in several ways is run in
            each of them, like the arms of a `case`.
        """
        state = self.filled_in(node.words, node.files)
        declared = tuple(dropwhile(in_front, node.words))
        if declared and plain(declared[0]) in DECLARING:
            return self.declare(plain(declared[0]), declared[1:])
        ways = self.scope.called(node.words)
        self.count += len(ways) + len(self.scope.texts) // NAMES_PER_COMMAND
        if self.count > COMMAND_LIMIT:
            raise Unreadable
        with self.outputs.into(self.outputs.opened(node.files, self.scope)):
            return self.settled(self.any_of([partial(self.command, node, words, tested, state) for words in ways]), tested)

    def filled_in(self, words, files: tuple) -> int:
        """
        Args:
            words: The words of a command.
            files: Its redirections.

        Returns:
            How the last substitution in them ends, TRUE without one.
        """
        state = TRUE
        last = self.last
        for part, certain in substitutions([*words, *(word for _sign, word in files)], True):
            with self.outputs.into(frozenset()), self.outputs.only(certain):
                ended = self.aside(part.inner, True, replace(self.scope.copy(), strict=False), self.loops)
            state, last = (ended, ended) if certain else (ended | state, ended | last)
            self.last = last
        return state

    def ends_here(self, name: str, words: tuple) -> bool:
        """
        Args:
            name: One of DECLARING.
            words: The words behind it.

        Returns:
            Whether what it declares ends with the function it stands in.
            Raises Unreadable for a name that stands for another variable.
        """
        flags = "".join(word for word in map(plain, words) if word and word[0] == "-")
        if "n" in flags:
            raise Unreadable
        return self.saved is not None and name in LOCAL and "g" not in flags

    def assign(self, name: str, texts: tuple) -> None:
        self.changed.add(name)
        self.scope.hold(name, texts)

    def declare(self, name: str, words: tuple) -> int:
        inside = self.ends_here(name, words)
        for word in words:
            given = self.scope.assignment(word)
            variable = plain(word) if given is None else given[0]
            if inside and variable:
                self.saved.setdefault(variable, self.scope.texts.get(variable))
                given = (variable, ("",)) if given is None else given
            if given is not None:
                self.assign(*given)
            if name == "export" and variable:
                self.scope.exported |= {variable}
        return TRUE

    def command(self, node: Simple, words: list, tested: bool, state: int) -> int:
        """
        Args:
            node: The command.
            words: One of the ways to read its words. Without a program in
                them its assignments stay.
            tested: As in run().
            state: How the last substitution in it ended.
        """
        if not words:
            for word in takewhile(assigned, node.words):
                self.assign(*self.scope.assignment(word))
            return state
        start = start_of(words)
        name = program(words)
        if name in self.scope.functions:
            args = tuple(words[start + 1 :])
            return self.any_of([partial(self.call, body, args, tested) for body in self.scope.functions[name]])
        if name in BUILTINS:
            return BUILTINS[name](self, words[start:])
        if name in (SOURCE, "."):
            return self.source(words[start:], tested)
        if name == "eval":
            self.scope.doubt(self.scope.texts)
        return external(self, node, name, words)

    def call(self, nodes: tuple, args: tuple | None, tested: bool) -> int:
        """
        Args:
            nodes: The commands of a function.
            args: The arguments it is given.
            tested: As in run().

        Returns:
            As entered(). What it declares for itself ends with it.
        """
        outer = self.saved, self.loops
        self.saved, self.loops = {}, 0
        state = self.entered(nodes, args, tested)
        for name, texts in self.saved.items():
            self.scope.forget(name)
            self.scope.texts.update({} if texts is None else {name: texts})
        self.saved, self.loops = outer
        return state

    def entered(self, nodes: tuple, args: tuple | None, tested: bool) -> int:
        """
        Args:
            nodes: The commands of a function or of a sourced file.
            args: The arguments it is given.
            tested: As in run().

        Returns:
            As run(). A call of itself adds nothing that is not known yet,
            and one of UNDEFINED nothing at all. A sourced file can leave the
            loop around it.
        """
        if nodes is UNDEFINED or id(nodes) in self.active:
            return EITHER
        self.active.add(id(nodes))
        mark = len(self.exits)
        outer, self.scope.args = self.scope.args, args
        state = self.body(nodes, tested)
        self.after(([self.scope] if state & EITHER else []) + [scope for levels, scope in self.exits[mark:] if levels == inf])
        self.exits[mark:] = [(levels, scope) for levels, scope in self.exits[mark:] if levels < inf]
        self.scope.args = outer
        self.active.discard(id(nodes))
        returned = (TRUE if state & RETURNED else 0) | (FALSE if state & REFUSED else 0)
        return state & ~(RETURNED | REFUSED) | returned

    def source(self, words: list, tested: bool) -> int:
        trees = [self.files.tree(path) for path, _place in self.files.run_by([SOURCE, *words[1:]], False)]
        if len(trees) != 1 or trees[0] is None:
            self.scope.doubt(self.scope.texts)
            return EITHER
        return self.entered(trees[0], tuple(words[2:]) or self.scope.args, tested)


RUNNERS = {
    Simple: Shell.simple,
    Chain: Shell.chain,
    Pipe: Shell.pipe,
    Group: Shell.group,
    If: Shell.choice,
    Loop: Shell.loop,
    Case: Shell.case,
    Function: Shell.function,
}


def ran(files, tree: tuple, scope: Scope, stranger: bool) -> tuple | None:
    """
    Args:
        files: The tracked files of the side.
        tree: The commands of a script.
        scope: What its variables hold when it starts.
        stranger: As in Shell.

    Returns:
        (merges, passes, written): (key, Merge) per merge it can reach, the
        key being the same for the same command in every run; whether it can
        end with success; and per file of GitHub it writes to the texts of
        each name it sets there, ANYTHING among the names when one of them
        cannot be told. None for a script that takes too long to follow.
    """
    shell = Shell(files, scope, stranger)
    try:
        state = shell.body(tree, False)
    except (Unreadable, RecursionError):
        return None
    return shell.merges, bool(state & SUCCEEDS), shell.outputs.result()
