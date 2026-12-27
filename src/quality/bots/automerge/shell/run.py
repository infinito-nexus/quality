import re
from dataclasses import replace
from functools import partial
from itertools import dropwhile, takewhile

from quality.bots.automerge.calls import start_of
from quality.bots.automerge.conditions import Unreadable
from quality.bots.automerge.shell.builtins import BUILTINS, declared
from quality.bots.automerge.shell.compare import Comparisons
from quality.bots.automerge.shell.ends import (
    EITHER,
    FAILED,
    FAILS,
    FALSE,
    SUCCEEDS,
    TRUE,
    joined,
)
from quality.bots.automerge.shell.flow import (
    SOURCE,
    case,
    chain,
    choice,
    entered,
    loop,
    pipe,
    source,
)
from quality.bots.automerge.shell.outputs import Outputs
from quality.bots.automerge.shell.programs import (
    external,
    given,
    note_signals,
    own_name,
    trap,
)
from quality.bots.automerge.shell.scope import (
    Scope,
)
from quality.bots.automerge.shell.signature.arguments import MORE
from quality.bots.automerge.shell.signature.files import lose
from quality.bots.automerge.shell.signature.speech import (
    fails,
    fed,
    given_to,
    heard,
    kept,
    note,
)
from quality.bots.automerge.shell.signature.verdict import heeded
from quality.bots.automerge.shell.syntax.arithmetic import (
    MOVING,
    changed_by,
    reckoned,
)
from quality.bots.automerge.shell.syntax.grammar import (
    Case,
    Chain,
    Function,
    Group,
    If,
    Loop,
    Pipe,
    Simple,
)
from quality.bots.automerge.shell.syntax.parts import plain, substitutions
from quality.bots.automerge.shell.syntax.words import assigned
from quality.bots.automerge.shell.texts import (
    FAILURE,
    STATUS,
    SUCCESS,
    UNSURE,
)

COMMAND_LIMIT = 10000
NAMES_PER_COMMAND = 100
ONLY_INSIDE = "local"
LOCAL = frozenset({ONLY_INSIDE, "declare", "typeset"})
DECLARING = LOCAL | {"export", "readonly"}
IN_FRONT = frozenset({"command", "builtin"})
CHANGES = re.compile("[iluc]")
STATUS_TEXTS = {TRUE: (SUCCESS,), FALSE: (FAILURE,)}


def in_front(word: tuple) -> bool:
    return assigned(word) is not None or plain(word) in IN_FRONT


def doubtful(words: list) -> bool:
    return any(UNSURE in word or MORE in word for word in words)


def flags_of(words: tuple) -> str:
    """
    Args:
        words: The words behind one of DECLARING.

    Returns:
        Its options, one letter each, with the signs between them.
    """
    return "".join(word for word in map(plain, words) if word and word[0] == "-")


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
        self.compare = Comparisons(scope.operator, stranger, scope.unsigned)
        self.outputs = Outputs(bool(scope.unsigned))
        self.merges = []
        self.fed = False
        self.piped = False
        self.captured = False
        self.served = None
        self.exits = []
        self.loops = 0
        self.saved = None
        self.returns = False
        self.ending = None
        self.changed = set()
        self.last = TRUE
        self.count = 0
        self.promised = {}
        self.active = set()
        self.known = {}
        self.trapped = {}
        self.trapping = False
        self.bent = set()
        self.hides = False
        self.killing = False
        self.signalled = ""
        self.again = {}
        self.trail = scope.trail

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
        self.scope.texts.pop(STATUS, None)
        self.last = state & EITHER or self.last
        self.promised = self.promised if type(node) is Simple else {}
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

    def arm(self, run, last: int, ends: list, sure: bool) -> int:
        """
        Args:
            run: Runs the commands of one of several ways to go on.
            last: How the command before them ended.
            ends: Gets the scope in which this way ends, when it goes on.
            sure: True when it is the only way, which counts while the job is
                followed for a commit.
        """
        self.last = last
        start, self.scope = self.scope, self.kept_promise(last)
        with self.outputs.only(sure and bool(self.scope.unsigned)):
            state = run()
        if state & EITHER:
            ends.append(self.scope)
        self.scope = start
        return state

    def kept_promise(self, last: int) -> Scope:
        """
        Args:
            last: How the last command ended.

        Returns:
            A copy of the scope. Behind a good end of a request its answer is
            there for sure.
        """
        scope = self.scope.copy()
        scope.texts.update(self.promised if last == TRUE and self.scope.unsigned else {})
        return scope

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
            done |= self.arm(run, last, ends, False)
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
            sets comes back. One that waits without an end counts as failed,
            because the shell around it may not wait for it.
        """
        outer, writes = (self.scope, self.exits, self.loops, self.saved), dict(scope.writes)
        self.scope, self.exits, self.loops = scope, [], loops
        self.saved = None if self.saved is None else {}
        state = self.body(nodes, tested)
        self.scope, self.exits, self.loops, self.saved = outer
        lose(self.scope, writes)
        return (TRUE if state & SUCCEEDS else 0) | (FALSE if state & FAILS or not state else 0)

    def group(self, node: Group, tested: bool) -> int:
        self.filled_in((), node.files)
        before = given_to(self.scope)
        self.scope = fed(self.scope, heard(node, self.scope))
        with self.outputs.into(self.outputs.opened(node.files, self.scope)):
            if node.apart:
                state = self.settled(self.aside(node.body, tested, self.scope.copy(), 0), tested)
            else:
                state = self.body(node.body, tested)
        self.scope = fed(self.scope, before)
        note(kept(node, [], self.scope), self.scope, False)
        return state

    def function(self, node: Function, _tested: bool) -> int:
        self.scope.functions[node.name] = (node.body,)
        if node.name in self.trapped:
            trap(self, node.body, self.trapped[node.name])
        return TRUE

    def simple(self, node: Simple, tested: bool) -> int:
        """
        Returns:
            As run(). A command that can be read in several ways is run in
            each of them, like the arms of a `case`.
        """
        self.remember()
        state = self.filled_in(node.words, node.files)
        declared = tuple(dropwhile(in_front, node.words))
        if declared and plain(declared[0]) in DECLARING:
            self.promised = {}
            return self.declare(plain(declared[0]), declared[1:])
        ways = self.scope.called(node.words)
        self.spend(len(ways), len(node.words))
        stops, wrote = fails(node, ways, self.scope), kept(node, ways, self.scope)
        with self.outputs.into(self.outputs.opened(node.files, self.scope)), self.trail.at(node, any(map(doubtful, ways))):
            state = self.any_of([partial(self.command, node, words, tested, state) for words in ways])
        promised = note(wrote, self.scope, self.scope.strict and not tested)
        self.promised = promised if any(ways) else {**self.promised, **promised}
        return self.settled(FALSE if stops else state, tested)

    def remember(self) -> None:
        if self.scope.unsigned and self.last in STATUS_TEXTS:
            self.scope.texts.setdefault(STATUS, STATUS_TEXTS[self.last])

    def spend(self, ways: int, words: int) -> None:
        """
        Args:
            ways: How many ways there are to read a command.
            words: How many words it has.

        Raises:
            Unreadable: Past COMMAND_LIMIT for the whole script.
        """
        self.count += ways + (len(self.scope.texts) + len(self.scope.writes) * words) // NAMES_PER_COMMAND
        if self.count > COMMAND_LIMIT:
            raise Unreadable

    def filled_in(self, words, files: tuple) -> int:
        """
        Args:
            words: The words of a command.
            files: Its redirections.

        Returns:
            How the last substitution in them ends, TRUE without one.
        """
        state = TRUE
        last, outer, self.captured = self.last, self.captured, True
        whole = [*words, *(word for _sign, word in files)]
        self.scope.doubt(changed_by(reckoned(whole), self.scope.texts) if self.scope.unsigned else ())
        for part, certain in substitutions(whole, True):
            with self.outputs.into(frozenset()), self.outputs.only(certain):
                ended = self.aside(part.inner, True, replace(self.scope.copy(), strict=False), self.loops)
            state, last = (ended, ended) if certain else (ended | state, ended | last)
            self.last = last
        self.captured = outer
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
        flags = flags_of(words)
        if "n" in flags:
            raise Unreadable
        return self.saved is not None and name in LOCAL and "g" not in flags

    def assign(self, name: str, texts: tuple) -> None:
        self.changed.add(name)
        self.scope.hold(name, texts)
        self.scope.doubt([name] if self.scope.unsigned and name in self.bent | MOVING else [])

    def declare(self, name: str, words: tuple) -> int:
        if name == ONLY_INSIDE and self.scope.unsigned and self.saved is None:
            return FALSE
        inside, flags = self.ends_here(name, words), flags_of(words)
        for word in words:
            self.introduce(name, word, flags, inside)
        return TRUE

    def introduce(self, name: str, word: tuple, flags: str, inside: bool) -> None:
        """
        Args:
            name: One of DECLARING.
            word: One of the words behind it.
            flags: The flags_of() all these words.
            inside: Whether what it declares ends with a function.
        """
        given = declared(self.scope, word)
        variable = plain(word) if given is None else given[0]
        if inside and variable:
            self.saved.setdefault(variable, self.scope.texts.get(variable))
            given = (variable, ("",)) if given is None else given
        self.bend(variable, CHANGES.search(flags) is not None)
        if given is not None:
            self.assign(*given)
        self.bend(variable, name == "readonly" or "r" in flags)
        self.scope.exported |= {variable} if name == "export" and variable else set()

    def bend(self, variable: str | None, changes: bool) -> None:
        """
        Args:
            variable: What a word of a declaration names.
            changes: Whether the variable no longer holds what is assigned to
                it from now on.
        """
        self.bent.update([variable] if changes else [])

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
            self.assigned(node, self.scope.strict and not tested)
            return state
        start = start_of(words)
        name = own_name(words, self.scope)
        if name in self.scope.functions:
            args = tuple(self.scope.listed(node.words, words)[start + 1 :])
            self.lend(node)
            return self.any_of([partial(self.call, body, args, tested) for body in self.scope.functions[name]])
        reckoned = self.compare.numbers(words[0], self.scope)
        if reckoned:
            return reckoned
        if name in BUILTINS:
            return BUILTINS[name](self, (self.scope.listed(node.words, words) if name == "set" else words)[start:])
        if name in (SOURCE, "."):
            self.lend(node)
            return source(self, self.scope.listed(node.words, words)[start:], tested)
        if name == "eval":
            self.scope.doubt(self.scope.texts)
        return external(self, node, words)

    def lend(self, node: Simple) -> None:
        """
        Args:
            node: A command that calls a function or a sourced file. The
                variables set in front of it may stay set behind it.
        """
        for variable, texts in given(node, self.scope).items() if self.scope.unsigned else ():
            self.changed.add(variable)
            self.scope.either(variable, texts)

    def assigned(self, node: Simple, ends: bool) -> None:
        """
        Args:
            node: A command that only assigns.
            ends: True when its failure ends the script. It has the status of
                the last substitution in it, so each of several can fail
                unseen.
        """
        self.promised = {}
        alone = len(substitutions(node.words, True)) == 1
        for word in takewhile(assigned, node.words):
            name, texts = self.scope.assignment(word)
            self.assign(name, heeded(texts) if alone and ends else texts)
            self.promised.update({name: heeded(texts)} if alone and name not in self.bent | MOVING else {})

    def call(self, nodes: tuple, args: tuple | None, tested: bool) -> int:
        """
        Args:
            nodes: The commands of a function.
            args: The arguments it is given.
            tested: As in run().

        Returns:
            As flow.entered() tells. What it declares for itself ends with
            it.
        """
        outer, bent = (self.saved, self.loops), set(self.bent)
        self.saved, self.loops = {}, 0
        state = entered(self, nodes, args, tested)
        for name, texts in self.saved.items():
            self.scope.forget(name)
            self.scope.texts.update({} if texts is None else {name: texts})
        self.bent -= self.saved.keys() - bent
        self.saved, self.loops = outer
        return state


RUNNERS = {
    Simple: Shell.simple,
    Chain: chain,
    Pipe: pipe,
    Group: Shell.group,
    If: choice,
    Loop: loop,
    Case: case,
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
        cannot be told. None for a script that takes too long to follow, or
        with a `trap` that can end a failed check well.
    """
    shell = Shell(files, scope, stranger)
    try:
        state = shell.body(tree, False)
    except (Unreadable, RecursionError):
        return None
    note_signals(shell)
    return None if shell.hides else (shell.merges, bool(state & SUCCEEDS), shell.outputs.closed() if scope.unsigned else shell.outputs.result())
