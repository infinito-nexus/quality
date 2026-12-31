import re
from dataclasses import dataclass, field

from quality.bots.automerge.conditions import includes, normal, survives
from quality.bots.automerge.shell.outputs import perhaps_written
from quality.bots.automerge.shell.scope import Scope
from quality.bots.automerge.shell.signature.trail import Trail
from quality.bots.automerge.shell.texts import FOREIGN
from quality.embedded.workflow import mapping_items, mapping_value, scalar

OFF = ("", "false")
CHANGING = re.compile(r"(?<![.\w])(?:(?:env|job|hashfiles|steps(?!\.[\w-])|github(?!\.[\w-]))\b|github\.(?:action|env|output|path|state|step_summary)(?![a-z]))")
STEP_NAMED = re.compile(r"(?<![.\w])steps\.([\w-]+)")
OWN_LIMIT = 16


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
        traps: Each `trap` in it that can end a failed check well, as
            programs.hide() names it.
        closed: True when each output it does not write is empty for sure.
        unread: True for a script that nobody can follow.
        trail: What its commands start on the way to a merge.
        left: What it wrote when it fails before its end, None where that is
            no other than `written`.
    """

    merges: list
    passes: bool
    written: dict
    due: bool = False
    fails: bool = False
    traps: frozenset = frozenset()
    closed: bool = False
    unread: bool = False
    trail: Trail = field(default_factory=Trail)
    left: dict | None = None


NOT_RUN = Outcome([], True, {}, closed=True)


def text_at(node, key: str) -> str:
    return scalar(mapping_value(node, key)) or ""


def values_at(node, key: str) -> dict:
    return {name: scalar(value) or "" for name, value in mapping_items(mapping_value(node, key))}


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


def remains(step, outcome: Outcome, failed: bool) -> dict:
    """
    Args:
        step: The node of a step.
        outcome: Its Outcome.
        failed: True for a step behind it that also runs once it failed.

    Returns:
        What a later step finds of it that does not know whether it ran to
        its end. One that may fail and let the job go on leaves there what
        its last commands would have replaced.
    """
    stopped = outcome.left is not None and (failed or text_at(step, "continue-on-error") not in OFF)
    return perhaps_written(outcome.left if stopped else outcome.written)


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
    return not guard or outcomes[before].due or (includes(normal(condition), guard) and lasts(guard, steps[before:place]))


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


def lost(outcome: Outcome) -> bool:
    """
    Returns:
        Whether nobody can follow a step that may merge.
    """
    return outcome.unread and bool(outcome.merges)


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
        (text_at(steps[before], "id"), written if surely(steps, outcomes, before, place) else remains(steps[before], outcomes[before], False))
        for before, written in writing
    ]


class Behind:
    def __init__(self, steps: list, scope: Scope):
        """
        Args:
            steps: As in surely().
            scope: What their variables hold in front of the first.
        """
        self.steps = steps
        self.usual = [scope]
        self.unsure = [scope]
        self.places = {}
        self.alike = {}
        self.own = {}

    def scope(self, outcomes: list, place: int) -> Scope:
        """
        Args:
            outcomes: The Outcomes of the steps before the place.
            place: The place of a step.

        Returns:
            What the variables hold in front of it. Every step finds what the
            one before it found and what that one wrote, surely or not as
            surely() tells. Only behind a step of the same `if:` it may know
            more, which counts for OWN_LIMIT of them.
        """
        for before in range(len(self.usual) - 1, place):
            self.note(outcomes[before], before)
        condition = text_at(self.steps[place], "if")
        if survives(condition):
            return self.unsure[place]
        guard = normal(condition)
        alike = self.lasting(guard)
        if not alike or (guard not in self.own and len(self.own) == OWN_LIMIT):
            return self.usual[place]
        start, held, count = self.own[guard] if guard in self.own else (None, None, 0)
        start, held, count = (start, held, count) if start == alike[0] else (alike[0], self.usual[alike[0]], alike[0])
        for before in range(count, place):
            held = self.behind(held, before, self.usually(outcomes[before], before, alike))
        self.own[guard] = start, held, place
        return held

    def note(self, outcome: Outcome, before: int) -> None:
        """
        Args:
            outcome: The Outcome of a step.
            before: The place of that step.
        """
        step, always = self.steps[before], self.always(outcome, before)
        self.usual.append(self.behind(self.usual[-1], before, self.usually(outcome, before, [])))
        self.unsure.append(self.behind(self.unsure[-1], before, remains(step, outcome, True)))
        self.places[text_at(step, "id").lower()] = before
        if outcome.written and not always and text_at(step, "continue-on-error") in OFF:
            self.alike.setdefault(normal(text_at(step, "if")), []).append(before)

    def usually(self, outcome: Outcome, before: int, alike: list) -> dict:
        """
        Args:
            outcome: The Outcome of a step.
            before: The place of that step.
            alike: The places of the steps that ran to a good end anyway.

        Returns:
            What a step behind it finds written when no step before failed.
        """
        sure = before in alike or self.always(outcome, before)
        return outcome.written if sure else remains(self.steps[before], outcome, False)

    def always(self, outcome: Outcome, before: int) -> bool:
        """
        Returns:
            Whether the step at that place ran to a good end whenever one
            behind it runs that needs a good end of all before it.
        """
        step = self.steps[before]
        return text_at(step, "continue-on-error") in OFF and (outcome.due or not normal(text_at(step, "if")))

    def behind(self, held: Scope, before: int, written: dict) -> Scope:
        """
        Args:
            held: What the variables hold in front of a step.
            before: The place of that step.
            written: What it wrote.

        Returns:
            What they hold behind it.
        """
        return held.after(text_at(self.steps[before], "id"), written) if written else held

    def lasting(self, guard: str) -> list:
        """
        Args:
            guard: The normal() text of the `if:` of a step.

        Returns:
            The places of the steps before it that wrote something under the
            same one, as far as it lasts() since then.
        """
        if guard not in self.alike or CHANGING.search(guard.lower()) is not None:
            return []
        last = max((self.places[name] for name in STEP_NAMED.findall(guard.lower()) if name in self.places), default=-1)
        return [before for before in self.alike[guard] if before > last]
