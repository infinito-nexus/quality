from dataclasses import dataclass

from quality.bots.automerge.conditions import (
    EMPTY,
    Cases,
    Facts,
    open_cases,
    pair,
    quoted,
)
from quality.embedded.workflow import (
    mapping_items,
    mapping_value,
    scalar,
    sequence_items,
)

PULL_EVENTS = ("pull_request", "pull_request_target")
DEFAULT_TYPES = ("opened", "synchronize", "reopened")
LABELED = "labeled"
LABEL_TYPES = (LABELED, "unlabeled")
OTHER = "*"
CALLED = "workflow_call"
UNKNOWN = ""
OPAQUE_EVENTS = frozenset({"issues", "discussion", "label", "repository_dispatch"})
MAIN_NAMES = ("main", "master")
TRIGGER_LIMIT = 50
EVENT_NAME = "github.event_name"
ACTION = "github.event.action"
LABEL_NAME = "github.event.label.name"
SENDERS = ("github.event.sender.login", "github.actor")
BASE = "github.event.pull_request.base.ref"
DEFAULT_BRANCH = "github.event.repository.default_branch"
RUNS = "runs"
LABEL = "label"
OPERATOR = "operator"


@dataclass(frozen=True)
class Trigger:
    """
    Args:
        event: The event of `on:`, UNKNOWN for one that is no pull request
            event and nobody can name.
        action: Its activity type, OTHER for any but the LABEL_TYPES, empty
            for other events than pull requests.
        based: The one of MAIN_NAMES that `branches:` allows as the base,
            empty when it allows another branch or a second one.
    """

    event: str
    action: str
    based: str

    def labeled(self) -> bool:
        return self.event in PULL_EVENTS and self.action == LABELED


ANY_START = (
    *(Trigger(event, action, "") for event in PULL_EVENTS for action in (*LABEL_TYPES, OTHER)),
    Trigger(UNKNOWN, "", ""),
)


def texts(node) -> list:
    """
    Returns:
        The text of a scalar node, or of every scalar of a sequence node.
    """
    single = scalar(node)
    values = [scalar(item) for item in sequence_items(node)] if single is None else [single]
    return [value for value in values if value is not None]


def events_of(root) -> list:
    """
    Args:
        root: Root node of a workflow.

    Returns:
        (name, node of its options, None without any) per event that starts
        it.
    """
    node = mapping_value(root, "on")
    return mapping_items(node) or [(name, None) for name in texts(node)]


def triggers(events: list) -> list:
    """
    Args:
        events: The events_of() a workflow.

    Returns:
        One Trigger per event and activity type that starts it; ANY_START
        when `on:` names none or more than TRIGGER_LIMIT.
    """
    found = [trigger for event, options in events for trigger in event_triggers(event, options)]
    return found if 0 < len(found) <= TRIGGER_LIMIT else list(ANY_START)


def event_triggers(event: str, options) -> list:
    if event == CALLED:
        return list(ANY_START)
    if event not in PULL_EVENTS:
        return [Trigger(event, "", "")]
    types = mapping_value(options, "types")
    branches = set(texts(mapping_value(options, "branches")))
    based = "".join(branches) if len(branches) == 1 and branches <= set(MAIN_NAMES) else ""
    return [Trigger(event, action, based) for action in dict.fromkeys(DEFAULT_TYPES if types is None else texts(types))]


def facts_of(trigger: Trigger, differ: frozenset) -> Facts:
    """
    Args:
        trigger: What starts the workflow.
        differ: Pairs of context paths or literals assumed to be unequal.

    Returns:
        What an `if:` of the workflow then knows. Only pull requests, issues
        and discussions are ever labeled, and repository_dispatch names its
        action itself.
    """
    if trigger.event == UNKNOWN:
        return Facts({}, differ.union(pair(EVENT_NAME, quoted(event)) for event in PULL_EVENTS))
    values = {EVENT_NAME: quoted(trigger.event)}
    if trigger.event in OPAQUE_EVENTS:
        return Facts(values, differ)
    if trigger.action not in LABEL_TYPES:
        values[LABEL_NAME] = EMPTY
    if trigger.action not in ("", OTHER):
        return Facts({**values, ACTION: quoted(trigger.action)}, differ)
    return Facts(values, differ.union(pair(ACTION, quoted(action)) for action in LABEL_TYPES))


def assumptions(label: str, operator: str) -> dict:
    """
    Args:
        label: The label that approves a merge.
        operator: The login of the one who may set it.

    Returns:
        Per check of a merge the pairs that differ when it fails: another
        label, another sender, and for each of MAIN_NAMES another base while
        that name is the default branch.
    """
    return {
        LABEL: frozenset({pair(LABEL_NAME, quoted(label))}),
        OPERATOR: frozenset(pair(sender, quoted(operator)) for sender in SENDERS),
        **{name: frozenset({pair(BASE, DEFAULT_BRANCH), pair(BASE, quoted(name))}) for name in MAIN_NAMES},
    }


class Starts:
    def __init__(self, root, checks: dict):
        """
        Args:
            root: Root node of a workflow.
            checks: The result of assumptions().
        """
        events = events_of(root)
        self.events = [name for name, _options in events]
        started = triggers(events)
        self.ways = [(trigger, RUNS) for trigger in started]
        self.ways += [(trigger, check) for trigger in started if trigger.labeled() for check in checks]
        self.cases = Cases([facts_of(trigger, checks[check] if check in checks else frozenset()) for trigger, check in self.ways])

    def open(self, condition: str) -> int:
        """
        Args:
            condition: The text of an `if:`, empty without one.

        Returns:
            The ways under which it can be true, one bit each: every start of
            the workflow, and every labeled one again with each check failing.
        """
        return open_cases(condition, self.cases)

    def named(self, mask: int) -> list:
        """
        Returns:
            (Trigger, RUNS or the check that fails) per bit of the mask.
        """
        return [way for place, way in enumerate(self.ways) if mask >> place & 1]

    def of(self, mask: int) -> list:
        """
        Returns:
            The names of the events in `on:` that lead there by a bit of the
            mask. One that calls the workflow always does.
        """
        reached = {CALLED, *(trigger.event for trigger, _check in self.named(mask))}
        return [name for name in self.events if name in reached]
