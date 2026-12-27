import posixpath
import re
from dataclasses import dataclass, field, replace
from functools import reduce

from quality.bots.automerge.calls import MERGING_ACTION, UNREAD, script_merges
from quality.bots.automerge.conditions import (
    NOTHING,
    due,
    may_hold,
    normal,
    survives,
)
from quality.bots.automerge.files import Files
from quality.bots.automerge.shell.outputs import (
    perhaps_written,
    unread_writes,
    without_rest,
)
from quality.bots.automerge.shell.programs import split_by
from quality.bots.automerge.shell.run import ran
from quality.bots.automerge.shell.scope import Scope
from quality.bots.automerge.shell.signature.results import handed_over, known
from quality.bots.automerge.shell.signature.trail import Trail
from quality.bots.automerge.shell.signature.verdict import (
    refused,
)
from quality.bots.automerge.shell.texts import (
    ANYTHING,
    ENV_FILE,
    FOREIGN,
    OUTPUT_FILE,
    REST,
)
from quality.embedded.workflow import (
    POSIX_SHELLS,
    mapping_items,
    mapping_value,
    scalar,
    sequence_items,
    step_shell,
)

LOCAL = "./"
SCRIPT_ACTION = "actions/github-script@"
CHANGING = re.compile(r"(?<![.\w])(?:env|job|hashfiles|steps(?!\.[\w-]))\b")
STEP_NAMED = re.compile(r"(?<![.\w])steps\.([\w-]+)")
OWN_CONTEXT = re.compile(r"(?:steps|inputs)\.")
ENTRIES = ("main", "post", "entrypoint", "post-entrypoint")
CODE_INPUT = re.compile(r"command|script|args|\brun\b|\bcmd\b", re.IGNORECASE)
CUSTOM_SHELL, ANY_SHELL = "{0}", "${{"
STOPPING = re.compile(r"(?:/(?:usr/)?bin/)?(?:ba|da)?sh(?: --noprofile| --norc| -[ux]+)* -[ux]*e(?:[ux]*o pipefail|[ux]*)(?: --noprofile| --norc| -[ux]+| -o pipefail)* \{0\}")
OFF = ("", "false")
OLD_WAY = "ACTIONS_ALLOW_UNSECURE_COMMANDS"
STARTING = re.compile(r"\bexec|\bspawn|child_process")
GITHUBS_OWN = "actions/"
UNKNOWN = {ANYTHING: [""]}
OUTPUT_LIMIT = 1000


@dataclass(frozen=True)
class Outcome:
    """
    Args:
        merges: (key, Merge) per merge the step can reach, the key being the
            same whoever set the label.
        passes: True when the step can succeed.
        written: What it writes to the files of GitHub, as run.ran() tells.
        due: True when it surely runs while the job still goes well.
        fails: True when it cannot end well, also with `continue-on-error`.
        traps: What each `trap` in it runs that can end a failed check well.
        closed: True when each output it does not write is empty for sure.
        unread: True for a script that nobody can follow.
        bare: Its Outcome without these traps, None without any.
        trail: What its commands start on the way to a merge.
    """

    merges: list
    passes: bool
    written: dict
    due: bool = False
    fails: bool = False
    traps: frozenset = frozenset()
    closed: bool = False
    unread: bool = False
    bare: "Outcome | None" = None
    trail: Trail = field(default_factory=Trail)


NOT_RUN = Outcome([], True, {}, closed=True)


def text_at(node, key: str) -> str:
    return scalar(mapping_value(node, key)) or ""


def values_at(node, key: str) -> dict:
    return {name: scalar(value) or "" for name, value in mapping_items(mapping_value(node, key))}


def given_at(node, key: str, scope: Scope) -> dict:
    """
    Args:
        node: A workflow, a job or a step.
        key: `env` or `with`.
        scope: The scope the values are for.

    Returns:
        The values there, as handed_over() while the job is followed for a
        commit.
    """
    if not scope.unsigned:
        return values_at(node, key)
    return {name: handed_over(value) for name, value in mapping_items(mapping_value(node, key))}


def code_of(step) -> str:
    """
    Returns:
        The shell code a step runs: its `run:`, or what it gives an action
        such as a retry to run.
    """
    given = [text for name, text in values_at(step, "with").items() if CODE_INPUT.search(name)]
    return "\n".join([text_at(step, "run"), *given])


def lasts(condition: str, steps: list) -> bool:
    """
    Args:
        condition: The normal() text of a step's `if:`.
        steps: That step and those behind it, up to one with the same `if:`.

    Returns:
        Whether it gives the same result there, because it reads neither
        what a step can change nor what these steps put out.
    """
    text = condition.lower()
    ids = {text_at(step, "id").lower() for step in steps}
    return CHANGING.search(text) is None and ids.isdisjoint(STEP_NAMED.findall(text))


def surely(steps: list, outcomes: list, before: int, place: int) -> bool:
    """
    Args:
        steps: The nodes of the steps of a job or an action.
        outcomes: Their Outcomes, at least up to the first place.
        before: The place of one of them.
        place: The place of a later one.

    Returns:
        Whether the first ran to a good end whenever the later one runs.
    """
    condition = text_at(steps[place], "if")
    guard = normal(text_at(steps[before], "if"))
    if survives(condition) or text_at(steps[before], "continue-on-error") not in OFF:
        return False
    return not guard or outcomes[before].due or (guard == normal(condition) and lasts(guard, steps[before:place]))


def blocked(steps: list, outcomes: list, place: int) -> bool:
    """
    Args:
        steps: As in surely().
        outcomes: Their Outcomes.
        place: The place of one of them.

    Returns:
        Whether it never runs, because it needs the good end of a step that
        cannot have one.
    """
    return any(not outcomes[before].passes and surely(steps, outcomes, before, place) for before in range(place))


def may_end_well(steps: list, outcomes: list) -> bool:
    """
    Args:
        steps: The nodes of the steps of an action.
        outcomes: Their Outcomes.

    Returns:
        Whether no step that surely runs fails.
    """
    return all(outcome.passes or (text_at(step, "if") and not outcome.due) for step, outcome in zip(steps, outcomes, strict=True))


def written_by(steps: list, outcomes: list, place: int) -> list:
    """
    Args:
        steps: As in surely().
        outcomes: The Outcomes of the ones before the place.
        place: The place of a later step.

    Returns:
        (`id`, what it writes) per step before it that writes something, as
        the later one finds it. Of several in a row that only run a program
        nobody follows the last one tells the same as all.
    """
    writing = [(before, outcome.written) for before, outcome in enumerate(outcomes) if outcome.written]
    behind = [written for _before, written in [*writing, (0, {})][1:]]
    writing = [pair for pair, after in zip(writing, behind, strict=True) if not pair[1].keys() == after.keys() == {FOREIGN}]
    return [
        (text_at(steps[before], "id"), written if surely(steps, outcomes, before, place) else perhaps_written(written)) for before, written in writing
    ]


def with_inputs(step, root, scope: Scope) -> Scope:
    """
    Args:
        step: A step that uses a local action.
        root: The root node of the action.
        scope: What the variables of the step hold.

    Returns:
        The scope the action runs in, its inputs filled from the step's
        `with:` or else from their defaults, and its steps told apart from
        those of any other use.
    """
    defaults = {name: text_at(options, "default") for name, options in mapping_items(mapping_value(root, "inputs"))}
    if scope.unsigned:
        defaults = {name: handed_over(mapping_value(options, "default")) for name, options in mapping_items(mapping_value(root, "inputs"))}
    inputs = {**defaults, **given_at(step, "with", scope)}
    given = {f"inputs.{name}".lower(): scope.filled(value) for name, value in inputs.items()}
    outer = {path: texts for path, texts in scope.contexts.items() if not scope.unsigned or OWN_CONTEXT.match(path) is None}
    return replace(scope, contexts={**outer, **given}, action=f"{scope.action}:{step.start_mark.index}")


def rests_of(steps: list, outcomes: list) -> dict:
    """
    Args:
        steps: The nodes of some steps.
        outcomes: Their Outcomes.

    Returns:
        The contexts that tell which of them write no other output than
        those they name.
    """
    return {f"steps.{text_at(step, 'id').lower()}.outputs.{REST}": ("",) for step, outcome in zip(steps, outcomes, strict=True) if outcome.closed}


def variables_of(writes: list) -> dict:
    """
    Args:
        writes: The `written` of the steps of an action.

    Returns:
        What they together write to the environment of the steps behind the
        action.
    """
    found = {}
    for written in writes:
        for name, texts in (written[ENV_FILE] if ENV_FILE in written else {}).items():
            found.setdefault(name, []).extend(texts[:1] if name == ANYTHING else texts)
    foreign = {FOREIGN: UNKNOWN for written in writes if FOREIGN in written}
    return {ENV_FILE: found, **foreign} if found else foreign


def answers_of(root, scope: Scope) -> dict:
    """
    Args:
        root: The root node of a local action.
        scope: The scope behind its last step.

    Returns:
        What it puts out, in the form of run.ran(), as far as that is not
        `true` for a commit that is not verified. What else it puts out has no
        name but its own, and while no commit is followed nothing has one.
    """
    if not scope.unsigned:
        return {}
    held = {name: list(scope.filled(text_at(options, "value"))) for name, options in mapping_items(mapping_value(root, "outputs"))}
    return {name: texts for name, texts in held.items() if all(len(text) <= OUTPUT_LIMIT and refused(text, scope.unsigned) for text in texts)}


def bad_results(step, outcome: Outcome) -> dict:
    """
    Args:
        step: The node of a step.
        outcome: Its Outcome, followed for a commit that is not verified.

    Returns:
        The path of its outcome and its conclusion, when they cannot be
        `success`, to whether they are `failure` as soon as every step before
        it ended well.
    """
    start, sure = f"steps.{text_at(step, 'id').lower()}.", outcome.due or not text_at(step, "if")
    return {start + kind: sure for kind, bad in (("outcome", outcome.fails), ("conclusion", not outcome.passes)) if bad}


def stays_out(condition: str, scopes: tuple, results: dict) -> bool:
    """
    Args:
        condition: As in known().
        scopes: As in known().
        results: As in known().

    Returns:
        Whether the step surely does not run, by what GitHub answered.
    """
    facts = known(condition, scopes, results, not survives(condition))
    return facts != NOTHING and not may_hold(condition, facts)


class Behind:
    def __init__(self, steps: list, scope: Scope):
        """
        Args:
            steps: As in surely().
            scope: What their variables hold in front of the first.
        """
        self.steps = steps
        self.first = scope
        self.carried = scope
        self.count = 0

    def scope(self, outcomes: list, place: int) -> Scope:
        """
        Args:
            outcomes: The Outcomes of the steps before the place.
            place: The place of a step.

        Returns:
            What the variables hold in front of it. A step without an `if:`
            finds what the one before it found, and what the steps between
            the two wrote.
        """
        if text_at(self.steps[place], "if"):
            return reduce(lambda held, given: held.after(*given), written_by(self.steps, outcomes, place), self.first)
        fresh = [(before, outcome.written) for before, outcome in enumerate(outcomes[self.count :], start=self.count) if outcome.written]
        for before, written in fresh:
            sure = surely(self.steps, outcomes, before, place)
            self.carried = self.carried.after(text_at(self.steps[before], "id"), written if sure else perhaps_written(written))
        self.count = place
        return self.carried


class Steps:
    def __init__(self, files: Files, shells: tuple, stranger: bool):
        """
        Args:
            files: The tracked files of the side.
            shells: The default_shell() of the job and of its workflow.
            stranger: True to run them as if anybody but the operator had set
                the label.
        """
        self.files = files
        self.shells = shells
        self.stranger = stranger

    def outcomes(self, steps: list, scope: Scope, actions: tuple) -> list:
        """
        Args:
            steps: The nodes of the steps, in order.
            scope: What their variables hold.
            actions: The folders of the local actions they stand in.

        Returns:
            One Outcome per step.
        """
        found, results, rests, behind = [], {}, {}, Behind(steps, scope)
        for place, step in enumerate(steps):
            reached = behind.scope(found, place)
            reached = replace(reached, contexts={**reached.contexts, **rests}) if rests else reached
            inside = replace(reached.inside(given_at(step, "env", scope)), hiding=None if scope.hiding is None else set(), trail=Trail())
            condition = text_at(step, "if")
            facts = known(condition, (reached, inside), results, True)
            outcome = NOT_RUN if stays_out(condition, (reached, inside), results) else self.outcome(step, inside, actions)
            found.append(replace(self.judged(step, outcome, inside, actions), due=bool(scope.unsigned) and due(condition, facts)))
            if scope.hiding is not None:
                scope.hiding.update(found[-1].traps)
            results.update(bad_results(step, found[-1]))
            rests.update(rests_of([step], found[-1:]) if text_at(step, "id") else {})
        return found

    def judged(self, step, outcome: Outcome, scope: Scope, actions: tuple) -> Outcome:
        """
        Args:
            step: The node of a step.
            outcome: What it does by itself.
            scope: The scope it ran in.
            actions: As in outcomes().

        Returns:
            The Outcome with what the job makes of it, and with what the step
            does without its traps.
        """
        traps = frozenset(scope.hiding if scope.hiding else ())
        bare = self.outcome(step, replace(scope, hiding=None, trail=Trail()), actions) if traps else None
        written = {**outcome.written, FOREIGN: UNKNOWN} if scope.unsigned and OLD_WAY in scope.texts else outcome.written
        passes = outcome.passes or text_at(step, "continue-on-error") not in OFF
        return replace(outcome, written=written, passes=passes, fails=not outcome.passes, traps=traps, bare=bare)

    def outcome(self, step, scope: Scope, actions: tuple) -> Outcome:
        uses = text_at(step, "uses")
        if uses.startswith(LOCAL):
            return self.action(step, scope, actions)
        if MERGING_ACTION.search(uses):
            return Outcome([(uses, UNREAD)], True, {})
        if uses.startswith(SCRIPT_ACTION):
            return self.javascript(*scope.numbered(text_at(mapping_value(step, "with"), "script")))
        outcome = self.script(step, scope)
        foreign = {} if uses.startswith(GITHUBS_OWN) or not scope.unsigned else {FOREIGN: UNKNOWN}
        return replace(outcome, passes=True, written={**perhaps_written(outcome.written), **foreign}, closed=False) if uses else outcome

    def javascript(self, code: str, scope: Scope) -> Outcome:
        paths = self.files.required(code)
        merges = [*enumerate(script_merges(code, scope)), *(found for path in paths for found in self.files.merges(path, scope))]
        writes = [unread_writes(code), *map(self.files.writes, paths)]
        foreign = {FOREIGN: UNKNOWN} if scope.unsigned and STARTING.search(code) else {}
        return Outcome(merges, True, {name: names for written in [*writes, foreign] for name, names in written.items()})

    def script(self, step, scope: Scope) -> Outcome:
        code, inside = scope.numbered(code_of(step))
        shell = step_shell(step, self.shells)
        tree = self.files.commands(code) if shell in POSIX_SHELLS and not split_by(shell, code, scope) else None
        found = None if tree is None else ran(self.files, tree, replace(inside, strict=self.strict(step, scope)), self.stranger)
        if found is not None:
            reached, passes, written = found
            closed = OUTPUT_FILE in written and REST in written[OUTPUT_FILE]
            scope.trail.read.update([code] if reached else [])
            return Outcome(reached, passes, without_rest(written), closed=closed, trail=scope.trail)
        merges = [(code, UNREAD)] if self.files.names_merge(code) else []
        foreign = {FOREIGN: UNKNOWN} if scope.unsigned else {}
        return Outcome(merges, True, {**unread_writes(code), **foreign}, unread=shell in POSIX_SHELLS, trail=Trail(unread={code}))

    def strict(self, step, scope: Scope) -> bool:
        """
        Returns:
            Whether a failure ends the script of the step, which a shell of
            its own does with `-e` and one that nobody can tell or that an
            action starts may not do. These are read only while the job is
            followed for a commit.
        """
        shells = [shell for shell in (text_at(step, "shell"), *self.shells) if shell]
        if not scope.unsigned:
            return not shells or CUSTOM_SHELL not in shells[0]
        shell = shells[0] if shells else ""
        plain = ANY_SHELL not in shell and not text_at(step, "uses")
        return plain and (CUSTOM_SHELL not in shell or STOPPING.fullmatch(shell) is not None)

    def programs(self, folder: str, runs, scope: Scope) -> list:
        """
        Args:
            folder: The folder of a local action.
            runs: The `runs:` node of its file.
            scope: The scope the action runs in.

        Returns:
            One Outcome per tracked program that it starts without a step,
            and one for an action without steps, whose program nobody
            follows.
        """
        unknown = [Outcome([], True, {FOREIGN: UNKNOWN})] if scope.unsigned and mapping_value(runs, "steps") is None else []
        names = [text_at(runs, key) for key in ENTRIES if text_at(runs, key)]
        paths = [path for name in names for path in self.files.matching(LOCAL + posixpath.normpath(posixpath.join(folder, name)))]
        return unknown + [Outcome(self.files.merges(path, scope), True, self.files.writes(path)) for path in paths]

    def action(self, step, scope: Scope, actions: tuple) -> Outcome:
        """
        Args:
            step: A step that uses a local action.
            scope: What its variables hold.
            actions: The folders of the local actions it stands in.

        Returns:
            The Outcome of all the action runs.
        """
        folder = posixpath.normpath(text_at(step, "uses"))
        root = None if folder in actions else self.files.action(folder)
        runs = mapping_value(root, "runs")
        inside = with_inputs(step, root, scope)
        steps = sequence_items(mapping_value(runs, "steps"))
        outcomes = self.outcomes(steps, inside, (*actions, folder))
        programs = self.programs(folder, runs, inside)
        reached = [outcome for place, outcome in enumerate(outcomes) if not blocked(steps, outcomes, place)]
        merges = [found for outcome in reached + programs for found in outcome.merges]
        writes = written_by([*steps, None], outcomes, len(steps))
        written = variables_of([*(given for _id, given in writes), *(outcome.written for outcome in programs)])
        behind = reduce(lambda held, given: held.after(*given), writes, inside)
        behind = replace(behind, contexts={**behind.contexts, **rests_of(steps, outcomes)})
        answers = answers_of(root, behind)
        trail = Trail.together([outcome.trail for outcome in reached])
        return Outcome(merges, may_end_well(steps, outcomes), {**written, OUTPUT_FILE: answers} if answers else written, trail=trail)
