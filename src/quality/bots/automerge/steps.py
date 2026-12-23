import posixpath
import re
from dataclasses import dataclass, replace
from functools import reduce

from quality.bots.automerge.calls import MERGING_ACTION, UNREAD, script_merges
from quality.bots.automerge.conditions import NOTHING, inner, may_hold
from quality.bots.automerge.files import Files
from quality.bots.automerge.shell.outputs import perhaps_written, unread_writes
from quality.bots.automerge.shell.run import ran
from quality.bots.automerge.shell.scope import ENV_FILE, Scope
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
STATUS = re.compile(r"\b(?:success|always|failure|cancelled)\s*\(", re.IGNORECASE)
SUCCESS = re.compile(r"\bsuccess\s*\(\s*\)", re.IGNORECASE)
CHANGING = re.compile(r"(?<![.\w])(?:env|job|hashfiles|steps(?!\.[\w-]))\b")
STEP_NAMED = re.compile(r"(?<![.\w])steps\.([\w-]+)")
ENTRIES = ("main", "post", "entrypoint", "post-entrypoint")
CODE_INPUT = re.compile(r"command|script|args|\brun\b|\bcmd\b", re.IGNORECASE)
CUSTOM_SHELL = "{0}"
OFF = ("", "false")


@dataclass(frozen=True)
class Outcome:
    """
    Args:
        merges: (key, Merge) per merge the step can reach, the key being the
            same whoever set the label.
        passes: True when the step can succeed.
        written: What it writes to the files of GitHub, as run.ran() tells.
    """

    merges: list
    passes: bool
    written: dict


def text_at(node, key: str) -> str:
    return scalar(mapping_value(node, key)) or ""


def values_at(node, key: str) -> dict:
    return {name: scalar(value) or "" for name, value in mapping_items(mapping_value(node, key))}


def code_of(step) -> str:
    """
    Returns:
        The shell code a step runs: its `run:`, or what it gives an action
        such as a retry to run.
    """
    given = [text for name, text in values_at(step, "with").items() if CODE_INPUT.search(name)]
    return "\n".join([text_at(step, "run"), *given])


def normal(condition: str) -> str:
    body = inner(condition)
    return " ".join((condition if body is None else body).split())


def survives(condition: str) -> bool:
    """
    Args:
        condition: The text of a step's `if:`, empty without one.

    Returns:
        Whether the step can run after an earlier one failed, which only a
        status function in its condition allows.
    """
    return STATUS.search(condition) is not None and may_hold(SUCCESS.sub("false", condition), NOTHING)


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


def surely(steps: list, before: int, place: int) -> bool:
    """
    Args:
        steps: The nodes of the steps of a job or an action.
        before: The place of one of them.
        place: The place of a later one.

    Returns:
        Whether the first ran to a good end whenever the later one runs.
    """
    condition = text_at(steps[place], "if")
    guard = normal(text_at(steps[before], "if"))
    if survives(condition) or text_at(steps[before], "continue-on-error") not in OFF:
        return False
    return not guard or (guard == normal(condition) and lasts(guard, steps[before:place]))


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
    return any(not outcomes[before].passes and surely(steps, before, place) for before in range(place))


def written_by(steps: list, outcomes: list, place: int) -> list:
    """
    Args:
        steps: As in surely().
        outcomes: The Outcomes of the ones before the place.
        place: The place of a later step.

    Returns:
        (`id`, what it writes) per step before it that writes something, as
        the later one finds it.
    """
    writing = [(before, outcome.written) for before, outcome in enumerate(outcomes) if outcome.written]
    return [
        (text_at(steps[before], "id"), written if surely(steps, before, place) else perhaps_written(written)) for before, written in writing
    ]


def with_inputs(step, root, scope: Scope) -> Scope:
    """
    Args:
        step: A step that uses a local action.
        root: The root node of the action.
        scope: What the variables of the step hold.

    Returns:
        The scope the action runs in, its inputs filled from the step's
        `with:` or else from their defaults.
    """
    defaults = {name: text_at(options, "default") for name, options in mapping_items(mapping_value(root, "inputs"))}
    inputs = {**defaults, **values_at(step, "with")}
    given = {f"inputs.{name}".lower(): scope.filled(value) for name, value in inputs.items()}
    return replace(scope, contexts={**scope.contexts, **given})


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
            found.setdefault(name, []).extend(texts)
    return {ENV_FILE: found} if found else {}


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
        found = []
        for place, step in enumerate(steps):
            reached = reduce(lambda held, given: held.after(*given), written_by(steps, found, place), scope)
            outcome = self.outcome(step, reached.inside(values_at(step, "env")), actions)
            passes = outcome.passes or text_at(step, "continue-on-error") not in OFF
            found.append(replace(outcome, passes=passes))
        return found

    def outcome(self, step, scope: Scope, actions: tuple) -> Outcome:
        uses = text_at(step, "uses")
        if uses.startswith(LOCAL):
            return self.action(step, scope, actions)
        if MERGING_ACTION.search(uses):
            return Outcome([(uses, UNREAD)], True, {})
        if uses.startswith(SCRIPT_ACTION):
            return self.javascript(*scope.numbered(text_at(mapping_value(step, "with"), "script")))
        outcome = self.script(step, scope)
        return Outcome(outcome.merges, True, perhaps_written(outcome.written)) if uses else outcome

    def javascript(self, code: str, scope: Scope) -> Outcome:
        paths = self.files.required(code)
        merges = [*enumerate(script_merges(code, scope)), *(found for path in paths for found in self.files.merges(path, scope))]
        writes = [unread_writes(code), *map(self.files.writes, paths)]
        return Outcome(merges, True, {name: names for written in writes for name, names in written.items()})

    def script(self, step, scope: Scope) -> Outcome:
        code, inside = scope.numbered(code_of(step))
        tree = self.files.commands(code) if step_shell(step, self.shells) in POSIX_SHELLS else None
        found = None if tree is None else ran(self.files, tree, replace(inside, strict=self.strict(step)), self.stranger)
        if found is not None:
            return Outcome(*found)
        merges = [(code, UNREAD)] if self.files.names_merge(code) else []
        return Outcome(merges, True, unread_writes(code))

    def strict(self, step) -> bool:
        shells = [shell for shell in (text_at(step, "shell"), *self.shells) if shell]
        return not shells or CUSTOM_SHELL not in shells[0]

    def programs(self, folder: str, runs, scope: Scope) -> list:
        """
        Args:
            folder: The folder of a local action.
            runs: The `runs:` node of its file.
            scope: The scope the action runs in.

        Returns:
            One Outcome per tracked program that it starts without a step.
        """
        names = [text_at(runs, key) for key in ENTRIES if text_at(runs, key)]
        paths = [path for name in names for path in self.files.matching(LOCAL + posixpath.normpath(posixpath.join(folder, name)))]
        return [Outcome(self.files.merges(path, scope), True, self.files.writes(path)) for path in paths]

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
        passes = all(outcome.passes or text_at(inner_step, "if") for inner_step, outcome in zip(steps, outcomes, strict=True))
        writes = [written for _id, written in written_by([*steps, None], outcomes, len(steps))]
        return Outcome(merges, passes, variables_of([*writes, *(outcome.written for outcome in programs)]))
