import re
from dataclasses import dataclass, replace
from functools import cache
from urllib.parse import quote

from quality.bots.agents.rubyglob import ruby_spec
from quality.bots.agents.switch import MERGE, REMOVAL
from quality.bots.github import read, read_all, readable
from quality.bots.protection import KEY_ACTOR
from quality.ruledata import require

PULL = "pull_request"
FORCE = "non_fast_forward"
DELETION = "deletion"
UPDATE = "update"
CREATION = "creation"
MAIN_LOCKS = {
    UPDATE: "takes a merge from everybody who may push",
    PULL: "takes a push without a pull request",
    FORCE: "takes a forced push",
    DELETION: "can be deleted by a push",
}
BRANCH_LOCKS = {FORCE: "takes a forced push from everybody who may push", DELETION: "can be deleted by everybody who may push"}
TAG_LOCKS = {
    CREATION: "can be set by everybody who may push",
    UPDATE: "can be moved to another commit",
    DELETION: "can be deleted",
}
PASSED = "can be changed past its lock by an account that .quality/agents.yml does not name under spared"
ADMINISTRATORS = "branch protection lets every administrator push; a ruleset binds them too"
VERSION_TAG = re.compile(r"refs/tags/v(\d+)")
AHEAD = 20
HEAD = "refs/heads/"
RELEASE = f"{HEAD}release/"
FREE_REFS = (f"{HEAD}dependabot/**/*", f"{HEAD}update/**/*")
EVERY_REF = "~ALL"
FULL = "refs/"
ACTIVE = "active"
BRANCH = "branch"
TAG = "tag"
PERSON = "User"
APP = "Integration"
BOT = "[bot]"
IN_PULLS_ONLY = "pull_request"
NOT_FOUND = 404
UNPROTECTED = "Branch not protected"


@dataclass(frozen=True)
class Place:
    """
    Args:
        locks: The keys of MAIN_LOCKS, BRANCH_LOCKS or TAG_LOCKS that a
            ruleset or the branch protection holds.
        spares: Whether an account the repository does not name may pass
            them, None when unknown.
        why: Why that is unknown, else None.
    """

    locks: frozenset
    spares: bool | None
    why: str | None


@dataclass(frozen=True)
class Group:
    """
    Args:
        path: The page of the repository that lists its refs.
        noun: What a finding calls one of them.
        plural: What a note calls them.
        target: The target of the rulesets for them.
        prefix: What their full refs start with.
        locks: Each lock they need to what can happen without it.
    """

    path: str
    noun: str
    plural: str
    target: str
    prefix: str
    locks: dict


RELEASES = Group("branches", "a release branch", "release branches", BRANCH, HEAD, MAIN_LOCKS)
BRANCHES = Group("branches", "a branch", "other branches", BRANCH, HEAD, BRANCH_LOCKS)
TAGS = Group("tags", "a version tag", "version tags", TAG, "refs/tags/", TAG_LOCKS)


def needed(locks: dict, opened: dict) -> dict:
    """
    Args:
        locks: MAIN_LOCKS, BRANCH_LOCKS or TAG_LOCKS.
        opened: The open_locks of the repository.

    Returns:
        The locks without those it leaves open: MERGE for whoever may
        merge into a branch, REMOVAL for the deletion of a branch that is
        neither the default one nor a release branch.
    """
    left = {UPDATE} if MERGE in opened and locks is MAIN_LOCKS else {DELETION} if REMOVAL in opened and locks is BRANCH_LOCKS else set()
    return {lock: problem for lock, problem in locks.items() if lock not in left}


def held_by(places: list, spares: bool | None) -> set:
    return set().union(*(place.locks for place in places if place.spares is spares))


def judged(places: list, locks: dict) -> tuple:
    """
    Args:
        places: Every Place that applies to a branch or a tag.
        locks: MAIN_LOCKS, BRANCH_LOCKS or TAG_LOCKS.

    Returns:
        (problems, reasons): what can happen to it, and why it is unknown
        whether a lock binds everybody.
    """
    firm, loose, dark = (held_by(places, spares) & set(locks) for spares in (False, True, None))
    problems = [problem for lock, problem in locks.items() if lock not in firm | loose | dark]
    problems += [PASSED] if loose - firm - dark else []
    return problems, list(dict.fromkeys(place.why for place in places if place.why and place.locks & set(locks) - firm))


def kinds_of(rules: list, follows: bool) -> set:
    """
    Args:
        rules: Rules of one ruleset as GitHub reports them.
        follows: Whether they are for the branches of a fork.

    Returns:
        Their types. An UPDATE that lets a fork take over what changes in
        the repository it comes from still stops every push.
    """
    following = {UPDATE} if follows and any((rule.get("parameters") or {}).get("update_allows_fetch_and_merge") for rule in rules) else set()
    return {rule.get("type") for rule in rules} - following | ({PULL, FORCE} if following else set())


def held_locks(kinds: set, locks: dict) -> frozenset:
    """
    Args:
        kinds: The types of the rules of one ruleset.
        locks: MAIN_LOCKS, BRANCH_LOCKS or TAG_LOCKS.

    Returns:
        The locks they hold. Where nobody may update a branch, nobody pushes
        to it either.
    """
    return frozenset((kinds | {PULL, FORCE} if UPDATE in kinds else kinds) & set(locks))


def classic_places(protection: dict, spared, fork: bool) -> list:
    """
    Args:
        protection: The branch protection as GitHub reports it.
        spared: Logins that may pass the locks, in lower case.
        fork: Whether the repository is a fork.

    Returns:
        A Place per lock it holds. The people, teams and apps it excuses
        from pull requests still cannot force a push or delete the branch.
        Its list of who may push binds no administrator, and GitHub does not
        say here who is one.
    """
    admins = not switched_on(protection, "enforce_admins")
    reviews = protection.get("required_pull_request_reviews") or {}
    limits = protection.get("restrictions")
    pushing = [Place(frozenset({UPDATE, PULL, FORCE}), *((True, None) if admins or strangers(limits, spared) else (None, ADMINISTRATORS)))]
    held = [
        ({PULL, FORCE, DELETION}, switched_on(protection, "lock_branch"), False),
        ({UPDATE}, switched_on(protection, "lock_branch") and not (fork and switched_on(protection, "allow_fork_syncing")), False),
        ({PULL}, "required_pull_request_reviews" in protection, strangers(reviews.get("bypass_pull_request_allowances"), spared)),
        ({FORCE}, not switched_on(protection, "allow_force_pushes"), False),
        ({DELETION}, not switched_on(protection, "allow_deletions"), False),
    ]
    return (pushing if limits else []) + [Place(frozenset(locks), admins or excused, None) for locks, holds, excused in held if holds]


def strangers(allowed: dict | None, spared) -> bool:
    lists = allowed or {}
    logins = [user["login"] for user in lists.get("users") or []] + [f"{app['slug']}{BOT}" for app in lists.get("apps") or []]
    return bool(lists.get("teams")) or any(login.lower() not in spared for login in logins)


def switched_on(protection: dict, key: str) -> bool:
    return bool((protection.get(key) or {}).get("enabled"))


def applies(ruleset: dict, ref: str) -> bool:
    """
    Args:
        ruleset: A ruleset as GitHub reports it.
        ref: A full ref such as refs/tags/v1.0.0.

    Returns:
        Whether its conditions select the ref.
    """
    names = (ruleset.get("conditions") or {}).get("ref_name") or {}
    included, excluded = (selected(names.get(key) or [], ref) for key in ("include", "exclude"))
    return included and not excluded


def selected(patterns, ref: str) -> bool:
    """
    Args:
        patterns: Patterns of a ruleset or of FREE_REFS.
        ref: A full ref.

    Returns:
        Whether one of them selects it, read like GitHub does, by Ruby's
        fnmatch with FNM_PATHNAME: a `**` at the end stays in one level. One
        that is no full ref selects none.
    """
    return EVERY_REF in patterns or ruby_spec([pattern for pattern in patterns if pattern.startswith(FULL)]).naming(ref) != 0


def passing(ruleset: dict, harmless: tuple) -> set:
    """
    Args:
        ruleset: A ruleset as GitHub reports it.
        harmless: The bypass modes that do not pass the lock.

    Returns:
        The type and id of each actor that may pass it. A deploy key is no
        account.
    """
    actors = [actor for actor in ruleset["bypass_actors"] if actor.get("bypass_mode") not in harmless]
    return {(actor.get("actor_type"), actor.get("actor_id")) for actor in actors if actor.get("actor_type") != KEY_ACTOR}


def first_faults(held: list, refs: list, group: Group) -> tuple:
    """
    Args:
        held: (ruleset, its Places) per ruleset.
        refs: Full refs of the group.
        group: RELEASES, BRANCHES or TAGS.

    Returns:
        (named, reasons): each problem of judged() to the first ref it is
        true for, and its reasons.
    """
    named, reasons = {}, {}
    for ref in refs:
        problems, unknown = judged([place for ruleset, places in held if applies(ruleset, ref) for place in places], group.locks)
        reasons.update(dict.fromkeys(unknown))
        for problem in problems:
            named.setdefault(problem, ref.removeprefix(group.prefix))
    return named, list(reasons)


class Locks:
    def __init__(self, github, remote, agents):
        """
        Args:
            github: The GitHub client.
            remote: The repository as GitHub reports it.
            agents: The Agents of the repository.
        """
        self.github = github
        self.base = f"/repos/{remote.slug}"
        self.name = remote.branch
        self.path = quote(remote.branch, safe="")
        self.fork = require(remote.document, "fork", f"GET {self.base}")
        self.spared = tuple(agents.spared)
        self.free = (*FREE_REFS, *agents.free_refs)
        self.main_locks = needed(MAIN_LOCKS, agents.open_locks)
        self.groups = [replace(group, locks=needed(group.locks, agents.open_locks)) for group in (RELEASES, BRANCHES, TAGS)]
        self.ruleset = cache(self.read_ruleset)
        self.rulesets = cache(self.read_rulesets)
        self.accounts = cache(self.read_accounts)

    def results(self) -> tuple:
        """
        Returns:
            (problems, uncovered): (path, problem) per way in which somebody
            the repository does not name changes a branch or a version tag,
            and (where, reason) per lock that cannot be told.
        """
        problems, reasons = self.main_problems()
        found, uncovered = [(f"tree/{self.name}", problem) for problem in problems], [(self.name, reason) for reason in reasons]
        heads, unread = self.heads()
        uncovered += [("branches", reason) for reason in unread]
        tags, unread = self.tags()
        uncovered += [(TAGS.plural, reason) for reason in unread]
        belonging = ([ref for ref in heads if ref.startswith(RELEASE)], self.locked(heads), tags)
        for group, refs in zip(self.groups, belonging, strict=True):
            problems, reasons = self.group_problems(group, refs)
            found += [(group.path, problem) for problem in problems]
            uncovered += [(group.plural, reason) for reason in reasons]
        return found, uncovered

    def heads(self) -> tuple:
        """
        Returns:
            (refs, reasons): every branch but the default one, or why GitHub
            does not list them.
        """
        listed, reason = read_all(self.github, f"{self.base}/branches", list)
        return [f"{HEAD}{branch['name']}" for branch in listed or [] if branch["name"] != self.name], [reason] if reason else []

    def tags(self) -> tuple:
        """
        Returns:
            (refs, reasons): every version tag that is not free and, where
            there is one, coming() after the newest; or why GitHub does not
            list them.
        """
        refs, reason = read(self.github, f"{self.base}/git/matching-refs/tags/v?per_page=100")
        kept = self.locked([ref["ref"] for ref in refs or []])
        found = {ref: int(match[1]) for ref in kept if (match := VERSION_TAG.match(ref))}
        return [*found, *(self.coming(max(found.values())) if found else [])], [reason] if reason else []

    def coming(self, newest: int) -> list:
        """
        Args:
            newest: A major version.

        Returns:
            The first of the AHEAD major versions after it that is not free.
        """
        return self.locked([f"{TAGS.prefix}v{newest + step}.0.0" for step in range(1, AHEAD + 1)])[:1]

    def locked(self, refs: list) -> list:
        return [ref for ref in refs if not ref.startswith(RELEASE) and not selected(self.free, ref)]

    def main_problems(self) -> tuple:
        """
        Returns:
            (problems, reasons) of the default branch. Its branch protection
            is read only when the rulesets leave something open, since GitHub
            shows it to an administrator alone.
        """
        places, reason = self.ruled()
        if reason is None and set(self.main_locks) <= held_by(places, False):
            return [], []
        classic, refused = self.protected()
        unread = [why for why in (reason, refused) if why]
        return ([], unread) if unread else judged(places + classic, self.main_locks)

    def ruled(self) -> tuple:
        """
        Returns:
            (places, reason): the places() of each ruleset for the default
            branch, or why the rules cannot be read.
        """
        listed, reason = read_all(self.github, f"{self.base}/rules/branches/{self.path}", list)
        rules = {}
        for rule in listed or []:
            rules.setdefault(rule["ruleset_id"], []).append(rule)
        places = []
        for number, held in rules.items():
            locks = held_locks(kinds_of(held, self.fork), self.main_locks)
            places += self.places(*self.ruleset(number), locks) if locks else []
        return places, reason

    def places(self, ruleset: dict | None, unread: str | None, locks: frozenset) -> list:
        """
        Args:
            ruleset: A ruleset as GitHub reports it, None when it does not.
            unread: Why it does not, else None.
            locks: The locks it holds.

        Returns:
            A Place for the merges it stops, which an actor that may pass it
            only in a pull request passes too, and one for its other locks.
        """
        merges = locks & {UPDATE} if PULL in locks else frozenset()
        groups = ((merges, ()), (locks - merges, (IN_PULLS_ONLY,)))
        return [Place(group, *((None, unread) if unread else self.sparing(ruleset, harmless))) for group, harmless in groups if group]

    def sparing(self, ruleset: dict, harmless: tuple) -> tuple:
        """
        Args:
            ruleset: A ruleset as GitHub reports it.
            harmless: The bypass modes that do not pass the lock.

        Returns:
            (spares, why) of a Place for it.
        """
        if ruleset.get("bypass_actors") is None:
            return None, f"GitHub shows the bypass actors of ruleset {ruleset['id']} only to a token with write access"
        named = passing(ruleset, harmless)
        if any(kind not in (PERSON, APP) for kind, _number in named):
            return True, None
        known, reason = self.accounts() if named else (set(), None)
        return (None, reason) if reason else (not named <= known, None)

    def read_accounts(self) -> tuple:
        """
        Returns:
            (actors, reason): the type and id by which a ruleset names each
            spared account, an app's login ending in BOT, or why GitHub
            does not tell one.
        """
        known = set()
        for login in self.spared:
            name = quote(login.removesuffix(BOT), safe="")
            kind, path = (APP, f"/apps/{name}") if login.endswith(BOT) else (PERSON, f"/users/{name}")
            account, reason = read(self.github, path)
            if reason:
                return set(), reason
            known.add((kind, account["id"]))
        return known, None

    def read_ruleset(self, number: int) -> tuple:
        return read(self.github, f"{self.base}/rulesets/{number}")

    def protected(self) -> tuple:
        """
        Returns:
            (places, reason): the classic_places() of the branch protection,
            none without one, or why it cannot be read.
        """
        path = f"{self.base}/branches/{self.path}"
        document, reason = read(self.github, path)
        if reason or not document.get("protected"):
            return [], reason
        response = self.github.get(f"{path}/protection")
        if response.status == NOT_FOUND and (response.document() or {}).get("message") == UNPROTECTED:
            return [], None
        protection, reason = readable(response, f"{path}/protection")
        return ([], reason) if reason else (classic_places(protection, self.spared, self.fork), None)

    def group_problems(self, group: Group, refs: list) -> tuple:
        """
        Args:
            group: RELEASES, BRANCHES or TAGS.
            refs: The full refs of the repository that belong to it.

        Returns:
            (problems, reasons) as judged() returns them, each once with the
            first ref it is true for. While a ruleset is unread a problem
            is only unknown.
        """
        if not refs:
            return [], []
        rulesets, unread = self.rulesets(group.target)
        follows = self.fork and group.target == BRANCH
        held = [(ruleset, self.places(ruleset, None, held_locks(kinds_of(ruleset.get("rules") or [], follows), group.locks))) for ruleset in rulesets]
        named, reasons = first_faults(held, refs, group)
        if unread and (named or reasons):
            return [], [*unread, *reasons]
        return [f"{group.noun} such as {name} {problem}" for problem, name in named.items()], reasons

    def read_rulesets(self, target: str) -> tuple:
        """
        Args:
            target: BRANCH or TAG.

        Returns:
            (rulesets, reasons): every active ruleset for it with its
            conditions and rules, and why one cannot be read.
        """
        listed, reason = read_all(self.github, f"{self.base}/rulesets", list)
        if reason:
            return [], [reason]
        numbers = [ruleset["id"] for ruleset in listed if ruleset.get("target") == target and ruleset.get("enforcement") == ACTIVE]
        answers = [self.ruleset(number) for number in numbers]
        return [document for document, _why in answers if document], [why for _document, why in answers if why]
