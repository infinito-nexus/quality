import re
from collections import Counter
from dataclasses import dataclass, replace
from functools import partial, reduce

from quality.bots.automerge.files import Files
from quality.bots.automerge.jobs.order import Outcome, blocked, text_at, values_at
from quality.bots.automerge.jobs.repair import (
    TOKEN_NAME,
    lines,
    terms_of,
)
from quality.bots.automerge.jobs.steps import Steps, given_at
from quality.bots.automerge.shell.scope import Scope
from quality.bots.automerge.shell.signature.commits import fixed
from quality.bots.automerge.shell.texts import (
    ENV_FILE,
    OUTPUT_FILE,
    expressions,
)
from quality.bots.automerge.triggers import (
    LABEL,
    MAIN_NAMES,
    OPERATOR,
    RUNS,
    Starts,
    texts,
)
from quality.embedded.workflow import (
    default_shell,
    mapping_items,
    mapping_value,
    scalar,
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
SENT = "because the trap '%s' can end a failed check well when a signal comes with a good status: let it run for `EXIT` and `ERR` only"
APART = "; give both a step of their own, since %s"
GH = re.compile(r"\bgh\b")
OTHER_CLIENT = re.compile(r"\b(?:curl|wget|python3?|node)\b")
FOR_ONE_COMMAND = re.compile(r"(?:^|[;&|(])[ \t]*G(?:H|ITHUB)_TOKEN=(?:\"[^\"\n]*\"|'[^'\n]*'|\$\{\{(?:[^\n}$]|\}[^\n}$])*\}\}|\$\{?[^\s;&|\"'${]|[^\s;&|\"'$])*[ \t]+[^\s;&|][^\n]*", re.MULTILINE)
WINDOWS_RUNNER = re.compile(r"windows", re.IGNORECASE)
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
        code: What the step runs, with one blank for each run of blanks.
    """

    line: int
    gate: tuple
    pin: tuple
    signature: tuple
    user: bool
    code: str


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


def has_token(code: str) -> bool:
    """
    Args:
        code: The script of a step that merges, empty without one.

    Returns:
        Whether `gh` has a token there already, since the step runs it. One
        that is set in front of a command is there for that command alone.
    """
    others = FOR_ONE_COMMAND.sub("", code)
    return bool(code.strip()) and (GH.search(others) is not None or (others == code and OTHER_CLIENT.search(code) is None))


def first(traps) -> tuple:
    return next(iter(traps), ())


def trapped(trap: tuple) -> str:
    """
    Args:
        trap: What programs.hide() names, empty without one.

    Returns:
        Why it hides a failed check, and how it does no longer.
    """
    shown, sent = trap
    return (SENT if sent else TRAPPED) % shown


def objection(names: set, followed: str, traps: tuple, shown) -> str:
    """
    Args:
        names: The commits_of() a step.
        followed: The commit for which its job was followed.
        traps: The `trap` that alone hides a failed check, and one of the
            step itself that would, each as trapped() takes it.
        shown: Gives the lines that repair the step for a commit.

    Returns:
        Why the step can merge a commit GitHub has not verified, and what
        repairs it.
    """
    alone, own = traps
    behind = f"; even then it is reached, {trapped(own)}" if own else ""
    if "" in names:
        return f"{NO_COMMIT}: {shown('')}{behind}"
    if len(names) > 1:
        return f"{SEVERAL} {shown(min(names))}{behind}"
    if names != {followed}:
        return f"{SECOND} {shown(min(names))}{behind}"
    if alone:
        return f"{NO_VERDICT}, {trapped(alone)}"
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

    def signatures(self, outcomes: list, starts: Starts, places: list) -> dict:
        """
        Args:
            outcomes: What the steps do when every test can pass.
            starts: The Starts of the workflow.
            places: The places of the steps that merge and can run.

        Returns:
            Place of each step that merges to the `signature` of its Merging.
        """
        commits = {place: commits_of(outcomes[place].merges) for place in places}
        followed = first_of(commits.values())
        scope = self.doubting(followed)
        unsigned = self.outcomes(False, scope)
        asked = followed in scope.asked
        named = {**commits, **self.swapped(followed, asked)}
        hidden = self.hidden(unsigned, outcomes, followed, named) if asked else {}
        found = {}
        for place, names in named.items():
            kept = asked and names == {followed} and self.untouched(unsigned, place, outcomes[place])
            shown = partial(lines, events=starts.of(self.reached(starts, place)), root=self.nodes[0], terms=self.terms(place, unsigned[place].unread))
            traps = hidden[place] if asked else (), first(sorted(unsigned[place].traps))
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
        return self.started(replace(self.given, unsigned=asked, asked=set(), hiding=set(), followed=Counter(), writes=Counter(), loose=set(), vague=set()))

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

    def hidden(self, unsigned: list, outcomes: list, commit: str, places) -> dict:
        """
        Args:
            unsigned: As in untouched().
            outcomes: What the steps do when every test can pass.
            commit: The commit the job was followed for.
            places: The places of the steps that merge.

        Returns:
            Per place the `trap` without which that step merges nothing,
            empty without one.
        """
        if not any(outcome.traps for outcome in unsigned):
            return dict.fromkeys(places, ())
        harmless = self.outcomes(False, replace(self.doubting(commit), hiding=None))
        return {place: self.trap_of(unsigned, harmless, place) if self.untouched(harmless, place, outcomes[place]) else () for place in places}

    def trap_of(self, unsigned: list, harmless: list, place: int) -> tuple:
        """
        Args:
            unsigned: As in untouched().
            harmless: The same when no `trap` ends a failed check well.
            place: The place of a step that merges.

        Returns:
            The first `trap` in front of it or in it that hides a failure.
        """
        pairs = [*zip(unsigned, harmless, strict=True)][: place + 1]
        return first(trap for here, there in pairs for trap in sorted(here.traps) if here.passes != there.passes or here is unsigned[place])

    def terms(self, place: int, unread: bool) -> str:
        """
        Args:
            place: The place of a step that merges.
            unread: True when nobody can follow its script.

        Returns:
            The terms_of() it, and why the lines need a step of their own.
            The token of one that has_token() is not looked for.
        """
        step = self.steps[place]
        run = self.files.steps_of(step)
        code = "\n".join(text_at(node, "run") for node in run)
        env = {name: value for node in (*self.nodes, *run) for name, value in values_at(node, "env").items()}
        env = {TOKEN_NAME: "", **env} if has_token(code) else env
        runner = mapping_value(self.nodes[1], "runs-on")
        windows = any(WINDOWS_RUNNER.search(label) for label in texts(runner))
        turning = TURNING.search(code)
        apart = APART % (f"`{turning.group(1)}` in front of them can change what they do" if turning else "quality cannot follow the rest of this script")
        return terms_of(env, step_shell(step, self.shells), windows) + (apart if turning or unread else "")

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

    def merging(self, starts: Starts, signed: bool) -> list:
        """
        Args:
            starts: The Starts of the workflow.
            signed: As in merging_steps().

        Returns:
            One Merging per step that can merge a pull request.
        """
        outcomes = self.outcomes(False, self.scope) if starts.open(text_at(self.nodes[1], "if")) else []
        places = [place for place, outcome in enumerate(outcomes) if outcome.merges and self.reached(starts, place)]
        if not places:
            return []
        strangers = self.outcomes(True, self.scope)
        signatures = self.signatures(outcomes, starts, places) if signed else dict.fromkeys(places, ())
        found = []
        for place in places:
            ways = starts.named(self.reached(starts, place))
            merges = [merge for _key, merge in outcomes[place].merges]
            gate, pin = gate_of(ways, self.spared(strangers, place)), pin_of(ways, merges)
            code = self.code_of(place)
            found.append(Merging(code.start_mark.line + 1, gate, pin, signatures[place], self.holds_secret(place), " ".join((scalar(code) or "").split())))
        return found

    def code_of(self, place: int):
        step = self.steps[place]
        return mapping_value(step, "run") or mapping_value(step, "uses") or step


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


def merging_steps(root, scope: Scope, files: Files, checks: dict, signed: bool) -> list:
    """
    Args:
        root: Root node of a workflow.
        scope: A Scope that knows nothing but the operator.
        files: The tracked files of the side.
        checks: The result of triggers.assumptions().
        signed: True to follow each job for the commit it merges, which only
            the `signature` of a Merging needs.

    Returns:
        One Merging per step of the workflow that can merge a pull request.
    """
    starts = Starts(root, checks)
    jobs = mapping_items(mapping_value(root, "jobs"))
    return [merging for item in jobs for merging in Job(root, item, scope, files).merging(starts, signed)]
