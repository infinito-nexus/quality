import re
from dataclasses import dataclass

from quality.bots.automerge.files import Files
from quality.bots.automerge.shell.scope import (
    ENV_FILE,
    OUTPUT_FILE,
    Scope,
    expressions,
)
from quality.bots.automerge.steps import Steps, blocked, text_at, values_at
from quality.bots.automerge.triggers import (
    LABEL,
    MAIN_NAMES,
    OPERATOR,
    RUNS,
    Starts,
)
from quality.embedded.workflow import (
    default_shell,
    mapping_items,
    mapping_value,
    sequence_items,
)

OWN_TOKEN = re.compile(r"\bsecrets\s*(?:\.\s*github_token\b|\[\s*'github_token'\s*\])", re.IGNORECASE)
SECRET = re.compile(r"\bsecrets\b", re.IGNORECASE)
PASSED_ON = re.compile(rf"\b(?:{ENV_FILE}|{OUTPUT_FILE})\b|\bgh\s+auth\b")
NO_LABEL = "no `if:` tests the label"
NO_OPERATOR = "nothing tests that the operator set the label"
OUTSIDE = "it can run outside the labeled event"
NO_BASE = "no `if:` tests that the base is the default branch"
NO_PIN = "it is not pinned to the head commit of the labeled event"
ADMIN = "--admin skips the required checks"


@dataclass(frozen=True)
class Merging:
    """
    Args:
        line: Line of the step's code.
        gate: Why the approval of the operator is not proven, empty when it is.
        pin: Why the merge can take another commit or skip its checks,
            empty when it cannot.
        user: True when the step holds a secret of its own, so it can merge
            as a user and not only as an app.
    """

    line: int
    gate: tuple
    pin: tuple
    user: bool


class Job:
    def __init__(self, root, job, scope: Scope, files: Files):
        """
        Args:
            root: Root node of the workflow.
            job: Node of one of its jobs. One that calls a workflow counts
                as its own only step.
            scope: A Scope that knows nothing but the operator.
            files: The tracked files of the side.
        """
        self.nodes = [root, job]
        self.files = files
        self.shells = (default_shell(job), default_shell(root))
        steps = sequence_items(mapping_value(job, "steps"))
        self.steps = steps if steps else [job]
        self.scope = scope.inside(values_at(root, "env")).inside(values_at(job, "env"))

    def outcomes(self, stranger: bool) -> list:
        return Steps(self.files, self.shells, stranger).outcomes(self.steps, self.scope, ())

    def holds_secret(self, place: int) -> bool:
        """
        Returns:
            Whether the step at that place can have a secret of its own: one
            given to it, to its job or workflow, or to an earlier step that
            passes something on.
        """
        step = self.steps[place]
        givers = [step, *(each for each in self.steps[:place] if PASSED_ON.search(text_at(each, "run")))]
        texts = [text for node in (*self.nodes, *givers) for text in values_at(node, "env").values()]
        texts += [text for giver in givers for text in (*values_at(giver, "with").values(), text_at(giver, "run"))]
        named = [expression for text in texts for _before, expression in expressions(text)]
        return any(SECRET.search(OWN_TOKEN.sub("", expression)) for expression in named)

    def merging(self, starts: Starts) -> list:
        """
        Args:
            starts: The Starts of the workflow.

        Returns:
            One Merging per step that can merge a pull request.
        """
        job_open = starts.open(text_at(self.nodes[1], "if"))
        outcomes = self.outcomes(False) if job_open else []
        places = [place for place, outcome in enumerate(outcomes) if outcome.merges]
        strangers = self.outcomes(True) if places else []
        found = []
        for place in places:
            step = self.steps[place]
            still_open = job_open & starts.open(text_at(step, "if"))
            if still_open:
                proven = not strangers[place].merges or blocked(self.steps, strangers, place)
                merges = [merge for _key, merge in outcomes[place].merges]
                ways = starts.named(still_open)
                code = mapping_value(step, "run") or mapping_value(step, "uses")
                found.append(Merging(code.start_mark.line + 1, gate_of(ways, proven), pin_of(ways, merges), self.holds_secret(place)))
        return found


def outside(ways: list) -> bool:
    return any(check == RUNS and not trigger.labeled() for trigger, check in ways)


def holding(reasons: dict) -> tuple:
    return tuple(reason for reason, holds in reasons.items() if holds)


def gate_of(ways: list, proven: bool) -> tuple:
    """
    Args:
        ways: The ways that lead to the step, as Starts.named() tells.
        proven: True when a script proves who set the label.

    Returns:
        The `gate` of a Merging.
    """
    failing = {check for _trigger, check in ways}
    if outside(ways):
        failing |= {LABEL, OPERATOR}
    return holding({NO_LABEL: LABEL in failing, NO_OPERATOR: OPERATOR in failing and not proven})


def pin_of(ways: list, merges: list) -> tuple:
    """
    Args:
        ways: As in gate_of().
        merges: The Merges of the step.

    Returns:
        The `pin` of a Merging.
    """
    return holding(
        {
            OUTSIDE: outside(ways),
            NO_BASE: all(any(check == name != trigger.based for trigger, check in ways) for name in MAIN_NAMES),
            NO_PIN: not all(merge.pinned for merge in merges),
            ADMIN: any(merge.admin for merge in merges),
        }
    )


def merging_steps(root, scope: Scope, files: Files, checks: dict) -> list:
    """
    Args:
        root: Root node of a workflow.
        scope: A Scope that knows nothing but the operator.
        files: The tracked files of the side.
        checks: The result of triggers.assumptions().

    Returns:
        One Merging per step of the workflow that can merge a pull request.
    """
    starts = Starts(root, checks)
    jobs = [job for _name, job in mapping_items(mapping_value(root, "jobs"))]
    return [merging for job in jobs for merging in Job(root, job, scope, files).merging(starts)]
