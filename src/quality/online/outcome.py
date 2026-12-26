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
from quality.limit.board import BOARD
from quality.online.client import Client, Cut, bounds_of, sweep
from quality.online.images import digest_judge, digest_places, image_judge, image_places
from quality.online.links import link_judge, link_places
from quality.online.network import Network, Unanswered, proxied, system_network
from quality.online.scope import Scope, scope_of, sides_of
from quality.optout import ONLINE
from quality.repo import Repo
from quality.ruledata import (
    RuleData,
    load,
    locate,
    require,
    rule_bindings,
)
from quality.suppress import split_nocheck
from quality.waivers import side_entries

CANARIES = "canaries"
NOT_ASKED = "asked only with quality check --online"
BEHIND_PROXY = "a proxy is set, and behind it nothing can check which address a request reaches"
NO_CERTIFICATES = "the trusted certificates of this machine cannot be read"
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
class Requests:
    """
    Args:
        data: Rule data with the --rule selection.
        bindings: The binding of each selected rule whose enforcer holds
            `online` settings.
        network: See opened().
        repo: The repository under check, None where no request may leave.
        sides: See sides_of(), None where no request may leave.
    """

    data: RuleData
    bindings: list
    network: Network | str
    repo: Repo | None
    sides: tuple | None


def prepared(online: bool, options, environ: dict) -> Requests:
    """
    Args:
        online: Whether --online is given.
        options: The Options of the run.
        environ: The caller's environment.

    Returns:
        What the run may ask for, read before the check without requests
        starts, so both look at the same files.

    Raises:
        QualityError: There is no repository.
    """
    data = load(locate(options.rules)).select(options.selected)
    active = [rule for rule in data.rules if data.runs(rule) and isinstance(rule.enforcer, dict)]
    bindings = [binding for rule in active for binding in rule_bindings(rule, data.kinds) if ONLINE in binding.settings]
    network = opened(online, environ)
    if isinstance(network, str) or not bindings:
        return Requests(data, bindings, network, None, None)
    repo = open_repository(options.cwd, data.limit("git_timeout"), validated_path(environ), environ)
    return Requests(data, bindings, network, repo, sides_of(repo, options))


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
    if proxied(environ):
        return BEHIND_PROXY
    try:
        return system_network(environ)
    except OSError:
        return NO_CERTIFICATES


def online_outcome(outcome, requests: Requests):
    """
    Args:
        outcome: The Outcome of the check without requests.
        requests: See prepared().

    Returns:
        The outcome with the findings of the online rules, the waivers that
        kept a target from being asked for, and a not_covered note for all
        that got no answer: per rule without a network, else per host.
    """
    if isinstance(requests.network, str):
        return replace(outcome, notes=[*outcome.notes, *(not_covered(binding.rule.id, CHECKS[binding.settings["builtin"]].noun, requests.network) for binding in requests.bindings)])
    if not requests.bindings:
        return outcome
    with Scratch("quality-", None) as scratch:
        scope = scope_of(requests.repo, requests.data, requests.sides, scratch)
        for binding in requests.bindings:
            with BOARD.rule(binding.rule.id):
                outcome = with_answers(outcome, binding, scope, requests)
    return outcome


def with_answers(outcome, binding, scope: Scope, requests: Requests):
    check = CHECKS[binding.settings["builtin"]]
    asked, ignored, nocheck, failed = asked_places(check, binding, scope, requests.data)
    hits, notes = answered(check, binding, asked, requests.network)
    listed = [entry.public() for entry in outcome.ignored]
    return replace(
        outcome,
        findings=[*outcome.findings, *hits],
        notes=[*outcome.notes, *failed, *notes],
        ignored=[*outcome.ignored, *(entry for entry in ignored if entry.public() not in listed)],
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
        then the ignore entries and nochecks that cover others and a note
        per such side that cannot be read, which holds no target then.
    """
    _, entries = side_entries(data, scope.head)
    kept, ignored, nocheck = unwaived(check, binding, scope.head, scope.paths, entries)
    known, failed = set(), []
    for parent in scope.parents:
        try:
            before, _, _ = unwaived(check, binding, parent, parent.paths(), [*entries, *parent_entries(data, parent)])
            known |= {place.target for place, _ in before}
        except QualityError as error:
            failed.append(f"base side failed, so every target of {binding.rule.id} counts as new: {error}")
    return [(place, hit) for place, hit in kept if place.target not in known], ignored, nocheck, failed


def parent_entries(data: RuleData, parent) -> list:
    try:
        return side_entries(data, parent)[1]
    except QualityError:
        return []


def unwaived(check: Check, binding, snapshot, paths: list, entries: list) -> tuple:
    files = [path for path in paths if not binding.rule.excludes(path)]
    places = check.places(Bound(binding, files, {}), snapshot)
    pairs = [(place, code_hit(binding.rule, place.path, place.line, "", snapshot)) for place in places]
    hits, ignored = split_ignored([hit for _, hit in pairs], entries, entries)
    hits, nocheck, _ = split_nocheck(hits, snapshot, None)
    left = {id(hit) for hit in hits}
    return [(place, hit) for place, hit in pairs if id(hit) in left], ignored, nocheck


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
    settings = binding.settings[ONLINE]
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
