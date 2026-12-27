import re
from itertools import product

from quality.bots.automerge.shell.signature.commits import (
    PULL_HEAD,
    spelled,
)
from quality.bots.automerge.shell.signature.question import GITHUB
from quality.bots.automerge.shell.signature.speech import CONFIG, HOST
from quality.bots.automerge.triggers import CALLED, PULL_EVENTS
from quality.embedded.workflow import (
    POSIX_SHELLS,
    mapping_items,
    mapping_value,
)

FIX = (
    'put `[ "$(gh api "repos/$GITHUB_REPOSITORY/commits/$SHA" --jq .commit.verification.verified)" = true ] || exit 1`'
    ' in front of `gh pr merge --match-head-commit "$SHA"`, with `SHA: %s` under its `env:`'
)
TOKEN = ", and `GH_TOKEN: ${{ github.token }}` too, since nothing there sets a token"
LIMITS = "; a check counts only where bash or sh runs it, without GH_CONFIG_DIR and with no other GH_HOST than github.com"
DECLARE = ", and declare `sha: {type: string, required: true}` under the `inputs:` of %s, where whoever starts it names the commit, another workflow under its `with:`"
FETCH = (
    ", and name in `needs:` of its job one that fetches the commit first, with the number of the pull request for NUMBER: "
    "`head: {runs-on: ubuntu-latest, outputs: {sha: '${{ steps.head.outputs.sha }}'}, steps: [{id: head, "
    "env: {GH_TOKEN: '${{ github.token }}', GH_REPO: '${{ github.repository }}'}, "
    'run: \'echo "sha=$(gh pr view NUMBER --json headRefOid --jq .headRefOid)" >> "$GITHUB_OUTPUT"\'}]}`'
)
OR = " || "
EXPRESSION = re.compile(r"\$\{\{ (.*) \}\}")
BY_HAND = "workflow_dispatch"
ASKED = (CALLED, BY_HAND)
INPUTS, INPUT = "inputs.", "inputs.sha"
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
    "push": PUSHED,
}
ONLY_IN = {
    "github.event.pull_request.": PULLS,
    **{f"github.event.{event}.": (event,) for event in (*RUNS_OF, "merge_group")},
    "github.event.sha": ("status",),
    **dict.fromkeys(("github.event.after", "github.event.head_commit."), ("push",)),
    "github.event.client_payload.": ("repository_dispatch",),
    "github.event.deployment.": ("deployment", "deployment_status"),
    "github.event.inputs.": (BY_HAND,),
    "inputs.": ASKED,
}
OF_EVENT = "github.event."
NOTHING_LEFT = "''"


def declaring(root, name: str) -> list:
    """
    Args:
        root: Root node of a workflow.
        name: The name of an input, in small letters.

    Returns:
        The events of it that declare the input.
    """
    started = mapping_value(root, "on")
    return [event for event in ASKED if name in {key.lower() for key, _value in mapping_items(mapping_value(mapping_value(started, event), "inputs"))}]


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
        of LAST stand behind the others, because they are never empty.
    """
    found = dict.fromkeys(HEADS[event] if event in HEADS else FETCHED for event in events)
    return [value for value in found if value not in LAST] + [value for value in LAST if value in found]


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
    declared = declaring(root, INPUT.removeprefix(INPUTS))
    asking = [f"`{event}`" for event in ASKED if event in missing and event not in declared]
    return FIX % value + terms + (DECLARE % " and ".join(asking) if asking else "") + (FETCH if FETCHED in value else "")


def terms_of(env: dict, shell: str | None) -> str:
    """
    Args:
        env: The variables the workflow, the job and the step set.
        shell: The step_shell() of the step.

    Returns:
        What the lines of FIX need in that step besides the commit.
    """
    token = "" if TOKENS & env.keys() else TOKEN
    counts = shell in POSIX_SHELLS and CONFIG not in env and (HOST not in env or env[HOST] == GITHUB)
    return token + ("" if counts else LIMITS)
