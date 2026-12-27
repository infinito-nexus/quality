import re
from collections import Counter
from dataclasses import dataclass, replace
from functools import partial, reduce

from quality.bots.automerge.files import Files
from quality.bots.automerge.repair import (
    TOKEN_NAME,
    lines,
    terms_of,
)
from quality.bots.automerge.shell.scope import Scope
from quality.bots.automerge.shell.signature.commits import fixed
from quality.bots.automerge.shell.texts import (
    ENV_FILE,
    OUTPUT_FILE,
    expressions,
)
from quality.bots.automerge.steps import (
    Outcome,
    Steps,
    blocked,
    given_at,
    text_at,
    values_at,
)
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
    step_shell,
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
NO_COMMIT = "names no commit that quality can tell to stay the same while the job runs, so no check counts for the commit it merges"
SECOND = "merges another commit than the first one its job merges, and only that one is followed: give it a job of its own, with the steps whose outputs it reads, and there"
SEVERAL = "names several commits, and a check counts for one: merge each in a job of its own, with the steps whose outputs it reads, and there"
CALLS = "calls a workflow of another repository, which quality does not read: merge in a job of this repository instead, and there"
NO_VERDICT = "is reached, as far as quality can follow the job, when GitHub has not verified the signature of the commit it merges"
TRAPPED = "because the trap '%s' can end a failed check well: let it begin with `status=$?` and end with `exit \"$status\"`, and let nothing else in it exit"

APART = "; give both a step of their own, since %s"
GH = re.compile(r"\bgh\b")
OTHER_CLIENT = re.compile(r"\b(?:curl|wget|python3?|node)\b")
TURNING = re.compile(r"(?:^|[;&|({]|\b(?:then|do|else))[^\S\n]*(source|\.|eval|shopt)\s", re.MULTILINE)
NOBODY = "\0nobody\0"
INSIDE = "sh"
NAME_SHOWN = 80


@dataclass(frozen=True)
class Merging:
    """
    Args:
        line: Line of the step's code.
        gate: Why the approval of the operator is not proven, empty when it is.
        pin: Why the merge can take another commit or skip its checks,
            empty when it cannot.
        signature: Why it can merge a commit GitHub has not verified, empty
            when it cannot.
        user: True when the step holds a secret of its own, so it can merge
            as a user and not only as an app.
    """

    line: int
    gate: tuple
    pin: tuple
    signature: tuple
    user: bool


def commits_of(merges: list) -> set:
    """
    Args:
        merges: The `merges` of an Outcome.

    Returns:
        The fixed() commits they name, the empty text among them for a merge
        that names none.
    """
    given = [merge.commits if merge.commits else ("",) for _key, merge in merges]
    return {fixed(text) for texts in given for text in texts}


def first_of(commits) -> str:
    """
    Args:
        commits: The commits_of() each step that merges, in order.

    Returns:
        The commit that the first step with one names, the first by the
        alphabet when it names several; empty without any.
    """
    return next((name for names in commits for name in sorted(names) if name), "")


def first(texts) -> str:
    return next(iter(texts), "")


def objection(names: set, followed: str, traps: tuple, shown) -> str:
    """
    Args:
        names: The commits_of() a step.
        followed: The commit for which its job was followed.
        traps: What the `trap` runs that alone hides a failed check, and what
            one of the step itself runs that would, each empty without one.
        shown: Gives the lines that repair the step for a commit.

    Returns:
        Why the step can merge a commit GitHub has not verified, and what
        repairs it.
    """
    alone, own = traps
    behind = f"; even then it is reached, {TRAPPED % own}" if own else ""
    if "" in names:
        return f"{NO_COMMIT}: {shown('')}{behind}"
    if len(names) > 1:
        return f"{SEVERAL} {shown(min(names))}{behind}"
    if names != {followed}:
        return f"{SECOND} {shown(min(names))}{behind}"
    if alone:
        return f"{NO_VERDICT}, {TRAPPED % alone}"
    return f"{NO_VERDICT}: {shown(followed)}{behind}"


class Job:
    def __init__(self, root, item: tuple, scope: Scope, files: Files):
        """
        Args:
            root: Root node of the workflow.
            item: The key and the node of one of its jobs. One that calls a
                workflow counts as its own only step.
            scope: A Scope that knows nothing but the operator.
            files: The tracked files of the side.
        """
        self.name, job = item
        self.nodes = [root, job]
        self.files = files
        self.shells = (default_shell(job), default_shell(root), *([INSIDE] if mapping_value(job, "container") is not None else []))
        steps = sequence_items(mapping_value(job, "steps"))
        self.steps = steps if steps else [job]
        self.given, self.scope = scope, self.started(scope)

    def started(self, scope: Scope) -> Scope:
        """
        Args:
            scope: A Scope that knows no variable of the workflow.

        Returns:
            The scope the first step runs in.
        """
        return reduce(lambda held, node: held.inside(given_at(node, "env", held)), self.nodes, scope)

    def outcomes(self, stranger: bool, scope: Scope) -> list:
        return Steps(self.files, self.shells, stranger).outcomes(self.steps, scope, ())

    def title(self, place: int) -> str:
        """
        Returns:
            What the finding calls the step at that place, or the job that
            has none.
        """
        if self.steps[place] is self.nodes[1]:
            return f'job "{self.name}"'
        named = " ".join((text_at(self.steps[place], "name") or text_at(self.steps[place], "id")).split())[:NAME_SHOWN]
        return f'step "{named}" of job "{self.name}"' if named else f'step {place + 1} of job "{self.name}"'

    def signatures(self, outcomes: list, starts: Starts) -> dict:
        """
        Args:
            outcomes: What the steps do when every test can pass.
            starts: The Starts of the workflow.

        Returns:
            Place of each step that merges to the `signature` of its Merging.
        """
        commits = {place: commits_of(outcome.merges) for place, outcome in enumerate(outcomes) if outcome.merges}
        followed = first_of(commits.values())
        scope = self.doubting(followed)
        unsigned = self.outcomes(False, scope) if commits else []
        asked = followed in scope.asked
        found = {}
        for place, names in {**commits, **self.swapped(followed, asked)}.items():
            kept = asked and names == {followed} and self.untouched(unsigned, place, outcomes[place])
            shown = partial(lines, events=starts.of(self.reached(starts, place)), root=self.nodes[0], terms=self.terms(place, unsigned[place].unread))
            traps = self.hidden(unsigned, place, outcomes[place]) if asked else "", first(sorted(unsigned[place].traps))
            reason = f"{CALLS} {shown('')}" if self.steps[place] is self.nodes[1] else objection(names, followed, traps, shown)
            found[place] = () if kept else (f"{self.title(place)} {reason}",)
        return found

    def swapped(self, commit: str, asked: bool) -> dict:
        """
        Args:
            commit: The commit the job was followed for.
            asked: Whether the job asks GitHub for it. Without that nothing
                is looked for.

        Returns:
            Place of each step that may merge something else than the commit,
            by what is read only while the job is followed for one, to the
            commits_of() it.
        """
        outcomes = self.outcomes(False, self.doubting("")) if asked else []
        named = {place: commits_of(outcome.merges) for place, outcome in enumerate(outcomes) if outcome.merges and not outcome.unread}
        return {place: names for place, names in named.items() if names != {commit}}

    def doubting(self, commit: str) -> Scope:
        """
        Returns:
            As started(), as if GitHub had not verified the commit. Without
            one the job is followed for NOBODY.
        """
        asked = commit if commit else NOBODY
        return self.started(replace(self.given, unsigned=asked, asked=set(), hiding=set(), followed=Counter(), writes=Counter(), loose=set()))

    def untouched(self, outcomes: list, place: int, merging: Outcome) -> bool:
        """
        Args:
            outcomes: What the steps do for a commit that is not verified.
            place: The place of a step that merges it.
            merging: What that step does when every test can pass.

        Returns:
            Whether the step then surely merges nothing, and no merge in it
            is only out of sight.
        """
        never = blocked(self.steps, outcomes, place)
        return never or not (outcomes[place].merges or outcomes[place].trail.lost(merging.trail))

    def hidden(self, outcomes: list, place: int, merging: Outcome) -> str:
        """
        Args:
            outcomes: As in untouched().
            place: As in untouched().
            merging: As in untouched().

        Returns:
            What the `trap` runs without which that step merges nothing,
            empty without one.
        """
        harmless = [outcome.bare or outcome for outcome in outcomes]
        if not self.untouched(harmless, place, merging):
            return ""
        pairs = [*zip(outcomes, harmless, strict=True)][: place + 1]
        return first(trap for here, there in pairs for trap in sorted(here.traps) if here.passes != there.passes or here is outcomes[place])

    def terms(self, place: int, unread: bool) -> str:
        """
        Args:
            place: The place of a step that merges.
            unread: True when nobody can follow its script.

        Returns:
            The terms_of() it, and why the lines need a step of their own.
            One that runs `gh` itself has a token already.
        """
        step = self.steps[place]
        code = text_at(step, "run")
        env = {name: value for node in (*self.nodes, step) for name, value in values_at(node, "env").items()}
        env = {TOKEN_NAME: "", **env} if code and (GH.search(code) or OTHER_CLIENT.search(code) is None) else env
        turning = TURNING.search(code)
        apart = APART % (f"`{turning.group(1)}` in front of them can change what they do" if turning else "quality cannot follow the rest of this script")
        return terms_of(env, step_shell(step, self.shells)) + (apart if turning or unread else "")

    def reached(self, starts: Starts, place: int) -> int:
        """
        Returns:
            The ways of the Starts under which the step at that place can run,
            one bit each.
        """
        return starts.open(text_at(self.nodes[1], "if")) & starts.open(text_at(self.steps[place], "if"))

    def spared(self, outcomes: list, place: int) -> bool:
        """
        Args:
            outcomes: What the steps do under an assumption.
            place: The place of one of them.

        Returns:
            Whether that step then surely merges nothing.
        """
        return not outcomes[place].merges or blocked(self.steps, outcomes, place)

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
        outcomes = self.outcomes(False, self.scope) if job_open else []
        places = [place for place, outcome in enumerate(outcomes) if outcome.merges]
        strangers = self.outcomes(True, self.scope) if places else []
        signatures = self.signatures(outcomes, starts)
        found = []
        for place in places:
            step = self.steps[place]
            still_open = self.reached(starts, place)
            if still_open:
                proven = self.spared(strangers, place)
                merges = [merge for _key, merge in outcomes[place].merges]
                ways = starts.named(still_open)
                code = mapping_value(step, "run") or mapping_value(step, "uses") or step
                found.append(Merging(code.start_mark.line + 1, gate_of(ways, proven), pin_of(ways, merges), signatures[place], self.holds_secret(place)))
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
    jobs = mapping_items(mapping_value(root, "jobs"))
    return [merging for item in jobs for merging in Job(root, item, scope, files).merging(starts)]
