from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace

from quality import QualityError
from quality.adapters.base import Bound
from quality.agent.scratch import Scratch
from quality.bots.catalogue import not_covered, rule_note
from quality.environment import open_repository, validated_path
from quality.gate import code_hit
from quality.ignorefile import split_ignored
from quality.online.client import Client, Cut, bounds_of, sweep
from quality.online.images import digest_judge, digest_places, image_judge, image_places
from quality.online.links import link_judge, link_places
from quality.online.network import Network, Unanswered, proxied, system_network
from quality.online.scope import Scope, scope_of
from quality.ruledata import RuleData, load, locate, require, rule_bindings
from quality.suppress import split_nocheck
from quality.waivers import side_entries

TIER = "online"
SETTINGS = "online"
CANARIES = "canaries"
NOT_ASKED = "asked only with quality check --online"
BEHIND_PROXY = "a proxy is set, and behind it nothing can check which address a request reaches"
NO_NETWORK = "no network, since none of the canary hosts answers"


@dataclass(frozen=True)
class Check:
    """
    Args:
        noun: What it asks about, for the notes.
        places: Function (bound rule, snapshot) to the Places in the files
            of the rule.
        judge: Function (client, bound rule) to the function that judges
            one target, see sweep().
    """

    noun: str
    places: Callable
    judge: Callable


CHECKS = {
    "unreachable-url": Check("links", link_places, link_judge),
    "image-missing": Check("images", image_places, image_judge),
    "image-pin-class": Check("digests", digest_places, digest_judge),
}


@dataclass(frozen=True, eq=False)
class OnlineRules:
    """
    Args:
        data: Rule data with the --rule selection.
        bindings: The binding of each selected rule whose enforcer holds
            `online` settings.
    """

    data: RuleData
    bindings: list

    def offline_ids(self) -> list:
        """
        Returns:
            The ids of the selected rules a check without requests may run,
            so it never calls a waiver of an online rule stale.
        """
        return [rule.id for rule in self.data.rules if self.data.runs(rule) and rule.tier != TIER]


def online_rules(rules: str | None, selected: list | None) -> OnlineRules:
    """
    Args:
        rules: The --rules value, or None for the packaged rule data.
        selected: The --rule values, or None.

    Returns:
        The rules that send requests.
    """
    data = load(locate(rules)).select(selected)
    active = [rule for rule in data.rules if data.runs(rule) and isinstance(rule.enforcer, dict)]
    return OnlineRules(data, [binding for rule in active for binding in rule_bindings(rule, data.kinds) if SETTINGS in binding.settings])


def opened(online: bool, environ: dict) -> Network | str:
    """
    Args:
        online: Whether --online is given.
        environ: The caller's environment.

    Returns:
        The network, or why no request may leave.
    """
    if not online:
        return NOT_ASKED
    return BEHIND_PROXY if proxied(environ) else system_network(environ)


def online_outcome(outcome, rules: OnlineRules, options, network: Network | str, environ: dict):
    """
    Args:
        outcome: The Outcome of the check without requests.
        rules: The rules that send requests.
        options: The Options of that check.
        network: See opened().
        environ: The caller's environment.

    Returns:
        The outcome with the findings of those rules, the waivers that kept
        a target from being asked for, and a not_covered note for all that
        got no answer: per rule without a network, else per host.
    """
    if isinstance(network, str):
        return replace(outcome, notes=[*outcome.notes, *(not_covered(binding.rule.id, CHECKS[binding.settings["builtin"]].noun, network) for binding in rules.bindings)])
    if not rules.bindings:
        return outcome
    data = rules.data
    repo = open_repository(options.cwd, data.limit("git_timeout"), validated_path(environ), environ)
    with Scratch("quality-", None) as scratch:
        scope = scope_of(repo, data, options, scratch)
        for binding in rules.bindings:
            outcome = with_answers(outcome, binding, scope, data, network)
    return outcome


def with_answers(outcome, binding, scope: Scope, data: RuleData, network: Network):
    check = CHECKS[binding.settings["builtin"]]
    asked, ignored, nocheck = asked_places(check, binding, scope, data)
    hits, notes = answered(check, binding, asked, network)
    return replace(
        outcome,
        findings=[*outcome.findings, *hits],
        notes=[*outcome.notes, *notes],
        ignored=[*outcome.ignored, *(entry for entry in ignored if entry not in outcome.ignored)],
        nocheck=[*outcome.nocheck, *(line for line in nocheck if line not in outcome.nocheck)],
    )


def asked_places(check: Check, binding, scope: Scope, data: RuleData) -> tuple:
    """
    Args:
        check: The check of the rule.
        binding: The rule's binding.
        scope: What the run looks at.
        data: Rule data of the run.

    Returns:
        The (Place, finding) pairs to ask for, no waiver covering them and
        no side the change starts from holding their target without one,
        then the ignore entries and nochecks that cover others.
    """
    _, entries = side_entries(data, scope.head)
    kept, ignored, nocheck = unwaived(check, binding, scope.head, scope.paths, entries)
    known = set()
    for parent in scope.parents:
        before, _, _ = unwaived(check, binding, parent, parent.paths(), [*entries, *parent_entries(data, parent)])
        known |= {place.target for place, _ in before}
    return [(place, hit) for place, hit in kept if place.target not in known], ignored, nocheck


def parent_entries(data: RuleData, parent) -> list:
    try:
        return side_entries(data, parent)[1]
    except QualityError:
        return []


def unwaived(check: Check, binding, snapshot, paths: list, entries: list) -> tuple:
    files = [path for path in paths if not binding.rule.excludes(path)]
    places = check.places(Bound(binding, files, {}), snapshot)
    hits = {row: code_hit(binding.rule, *row, "", snapshot) for row in dict.fromkeys((place.path, place.line) for place in places)}
    kept, ignored = split_ignored(list(hits.values()), entries, entries)
    kept, nocheck, _ = split_nocheck(kept, snapshot, None)
    left = {(hit.path, hit.line): hit for hit in kept}
    return [(place, left[place.path, place.line]) for place in places if (place.path, place.line) in left], ignored, nocheck


def answered(check: Check, binding, asked: list, network: Network) -> tuple:
    """
    Args:
        check: The check of the rule.
        binding: The rule's binding.
        asked: (Place, finding) pairs.
        network: The network.

    Returns:
        One finding per line that holds a target judged False, and the
        not_covered notes. Without a target nothing is sent.
    """
    if not asked:
        return [], []
    rule = binding.rule
    where = f"online settings of {rule.id}"
    settings = binding.settings[SETTINGS]
    client = Client(network, bounds_of(settings, where))
    if not client.connects(require(settings, CANARIES, where)):
        return [], [rule_note(rule.id, NO_NETWORK)]
    targets = {}
    for place, _ in asked:
        targets.setdefault(place.host, {})[place.target] = None
    answers = sweep(client, targets, check.judge(client, Bound(binding, [], {})))
    hits = {(hit.path, hit.line): hit for place, hit in asked if answers[place.target] is False}
    return list(hits.values()), unanswered_notes(rule.id, check.noun, targets, answers)


def unanswered_notes(rule_id: str, noun: str, targets: dict, answers: dict) -> list:
    """
    Args:
        rule_id: The rule.
        noun: What was asked for.
        targets: Host to its targets.
        answers: Target to the answer.

    Returns:
        One note per host and reason with the number of targets that stay
        unjudged, and one per bound that cut the run off.
    """
    counted = Counter()
    for host, asked in targets.items():
        reasons = [answers[target] for target in asked if isinstance(answers[target], Unanswered)]
        counted.update(("" if isinstance(reason, Cut) else host, str(reason)) for reason in reasons)
    return [
        not_covered(rule_id, host, f"{reason}: {count} {noun}") if host else rule_note(rule_id, f"{reason}: {count} {noun} not asked")
        for (host, reason), count in sorted(counted.items())
    ]
