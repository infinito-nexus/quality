import re
from itertools import product

from quality.bots.automerge.shell.signature.commits import (
    PULL_HEAD,
    spelled,
)
from quality.bots.automerge.shell.signature.question import CONFIG, GITHUB, HOST
from quality.bots.automerge.triggers import CALLED, PULL_EVENTS
from quality.embedded.workflow import (
    POSIX_SHELLS,
    mapping_items,
    mapping_value,
    scalar,
)

FIX = (
    'put `[ "$(gh api "repos/$GITHUB_REPOSITORY/commits/$SHA" --jq .commit.verification.verified)" = true ] || exit 1`'
    ' in front of `gh pr merge --match-head-commit "$SHA"`, with `SHA: %s` under its `env:`'
)
KEEP = "; the merge keeps its pull request, its repository and its method, and as nothing but the signature is checked here, the commit still has to be the approved one"
TOKEN = ", and `GH_TOKEN: ${{ github.token }}` too, since nothing there sets a token for the check"
LIMITS = "; a check counts only where bash or sh runs it, without GH_CONFIG_DIR and with no other GH_HOST than github.com"
WINDOWS = "; a runner with Windows starts another shell, so the step needs `shell: bash` too"
DECLARE = ", and declare `%s: {type: string, required: true}` under the `inputs:` of %s, where whoever starts it names the commit, another workflow under its `with:`"
REQUIRE = ", and set `%s: {required: true}` under the `inputs:` of %s, since without the commit the step stops"
FETCH = (
    ", and name in `needs:` of its job one that fetches the commit first, with the number of the pull request for NUMBER: "
    "`head: {runs-on: ubuntu-latest, outputs: {sha: \"${{ %ssteps.head.outputs.sha }}\"}, steps: [{id: head, %s"
    "env: {GH_TOKEN: '${{ github.token }}', GH_REPO: '${{ github.repository }}'}, "
    'run: \'echo "sha=$(gh pr view NUMBER --json headRefOid --jq .headRefOid)" >> "$GITHUB_OUTPUT"\'}]}`'
)
OR = " || "
EXPRESSION = re.compile(r"\$\{\{ (.*) \}\}")
BY_HAND, BY_PUSH = "workflow_dispatch", "push"
ASKED = (CALLED, BY_HAND)
INPUTS, INPUT = "inputs.", "inputs.sha"
EVENT_IS = "github.event_name == '%s'"
TOKEN_NAME = "GH_TOKEN"
TOKENS = frozenset({TOKEN_NAME, "GITHUB_TOKEN"})
FETCHED = "needs.head.outputs.sha"
PUSHED = "github.sha"
LAST = (FETCHED, PUSHED)
PULLS = (*PULL_EVENTS, "pull_request_review", "pull_request_review_comment")
RUNS_OF = ("workflow_run", "check_suite", "check_run")
HEADS = {
    **dict.fromkeys(PULLS, PULL_HEAD),
    **{event: f"github.event.{event}.head_sha" for event in RUNS_OF},
    **dict.fromkeys(ASKED, INPUT),
    "status": "github.event.sha",
    BY_PUSH: PUSHED,
}
ONLY_IN = {
    "github.event.pull_request.": PULLS,
    **{f"github.event.{event}.": (event,) for event in (*RUNS_OF, "merge_group")},
    "github.event.sha": ("status",),
    **dict.fromkeys(("github.event.after", "github.event.head_commit."), (BY_PUSH,)),
    "github.event.client_payload.": ("repository_dispatch",),
    "github.event.deployment.": ("deployment", "deployment_status"),
    "github.event.inputs.": (BY_HAND,),
    "inputs.": ASKED,
}
OF_EVENT = "github.event."
NOTHING_LEFT = "''"


def options_of(root, event: str, name: str):
    """
    Args:
        root: Root node of a workflow.
        event: The name of an event.
        name: The name of an input, in small letters.

    Returns:
        The node of the options of that input, None without any.
    """
    inputs = mapping_value(mapping_value(mapping_value(root, "on"), event), "inputs")
    return next((options for key, options in mapping_items(inputs) if key.lower() == name), None)


def declaring(root, name: str) -> list:
    """
    Args:
        root: Root node of a workflow.
        name: The name of an input, in small letters.

    Returns:
        The events of it that declare the input.
    """
    return [event for event in ASKED if options_of(root, event, name) is not None]


def left_out(options) -> bool:
    """
    Args:
        options: The options_of() an input.

    Returns:
        Whether it is there and can still be empty.
    """
    return options is not None and not scalar(mapping_value(options, "default")) and scalar(mapping_value(options, "required")) != "true"


def asked_for(root, name: str, events: list) -> str:
    """
    Args:
        root: Root node of a workflow.
        name: The name of the input that holds the commit.
        events: The names of those of ASKED in which the step reads it.

    Returns:
        What they have to say about that input besides: that it is there, and
        that nobody can leave it out.
    """
    found = {event: options_of(root, event, name) for event in events}
    missing = [event for event, options in found.items() if options is None]
    free = [event for event, options in found.items() if left_out(options)]
    texts = [text % (name, " and ".join(f"`{event}`" for event in chosen)) for text, chosen in ((DECLARE, missing), (REQUIRE, free)) if chosen]
    return "".join(texts)


def there(value: str, event: str, alone: bool, root) -> bool:
    """
    Args:
        value: The path of a value.
        event: The name of an event that starts the step.
        alone: True when no other event does.
        root: Root node of the workflow.

    Returns:
        Whether the event has the value, as far as anybody can tell: one of
        an event that is not in ONLY_IN belongs to the only event there is,
        and an input to those that declare it, if any does.
    """
    if value == NOTHING_LEFT or not (alone or value.startswith(tuple(ONLY_IN)) or not value.startswith(OF_EVENT)):
        return False
    declared = declaring(root, value.rpartition(".")[2]) if INPUTS in value else []
    having = [events for start, events in ONLY_IN.items() if value.startswith(start)]
    return all(event in events for events in [*having, declared if declared else [event]])


def values_of(commit: str) -> list:
    """
    Args:
        commit: As in named().

    Returns:
        The paths of the values it is the first of, none for a written SHA.
    """
    return [value for own in EXPRESSION.findall(spelled(commit)) for value in own.split(OR)] if commit else []


def named(commit: str, events: list, root) -> tuple:
    """
    Args:
        commit: The fixed() commit a step merges, empty when it names none.
        events: The names of the events that start the step.
        root: Root node of the workflow.

    Returns:
        (how the step has to write the commit, the events in which it names
        none itself): none of the events may leave it empty, so it stands
        there with the values the step names as far as an event has them, and
        else with the head commit each event knows.
    """
    values = values_of(commit)
    if commit and not values:
        return commit, []
    pairs = [pair for pair in product(values, events) if there(*pair, len(events) == 1, root)]
    kept, known = [value for value, _event in pairs], [event for _value, event in pairs]
    missing = [event for event in events if event not in known]
    return "${{ " + OR.join(dict.fromkeys(kept + heads_of(missing))) + " }}", missing


def heads_of(events: list) -> list:
    """
    Args:
        events: As in named().

    Returns:
        The values that hold the head commit in them, each once. The ones
        of LAST stand behind the others, because they are never empty, and
        only one of them does: the job that fetches one names both.
    """
    found = dict.fromkeys(head_in(event) for event in events)
    return [value for value in found if value not in LAST] + [value for value in LAST if value in found][:1]


def head_in(event: str) -> str:
    return HEADS[event] if event in HEADS else FETCHED


def fetch(events: list, missing: list) -> str:
    """
    Args:
        events: As in named().
        missing: The events in which the step names no commit itself.

    Returns:
        FETCH, whose job asks for the commit only in an event that has none
        of its own. In a push it hands on the commit of the push.
    """
    sought = [event for event in missing if head_in(event) == FETCHED]
    pushed = f"{EVENT_IS % BY_PUSH} && {PUSHED}{OR}" if BY_PUSH in missing else ""
    condition = OR.join(EVENT_IS % event for event in sought)
    return FETCH % (pushed, f'if: "{condition}", ' if len(sought) < len(events) else "")


def inputs_of(commit: str, events: list, missing: list, root) -> dict:
    """
    Args:
        commit: As in named().
        events: As in named().
        missing: As in fetch().
        root: As in named().

    Returns:
        Name of each input the step reads its commit from to the events in
        which it does.
    """
    alone = len(events) == 1
    known = [event for event in ASKED if event in events and event not in missing]
    found = {path.rpartition(".")[2]: [event for event in known if there(path, event, alone, root)] for path in values_of(commit) if INPUTS in path}
    found.setdefault(INPUT.removeprefix(INPUTS), []).extend(event for event in ASKED if event in missing)
    return found


def lines(commit: str, events: list, root, terms: str) -> str:
    """
    Args:
        commit: As in named().
        events: As in named().
        root: As in named().
        terms: What the step needs besides, as terms_of() tells.

    Returns:
        The lines that let the step merge only a commit GitHub has verified.
    """
    value, missing = named(commit, events, root)
    inputs = "".join(asked_for(root, name, given) for name, given in inputs_of(commit, events, missing, root).items())
    return FIX % value + terms + inputs + (fetch(events, missing) if FETCHED in heads_of(missing) else "") + KEEP


def terms_of(env: dict, shell: str | None, windows: bool) -> str:
    """
    Args:
        env: The variables the workflow, the job and the step set.
        shell: The step_shell() of the step.
        windows: True when a runner with Windows may run it.

    Returns:
        What the lines of FIX need in that step besides the commit.
    """
    token = "" if TOKENS & env.keys() else TOKEN
    counts = shell in POSIX_SHELLS and CONFIG not in env and (HOST not in env or env[HOST] == GITHUB)
    return token + (WINDOWS if windows and shell is None else "") + ("" if counts else LIMITS)
