from functools import cached_property
from urllib.parse import quote

from quality.bots.github import read

CHECKS = "required_status_checks"
OFF = "off"
EVERYONE = "everyone"
APP_ACTOR = "Integration"
KEY_ACTOR = "DeployKey"
ANY_APP = -1
NO_CHECKS = "the default branch requires no status checks"
ADMIN_BYPASS = "branch protection lets an administrator merge without the required checks, and the merge may run as a user"
ACTOR_BYPASS = "the merging app or user may bypass the ruleset with the required checks"


def demands_of(checks: list | None, key: str) -> set:
    """
    Args:
        checks: Required checks as GitHub reports them.
        key: The field with the id of the app that has to report a check.

    Returns:
        (name, app) per check, None as the app when any may report it.
    """
    return {(check["context"], None if check.get(key) == ANY_APP else check.get(key)) for check in checks or ()}


def is_held(demand: tuple, held: set) -> bool:
    """
    Args:
        demand: One of demands_of().
        held: Demands that nobody can bypass.

    Returns:
        Whether a merge that meets those meets this one too: a check from
        another app is another check.
    """
    name, app = demand
    return any(other == name and app in (None, source) for other, source in held)


class Branch:
    def __init__(self, github, slug: str, name: str):
        """
        Args:
            github: The GitHub client.
            slug: OWNER/NAME.
            name: The default branch.
        """
        self.github = github
        self.base = f"/repos/{slug}"
        self.path = quote(name, safe="")

    @cached_property
    def classic(self) -> tuple:
        """
        Returns:
            (document, reason) of the branch with its branch protection.
        """
        return read(self.github, f"{self.base}/branches/{self.path}")

    @cached_property
    def rules(self) -> tuple:
        """
        Returns:
            (rules, reason): every ruleset rule that applies to the branch.
        """
        return read(self.github, f"{self.base}/rules/branches/{self.path}?per_page=100")

    def protected(self) -> tuple:
        """
        Returns:
            (covered, reason): whether branch protection or a ruleset covers
            the branch, or why that cannot be told.
        """
        document, reason = self.classic
        if document is not None and document.get("protected"):
            return True, None
        rules, refused = self.rules
        return (True, None) if rules else (False, reason or refused)

    def enforcement(self) -> tuple:
        """
        Returns:
            (level, demands): whom branch protection binds with its required
            checks, `everyone` or `non_admins`, and the demands_of() these
            checks; none without required checks.
        """
        document, _reason = self.classic
        checks = ((document or {}).get("protection") or {}).get(CHECKS) or {}
        level = checks.get("enforcement_level")
        demands = demands_of(checks.get("checks"), "app_id")
        demands |= {(name, None) for name in checks.get("contexts") or () if name not in dict(demands)}
        return level, set() if level == OFF else demands

    def rulesets(self) -> dict:
        """
        Returns:
            The id of each ruleset that requires a status check to the
            demands_of() the checks it requires.
        """
        found = {}
        for rule in self.rules[0] or []:
            demands = demands_of((rule.get("parameters") or {}).get(CHECKS), "integration_id")
            if rule.get("type") == CHECKS and demands:
                found.setdefault(rule["ruleset_id"], set()).update(demands)
        return found

    def problems(self, user: bool) -> tuple:
        """
        Args:
            user: True when a workflow may merge as a user, False when it
                merges only as an app.

        Returns:
            (problems, reasons): why GitHub would let the merge pass before
            the checks of its head did, and why something cannot be told. A
            check the merge may bypass in one place is no problem while
            another place that binds it requires the same check.
        """
        places, refused = self.places(user)
        if not any(demands for _problem, demands in places):
            return ([], refused) if refused else ([NO_CHECKS], [])
        held = set().union(*(demands for problem, demands in places if problem is None))
        loose = [problem for problem, demands in places if problem is not None and not all(is_held(demand, held) for demand in demands)]
        return list(dict.fromkeys(loose)), refused

    def places(self, user: bool) -> tuple:
        """
        Args:
            user: As in problems().

        Returns:
            (places, reasons): per place that requires checks why the merge
            may bypass them there, None when it may not, and the demands_of()
            the checks; and why something cannot be told.
        """
        level, checks = self.enforcement()
        refused = [reason for _document, reason in (self.classic, self.rules) if reason]
        places = [(ADMIN_BYPASS if user and level != EVERYONE else None, checks)]
        for ruleset, demands in self.rulesets().items():
            bypassed, reason = self.bypassed(ruleset, user)
            refused += [reason] if reason else []
            places.append((ACTOR_BYPASS if bypassed else None, demands))
        return places, refused

    def bypassed(self, ruleset: int, user: bool) -> tuple:
        document, reason = read(self.github, f"{self.base}/rulesets/{ruleset}")
        if document is None:
            return False, reason
        if document.get("bypass_actors") is None:
            return False, f"GitHub shows the bypass actors of ruleset {ruleset} only to a token with write access"
        kinds = {actor.get("actor_type") for actor in document["bypass_actors"]} - {KEY_ACTOR}
        return bool(kinds if user else kinds & {APP_ACTOR}), None
