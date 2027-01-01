import posixpath
import re
from dataclasses import replace
from functools import reduce

from quality.bots.automerge.calls import (
    MERGE_TEXT,
    MERGING_ACTION,
    UNREAD,
    script_merges,
)
from quality.bots.automerge.conditions import (
    NOTHING,
    due,
    may_hold,
    survives,
)
from quality.bots.automerge.files import Files
from quality.bots.automerge.jobs.order import (
    NOT_RUN,
    OFF,
    Behind,
    Outcome,
    blocked,
    lost,
    may_end_well,
    remains,
    text_at,
    values_at,
    written_by,
)
from quality.bots.automerge.shell.commands.programs import split_by
from quality.bots.automerge.shell.outputs import (
    perhaps_written,
    unread_writes,
    without_rest,
)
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
    sequence_items,
    step_shell,
)

LOCAL = "./"
SCRIPT_ACTION = "actions/github-script@"
OWN_CONTEXT = re.compile(r"(?:steps|inputs)\.")
ENTRIES = ("main", "post", "entrypoint", "post-entrypoint")
CODE_INPUT = re.compile(r"command|script|args|\brun\b|\bcmd\b", re.IGNORECASE)
CUSTOM_SHELL, ANY_SHELL = "{0}", "${{"
OPTIONS_BESIDE = r"(?: --noprofile| --norc| --login| -[lux]+| -o pipefail)*"
STOPPING = re.compile(rf"(?:/(?:usr/)?bin/)?(?:ba|da)?sh{OPTIONS_BESIDE} -[lux]*e(?:[lux]*o pipefail|[lux]*){OPTIONS_BESIDE} \{{0\}}")
FOLLOWED = "(?:errexit|nounset|pipefail|verbose|xtrace)"
RUNNING = re.compile(rf"(?:\S*/)?(?:ba|da)?sh(?: (?:[-+][aefhlpuvxET]+(?:o {FOLLOWED})?|[-+]o {FOLLOWED}|[-+]O inherit_errexit|--(?:noprofile|norc|login|verbose)))* \{{0\}}(?: .*)?")
OLD_WAY = "ACTIONS_ALLOW_UNSECURE_COMMANDS"
STARTING = re.compile(r"\bexec|\bspawn|child_process")
GITHUBS_OWN = "actions/"
UNKNOWN = {ANYTHING: [""]}
OUTPUT_LIMIT = 1000

INNER_LIMIT = 1000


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
    pinned = scope.pinned | values_at(step, "env").keys()
    return replace(scope, contexts={**outer, **given}, action=f"{scope.action}:{step.start_mark.index}", pinned=pinned)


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
        self.inner = 0
        self.merging = {}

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
            found.append(replace(self.judged(step, outcome, inside), due=bool(scope.unsigned) and due(condition, facts)))
            if scope.hiding is not None:
                scope.hiding.update(found[-1].traps)
            results.update(bad_results(step, found[-1]))
            rests.update(rests_of([step], found[-1:]) if text_at(step, "id") else {})
        return found

    def judged(self, step, outcome: Outcome, scope: Scope) -> Outcome:
        """
        Args:
            step: The node of a step.
            outcome: What it does by itself.
            scope: The scope it ran in.

        Returns:
            The Outcome with what the job makes of it.
        """
        traps = frozenset(scope.hiding if scope.hiding else ())
        foreign = {FOREIGN: UNKNOWN} if scope.unsigned and OLD_WAY in scope.texts else {}
        written, left = {**outcome.written, **foreign}, None if outcome.left is None else {**outcome.left, **foreign}
        passes = outcome.passes or text_at(step, "continue-on-error") not in OFF
        return replace(outcome, written=written, left=left, passes=passes, fails=not outcome.passes, traps=traps)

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
        return replace(outcome, passes=True, written={**perhaps_written(outcome.written), **foreign}, left=None, closed=False) if uses else outcome

    def javascript(self, code: str, scope: Scope) -> Outcome:
        paths = self.files.required(code)
        merges = [*enumerate(script_merges(code, scope)), *(found for path in paths for found in self.files.merges(path, scope))]
        writes = [unread_writes(code), *map(self.files.writes, paths)]
        foreign = {FOREIGN: UNKNOWN} if scope.unsigned and STARTING.search(code) else {}
        return Outcome(merges, True, {name: names for written in [*writes, foreign] for name, names in written.items()})

    def script(self, step, scope: Scope) -> Outcome:
        code, inside = scope.numbered(code_of(step))
        shell = step_shell(step, self.shells)
        followed = shell in POSIX_SHELLS and not split_by(shell, code, scope) and self.starts_script(step, scope)
        tree = self.files.commands(code) if followed else None
        found = None if tree is None else ran(self.files, tree, replace(inside, strict=self.strict(step, scope)), self.stranger)
        if found is not None:
            reached, passes, written, left = found
            closed = OUTPUT_FILE in written and REST in written[OUTPUT_FILE]
            scope.trail.read.update([code] if reached else [])
            return Outcome(reached, passes, without_rest(written), closed=closed, trail=scope.trail, left=without_rest(left))
        return replace(self.unread(code, (), bool(scope.unsigned)), unread=shell in POSIX_SHELLS)

    def unread(self, code: str, paths, foreign: bool) -> Outcome:
        """
        Args:
            code: The code of a step, or the action it uses.
            paths: The files it runs besides that nobody follows either.
            foreign: True while the job is followed for a commit.

        Returns:
            The Outcome of a step that nobody can follow.
        """
        merges = [(code, UNREAD)] if self.files.names_merge(code) else []
        writes = unread_writes("\n".join([code, *map(self.files.text, sorted(paths))]))
        return Outcome(merges, True, {**writes, **({FOREIGN: UNKNOWN} if foreign else {})}, unread=True, trail=Trail(unread={code}))

    def shell_of(self, step) -> str:
        """
        Returns:
            The whole text of the shell that runs a step, empty for the one
            of the runner.
        """
        return next(filter(None, (text_at(step, "shell"), *self.shells)), "")

    def starts_script(self, step, scope: Scope) -> bool:
        """
        Returns:
            Whether the shell of a step runs its script and no other. One in
            words of its own may only check it, or take another file for it,
            which is read only while the job is followed for a commit.
        """
        shell = self.shell_of(step)
        return not scope.unsigned or CUSTOM_SHELL not in shell or ANY_SHELL in shell or RUNNING.fullmatch(shell) is not None

    def strict(self, step, scope: Scope) -> bool:
        """
        Returns:
            Whether a failure ends the script of the step, which a shell of
            its own does with `-e` and one that nobody can tell or that an
            action starts may not do. These are read only while the job is
            followed for a commit.
        """
        shell = self.shell_of(step)
        if not scope.unsigned:
            return CUSTOM_SHELL not in shell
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
            The Outcome of all the action runs, or of one that nobody can
            follow once the actions of the job ran INNER_LIMIT steps.
        """
        folder = posixpath.normpath(text_at(step, "uses"))
        root = None if folder in actions else self.files.action(folder)
        self.inner += len(sequence_items(mapping_value(mapping_value(root, "runs"), "steps")))
        if self.inner > INNER_LIMIT:
            return self.crowded(step, folder, scope)
        return self.composite(root, with_inputs(step, root, scope), (*actions, folder))

    def crowded(self, step, folder: str, scope: Scope) -> Outcome:
        """
        Args:
            step: As in action(), behind the last one that is followed.
            folder: The folder of its action.
            scope: As in action().

        Returns:
            Its Outcome, with a merge when anything it can lead to has a
            word for one or a script it is given makes one.
        """
        name = f"{LOCAL}{folder}"
        if folder not in self.merging:
            self.merging[folder] = self.hides_merge(step, scope)
        reached = self.files.reached(name)
        found = self.unread(name, reached, bool(scope.unsigned))
        given = any(map(MERGE_TEXT.search, values_at(step, "with").values()))
        merges = given or self.merging[folder] or any(map(self.files.hints_at_merge, reached))
        return replace(found, merges=[(name, UNREAD)] if merges else found.merges)

    def hides_merge(self, step, scope: Scope) -> bool:
        """
        Args:
            step: A step that uses a local action.
            scope: As in action().

        Returns:
            Whether an action merges that it uses, or a program one of its
            local actions starts.
        """
        used = {text_at(inner, "uses") for inner in self.files.steps_of(step)}
        folders = [posixpath.normpath(name) for name in sorted(used) if name.startswith(LOCAL)]
        programs = [program for folder in folders for program in self.programs(folder, mapping_value(self.files.action(folder), "runs"), scope)]
        return any(map(MERGING_ACTION.search, used)) or any(program.merges for program in programs)

    def composite(self, root, inside: Scope, actions: tuple) -> Outcome:
        """
        Args:
            root: The root node of a local action, None without one.
            inside: The scope it runs in.
            actions: As in outcomes(), its own folder last.

        Returns:
            As action().
        """
        runs = mapping_value(root, "runs")
        steps = sequence_items(mapping_value(runs, "steps"))
        outcomes = self.outcomes(steps, inside, actions)
        programs = self.programs(actions[-1], runs, inside)
        reached = [outcome for place, outcome in enumerate(outcomes) if not blocked(steps, outcomes, place)]
        merges = [found for outcome in reached + programs for found in outcome.merges]
        rests = rests_of(steps, outcomes)

        def put_out(writes: list) -> dict:
            written = variables_of([*(given for _id, given in writes), *(outcome.written for outcome in programs)])
            behind = reduce(lambda held, given: held.after(*given), writes, inside)
            answers = answers_of(root, replace(behind, contexts={**behind.contexts, **rests}))
            return {**written, OUTPUT_FILE: answers} if answers else written

        written = put_out(written_by([*steps, None], outcomes, len(steps)))
        stopped = [(text_at(step, "id"), remains(step, outcome, True)) for step, outcome in zip(steps, outcomes, strict=True) if outcome.written]
        left = put_out(stopped) if any(outcome.left is not None for outcome in outcomes) else None
        trail = Trail.together([outcome.trail for outcome in reached])
        return Outcome(merges, may_end_well(steps, outcomes), written, unread=any(map(lost, reached)), trail=trail, left=left)
