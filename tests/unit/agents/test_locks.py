import pytest

from quality.bots.agents.locks import ADMINISTRATORS, PASSED
from quality.bots.agents.switch import Agents
from tests.unit.agents.support import FORBIDDEN, answer, asked, excepting

RULE = "repo.agents.branch-lock"
BRANCH = "/branches/main"
PROTECTION = "/branches/main/protection"
RULES = "/rules/branches/main?per_page=100&page=1"
HEADS = "/branches?per_page=100&page=1"
TAGS = "/git/matching-refs/tags/v?per_page=100"
RULESETS = "/rulesets?per_page=100&page=1"
MERGED = ("tree/main", "takes a merge from everybody who may push")
PUSHED = ("tree/main", "takes a push without a pull request")
FORCED = ("tree/main", "takes a forced push")
DELETED = ("tree/main", "can be deleted by a push")
BYPASSED = ("tree/main", PASSED)
SET_TAG = ("tags", "a version tag such as v1.0.0 can be set by everybody who may push")
MOVED_TAG = ("tags", "a version tag such as v1.0.0 can be moved to another commit")
LOST_TAG = ("tags", "a version tag such as v1.0.0 can be deleted")
BYPASSED_TAG = ("tags", f"a version tag such as v1.0.0 {PASSED}")
OVERWRITTEN = "takes a forced push from everybody who may push"
REMOVED = "can be deleted by everybody who may push"
LOCKED = ("deletion", "non_fast_forward", "pull_request", "update")
TAG_LOCKED = ("creation", "update", "deletion")
NOTHING_ELSE = {TAGS: answer([]), HEADS: answer([{"name": "main"}])}
OPEN_BRANCH = {RULES: answer([]), BRANCH: answer({"protected": False})}
FORK = {"": answer({"visibility": "public", "default_branch": "main", "fork": True})}
FOLLOWING = {"update_allows_fetch_and_merge": True}
HIDDEN = "main: GitHub shows the bypass actors of ruleset 7 only to a token with write access"
NOBODY = excepting()
OCTOCAT = Agents({}, {"octocat": "merges and releases"}, {}, {})
MERGER = Agents({}, {"octocat": "releases", "merger[bot]": "merges what octocat approved"}, {}, {})
OPENED = Agents({}, {}, {}, {"merge": "an app merges", "branch-deletion": "a merged branch goes"})


def ruled(number: int, kinds: tuple, **fields) -> dict:
    """
    Args:
        number: Id of a ruleset for the default branch.
        kinds: The types of its rules.
        fields: What GitHub tells about it besides its id.

    Returns:
        The answers that tell about it.
    """
    rules = [{"type": kind, "ruleset_id": number} for kind in kinds]
    return {RULES: answer(rules), f"/rulesets/{number}": answer({"id": number, **fields})}


def actor(kind: str, mode: str) -> dict:
    return {"actor_id": 5, "actor_type": kind, "bypass_mode": mode}


def protection(**fields) -> dict:
    """
    Returns:
        A branch without rulesets that is read-only for everybody, its
        protection as GitHub shows it to an administrator.
    """
    document = {
        "required_pull_request_reviews": {"required_approving_review_count": 0},
        "lock_branch": {"enabled": True},
        "enforce_admins": {"enabled": True},
        "allow_force_pushes": {"enabled": False},
        "allow_deletions": {"enabled": False},
        "allow_fork_syncing": {"enabled": False},
    }
    kept = {key: value for key, value in {**document, **fields}.items() if value is not None}
    return {RULES: answer([]), BRANCH: answer({"protected": True}), PROTECTION: answer(kept)}


def branch(changes: dict, agents: Agents) -> tuple:
    found, notes, _paths = asked({**NOTHING_ELSE, **changes}, RULE, agents)
    return found, notes


def others(heads: tuple, tags: tuple, rulesets: list, agents: Agents) -> tuple:
    """
    Args:
        heads: The branches of the repository besides main.
        tags: Its tags that start with v.
        rulesets: Every ruleset of it, in full.
        agents: What .quality/agents.yml declares.

    Returns:
        The findings and notes on them, the default branch being locked.
    """
    listed = [{key: ruleset[key] for key in ("id", "target", "enforcement")} for ruleset in rulesets]
    changes = {
        **ruled(7, LOCKED, bypass_actors=[]),
        **{f"/rulesets/{ruleset['id']}": answer(ruleset) for ruleset in rulesets},
        HEADS: answer([{"name": name} for name in ("main", *heads)]),
        TAGS: answer([{"ref": f"refs/tags/{name}"} for name in tags]),
        RULESETS: answer(listed),
    }
    return branch(changes, agents)


def ruleset(number: int, target: str, kinds: tuple, include: list, **fields) -> dict:
    conditions = {"ref_name": {"include": include, "exclude": []}}
    rules = [{"type": kind} for kind in kinds]
    return {"id": number, "target": target, "enforcement": "active", "conditions": conditions, "rules": rules, "bypass_actors": [], **fields}


def test_branch_nobody_locked_takes_every_push():
    assert branch(OPEN_BRANCH, NOBODY) == ([MERGED, PUSHED, FORCED, DELETED], [])


@pytest.mark.parametrize(
    ("kinds", "problems"),
    [
        (LOCKED, []),
        (("update", "deletion"), []),
        (("deletion", "non_fast_forward", "pull_request"), [MERGED]),
        (("deletion", "non_fast_forward"), [MERGED, PUSHED]),
        (("pull_request", "required_status_checks"), [MERGED, FORCED, DELETED]),
        (("required_signatures",), [MERGED, PUSHED, FORCED, DELETED]),
    ],
)
def test_each_lock_the_rulesets_leave_out_is_reported(kinds: tuple, problems: list):
    assert branch({**OPEN_BRANCH, **ruled(7, kinds, bypass_actors=[])}, NOBODY) == (problems, [])


@pytest.mark.parametrize(
    ("kinds", "actors", "problems"),
    [
        (LOCKED, [actor("RepositoryRole", "always")], [BYPASSED]),
        (LOCKED, [actor("Integration", "always")], [BYPASSED]),
        (LOCKED, [actor("User", "exempt")], [BYPASSED]),
        (LOCKED, [actor("RepositoryRole", "pull_request")], [BYPASSED]),
        (LOCKED[:3], [actor("RepositoryRole", "pull_request")], [MERGED]),
        (LOCKED, [actor("DeployKey", "always")], []),
    ],
)
def test_lock_another_may_pass_is_reported(kinds: tuple, actors: list, problems: list):
    assert branch({**OPEN_BRANCH, **ruled(7, kinds, bypass_actors=actors)}, NOBODY) == (problems, [])


@pytest.mark.parametrize(
    ("actors", "account", "expected"),
    [
        ([actor("User", "always")], answer({"id": 5}), ([], [])),
        ([actor("User", "exempt")], answer({"id": 5}), ([], [])),
        ([actor("User", "always")], answer({"id": 6}), ([BYPASSED], [])),
        ([actor("Team", "always")], answer({"id": 5}), ([BYPASSED], [])),
        ([actor("User", "always"), actor("OrganizationAdmin", "always")], answer({"id": 5}), ([BYPASSED], [])),
        ([actor("User", "always")], {"status": 404, "body": {}}, ([], ["main: GitHub answered 404 for GET /users/octocat"])),
    ],
)
def test_only_the_account_the_repository_names_may_pass(actors: list, account: dict, expected: tuple):
    changes = {**OPEN_BRANCH, **ruled(7, LOCKED, bypass_actors=actors), "/users/octocat": account}
    assert branch(changes, OCTOCAT) == expected


@pytest.mark.parametrize(("kind", "number", "problems"), [("Integration", 5, []), ("User", 5, [BYPASSED]), ("Integration", 6, [BYPASSED])])
def test_app_is_named_by_its_bot_login_and_is_no_account_with_the_same_id(kind: str, number: int, problems: list):
    actors = [{"actor_type": kind, "actor_id": number, "bypass_mode": "always"}]
    changes = {**OPEN_BRANCH, **ruled(7, LOCKED, bypass_actors=actors), "/users/octocat": answer({"id": 6}), "/apps/merger": answer({"id": 5})}
    assert branch(changes, MERGER) == (problems, [])


def test_only_in_a_fork_an_update_rule_may_let_a_branch_follow_its_origin():
    changes = ruled(7, ("update", "deletion"), bypass_actors=[])
    rules = [{**rule, "parameters": FOLLOWING} if rule["type"] == "update" else rule for rule in changes[RULES]["body"]]
    assert branch({**OPEN_BRANCH, **changes, **FORK, RULES: answer(rules)}, NOBODY) == ([MERGED], [])
    assert branch({**OPEN_BRANCH, **changes, RULES: answer(rules)}, NOBODY) == ([], [])
    synced = protection(allow_fork_syncing={"enabled": True})
    assert branch({**synced, **FORK}, NOBODY) == ([MERGED], [])
    assert branch(synced, NOBODY) == ([], [])


def test_a_release_branch_of_a_fork_takes_a_merge_when_it_may_follow_its_origin():
    lock = ruleset(9, "branch", ("update", "deletion"), ["refs/heads/release/**/*"])
    lock["rules"] = [{**rule, "parameters": FOLLOWING} for rule in lock["rules"]]
    listed = {**ruled(7, LOCKED, bypass_actors=[]), HEADS: answer([{"name": "main"}, {"name": "release/v1"}]), RULESETS: answer([lock]), "/rulesets/9": answer(lock)}
    merged = ("branches", "a release branch such as release/v1 takes a merge from everybody who may push")
    assert branch({**listed, **FORK}, NOBODY) == ([merged], [])
    assert branch(listed, NOBODY) == ([], [])


def test_tag_of_a_fork_never_follows_its_origin():
    lock = ruleset(9, "tag", TAG_LOCKED, ["~ALL"])
    lock["rules"] = [{**rule, "parameters": FOLLOWING} for rule in lock["rules"]]
    listed = {TAGS: answer([{"ref": "refs/tags/v1.0.0"}]), RULESETS: answer([lock]), "/rulesets/9": answer(lock)}
    assert branch({**ruled(7, LOCKED, bypass_actors=[]), **FORK, **listed}, NOBODY) == ([], [])


def test_rules_and_branches_are_read_to_the_last_page():
    filled = [{"type": "creation", "ruleset_id": 6}] * 100
    changes = ruled(7, LOCKED, bypass_actors=[])
    pages = {**changes, RULES: answer(filled), RULES.replace("&page=1", "&page=2"): changes[RULES]}
    assert branch(pages, NOBODY) == ([], [])
    many = [{"name": "main"}, *({"name": f"update/{index}"} for index in range(99))]
    listed = {**changes, HEADS: answer(many), HEADS.replace("&page=1", "&page=2"): answer([{"name": "last"}]), RULESETS: answer([])}
    assert branch(listed, NOBODY)[0] == [("branches", f"a branch such as last {problem}") for problem in (OVERWRITTEN, REMOVED)]


def test_ruleset_github_refuses_is_no_lock_and_no_gap():
    refused = "GitHub answered 403 for GET /rulesets/"
    assert branch({**OPEN_BRANCH, **ruled(7, LOCKED), "/rulesets/7": FORBIDDEN}, NOBODY) == ([], [f"main: {refused}7"])
    listed = {HEADS: answer([{"name": "main"}, {"name": "shop"}]), RULESETS: answer([{"id": 9, "target": "branch", "enforcement": "active"}]), "/rulesets/9": FORBIDDEN}
    assert branch({**ruled(7, LOCKED, bypass_actors=[]), **listed}, NOBODY) == ([], [f"other branches: {refused}9"])


def test_second_ruleset_without_a_bypass_binds_everybody():
    first, second = ruled(7, LOCKED, bypass_actors=[actor("RepositoryRole", "always")]), ruled(8, LOCKED, bypass_actors=[])
    both = answer(first[RULES]["body"] + second[RULES]["body"])
    assert branch({**OPEN_BRANCH, **first, **second, RULES: both}, NOBODY) == ([], [])


def test_hidden_bypass_is_not_covered_while_a_missing_lock_is_still_reported():
    assert branch({**OPEN_BRANCH, **ruled(7, ("deletion",))}, NOBODY) == ([MERGED, PUSHED, FORCED], [HIDDEN])
    assert branch({**OPEN_BRANCH, **ruled(7, LOCKED)}, NOBODY) == ([], [HIDDEN])
    assert branch({**OPEN_BRANCH, **ruled(7, LOCKED, bypass_actors=None)}, NOBODY) == ([], [HIDDEN])


@pytest.mark.parametrize(
    ("fields", "problems"),
    [
        ({}, []),
        ({"lock_branch": None}, [MERGED]),
        ({"lock_branch": {"enabled": False}, "required_pull_request_reviews": None}, [MERGED, PUSHED]),
        ({"lock_branch": None, "allow_force_pushes": {"enabled": True}}, [MERGED, FORCED]),
        ({"lock_branch": None, "restrictions": {"users": [{"login": "somebody"}]}}, [BYPASSED]),
        ({"lock_branch": None, "restrictions": {"users": [], "apps": [{"slug": "robot"}]}}, [BYPASSED]),
        ({"lock_branch": None, "allow_deletions": {"enabled": True}}, [MERGED, DELETED]),
        ({"required_pull_request_reviews": None, "allow_force_pushes": {"enabled": True}, "allow_deletions": {"enabled": True}}, []),
        ({"enforce_admins": {"enabled": False}}, [BYPASSED]),
        ({"lock_branch": None, "required_pull_request_reviews": {"bypass_pull_request_allowances": {"teams": [{"slug": "all"}]}}}, [MERGED, BYPASSED]),
        ({"lock_branch": None, "required_pull_request_reviews": {"bypass_pull_request_allowances": {"users": []}}}, [MERGED]),
    ],
)
def test_branch_protection_is_judged_like_a_ruleset(fields: dict, problems: list):
    assert branch(protection(**fields), OCTOCAT) == (problems, [])


@pytest.mark.parametrize("people", [{}, {"users": [{"login": "Octocat"}], "apps": [{"slug": "merger"}]}])
def test_list_of_who_may_push_never_proves_that_administrators_cannot(people: dict):
    limited = {"lock_branch": None, "restrictions": {"users": [], "teams": [], "apps": [], **people}}
    assert branch(protection(**limited), MERGER) == ([], [f"main: {ADMINISTRATORS}"])
    assert branch(protection(**limited, required_pull_request_reviews=None, allow_deletions={"enabled": True}), MERGER) == ([DELETED], [f"main: {ADMINISTRATORS}"])


def test_protection_only_an_administrator_may_see_is_not_covered():
    refused = ["main: GitHub answered 403 for GET /branches/main/protection"]
    assert branch({**protection(), PROTECTION: FORBIDDEN}, NOBODY) == ([], refused)
    unseen = {"status": 404, "body": {"message": "Not Found"}}
    assert branch({**protection(), PROTECTION: unseen}, NOBODY) == ([], ["main: GitHub answered 404 for GET /branches/main/protection"])


def test_branch_only_rulesets_protect_has_no_protection_of_its_own():
    unprotected = {"status": 404, "body": {"message": "Branch not protected"}}
    changes = {BRANCH: answer({"protected": True}), PROTECTION: unprotected, **ruled(7, ("deletion",), bypass_actors=[])}
    assert branch(changes, NOBODY) == ([MERGED, PUSHED, FORCED], [])


def test_lists_github_refuses_are_not_covered():
    refused = [f"{name}: GitHub answered 403 for GET {path}" for name, path in (("main", "/rules/branches/main"), ("branches", "/branches"), ("version tags", "/git/matching-refs/tags/v"))]
    assert branch({**OPEN_BRANCH, RULES: FORBIDDEN, HEADS: FORBIDDEN, TAGS: FORBIDDEN}, NOBODY) == ([], refused)


def test_repository_without_a_commit_on_github_is_not_covered():
    empty = {"status": 409, "body": {"message": "Git Repository is empty."}}
    assert branch({**ruled(7, LOCKED, bypass_actors=[]), TAGS: empty}, NOBODY) == ([], ["version tags: GitHub answered 409 for GET /git/matching-refs/tags/v"])


@pytest.mark.parametrize(
    ("kinds", "include", "problems"),
    [
        (("non_fast_forward", "deletion"), ["~ALL"], []),
        (("non_fast_forward", "deletion"), ["refs/heads/feature/**/*"], []),
        (("non_fast_forward", "deletion"), ["refs/heads/feature/**"], []),
        (("non_fast_forward", "deletion"), ["refs/heads/**"], [OVERWRITTEN, REMOVED]),
        (("update", "deletion"), ["~ALL"], []),
        (("deletion",), ["~ALL"], [OVERWRITTEN]),
        (("non_fast_forward",), ["~ALL"], [REMOVED]),
        (("non_fast_forward", "deletion"), ["~DEFAULT_BRANCH"], [OVERWRITTEN, REMOVED]),
    ],
)
def test_every_branch_needs_a_lock_against_overwriting_and_deletion(kinds: tuple, include: list, problems: list):
    expected = [("branches", f"a branch such as feature/shop {problem}") for problem in problems]
    assert others(("feature/shop",), (), [ruleset(9, "branch", kinds, include)], NOBODY) == (expected, [])


@pytest.mark.parametrize(
    ("pattern", "name", "locked"),
    [
        ("refs/heads/**/*", "shop", True),
        ("refs/heads/**/*", "feature/shop/cart/v2", True),
        ("refs/heads/feature/**/v2", "feature/shop/cart/v2", True),
        ("refs/heads/feature/**", "feature/shop/cart", False),
        ("refs/heads/feature/*", "feature/shop/cart", False),
        ("refs/heads/feature", "feature/shop", False),
        ("refs/heads/feature/?hop", "feature/shop", True),
        ("refs/heads/feature/[a-s]hop", "feature/shop", True),
        ("refs/heads/feature/[!s]hop", "feature/shop", False),
        ("refs/heads/{feature,fix}/shop", "feature/shop", False),
    ],
)
def test_two_stars_go_through_every_level_only_before_a_slash(pattern: str, name: str, locked: bool):
    lock = ruleset(9, "branch", ("non_fast_forward", "deletion"), [pattern])
    found, _notes = others((name,), (), [lock], NOBODY)
    assert (found == []) is locked


def test_a_finding_names_the_first_branch_it_is_true_for():
    lock = ruleset(9, "branch", ("non_fast_forward", "deletion"), ["refs/heads/alpha"])
    found, _notes = others(("alpha", "beta", "gamma"), (), [lock], NOBODY)
    assert found == [("branches", f"a branch such as beta {problem}") for problem in (OVERWRITTEN, REMOVED)]


def test_release_branch_needs_the_locks_of_the_default_branch():
    every = ruleset(9, "branch", ("non_fast_forward", "deletion"), ["~ALL"])
    release = ruleset(10, "branch", LOCKED, ["refs/heads/release/**/*"])
    problems = ["takes a merge from everybody who may push", "takes a push without a pull request"]
    assert others(("release/v1",), (), [every], NOBODY) == ([("branches", f"a release branch such as release/v1 {problem}") for problem in problems], [])
    assert others(("release/v1",), (), [every, release], NOBODY) == ([], [])


@pytest.mark.parametrize(
    ("name", "noun", "actors", "passed"),
    [
        ("shop", "a branch", [actor("RepositoryRole", "always")], True),
        ("shop", "a branch", [actor("RepositoryRole", "pull_request")], False),
        ("shop", "a branch", [actor("User", "exempt")], False),
        ("release/v1", "a release branch", [actor("OrganizationAdmin", "always")], True),
        ("release/v1", "a release branch", [actor("RepositoryRole", "pull_request")], True),
        ("release/v1", "a release branch", [actor("User", "exempt")], False),
    ],
)
def test_who_may_pass_the_lock_of_another_branch_is_judged_too(name: str, noun: str, actors: list, passed: bool):
    lock = ruleset(9, "branch", LOCKED, ["~ALL"], bypass_actors=actors)
    changes = {HEADS: answer([{"name": "main"}, {"name": name}]), RULESETS: answer([lock]), "/rulesets/9": answer(lock), "/users/octocat": answer({"id": 5})}
    expected = [("branches", f"{noun} such as {name} {PASSED}")] if passed else []
    assert branch({**ruled(7, LOCKED, bypass_actors=[]), **changes}, OCTOCAT) == (expected, [])


def test_locks_a_repository_leaves_open_on_purpose_are_not_asked_for_and_all_others_are():
    main = ruled(7, ("deletion", "non_fast_forward", "pull_request"), bypass_actors=[])
    lock = ruleset(9, "branch", ("non_fast_forward",), ["~ALL"])
    listed = {HEADS: answer([{"name": "main"}, {"name": "shop"}, {"name": "release/v1"}]), RULESETS: answer([lock]), "/rulesets/9": answer(lock)}
    release = [("branches", f"a release branch such as release/v1 {problem}") for problem in (PUSHED[1], DELETED[1])]
    assert branch({**OPEN_BRANCH, **main, **listed}, OPENED) == (release, [])
    assert branch(OPEN_BRANCH, OPENED) == ([PUSHED, FORCED, DELETED], [])
    limited = [{"users": [], "apps": [{"slug": "robot"}]}, {"users": [], "apps": []}]
    assert [branch(protection(lock_branch=None, restrictions=people), OPENED) for people in limited] == [([], []), ([], [])]
    found, _notes = others(("shop",), ("v1.0.0",), [], OPENED)
    assert found == [("branches", f"a branch such as shop {OVERWRITTEN}"), SET_TAG, MOVED_TAG, LOST_TAG]


@pytest.mark.parametrize(
    ("opened", "main", "other"),
    [("merge", [PUSHED, FORCED, DELETED], [OVERWRITTEN, REMOVED]), ("branch-deletion", [MERGED, PUSHED, FORCED, DELETED], [OVERWRITTEN])],
)
def test_each_open_lock_drops_no_other_lock(opened: str, main: list, other: list):
    listed = {HEADS: answer([{"name": "main"}, {"name": "shop"}, {"name": "release/v1"}]), RULESETS: answer([])}
    release = [("branches", f"a release branch such as release/v1 {problem}") for _path, problem in main]
    shop = [("branches", f"a branch such as shop {problem}") for problem in other]
    assert branch({**OPEN_BRANCH, **listed}, Agents({}, {}, {}, {opened: "on purpose"})) == ([*main, *release, *shop], [])


def test_free_refs_change_nothing_for_the_default_branch():
    free = Agents({}, {}, {"refs/heads/main": "no effect", "refs/heads/**/*": "bots renew them"}, {})
    assert branch(OPEN_BRANCH, free) == ([MERGED, PUSHED, FORCED, DELETED], [])


def test_only_the_refs_every_repository_or_the_file_leaves_free_need_no_lock():
    free = Agents({}, {}, {"refs/heads/bot/**/*": "a bot renews it", "refs/tags/v*": "a workflow sets them", "refs/heads/release/**/*": "no effect"}, {})
    assert others(("dependabot/pip/ruff", "dependabot/npm/web/lodash-4", "update/images", "update/images/base"), (), [], NOBODY) == ([], [])
    assert others(("bot/lock",), ("v0.1",), [], free) == ([], [])
    found, _notes = others(("bot/lock", "release/v1"), ("v0.1",), [], NOBODY)
    assert {path for path, _problem in found} == {"branches", "tags"}
    found, _notes = others(("release/v1", "robot/lock"), (), [], free)
    assert {problem.partition(" such as ")[0] for _path, problem in found} == {"a release branch", "a branch"}


def test_repository_without_a_version_tag_needs_no_tag_lock():
    assert others((), ("vendor", "very-old"), [], NOBODY) == ([], [])


@pytest.mark.parametrize(
    ("kinds", "include", "problems"),
    [
        (TAG_LOCKED, ["refs/tags/v*"], []),
        (TAG_LOCKED, ["~ALL"], []),
        (TAG_LOCKED, ["refs/tags/release-*"], [SET_TAG, MOVED_TAG, LOST_TAG]),
        (("deletion", "non_fast_forward"), ["refs/tags/v*"], [SET_TAG, MOVED_TAG]),
        (("update", "deletion"), ["refs/tags/v*"], [SET_TAG]),
        (("creation",), ["refs/tags/v*"], [MOVED_TAG, LOST_TAG]),
    ],
)
def test_version_tag_needs_a_ruleset_that_names_it(kinds: tuple, include: list, problems: list):
    assert others((), ("v1.0.0",), [ruleset(9, "tag", kinds, include)], NOBODY) == (problems, [])


@pytest.mark.parametrize("pattern", ["refs/tags/v1.*", "refs/tags/v1*", "refs/tags/v[01].*"])
def test_next_version_nobody_has_set_yet_needs_its_lock_too(pattern: str):
    found, _notes = others((), ("v0.9.0", "v1.0.0", "v1.10.0"), [ruleset(9, "tag", TAG_LOCKED, [pattern, "refs/tags/v0.*"])], NOBODY)
    assert found == [(path, problem.replace("v1.0.0", "v2.0.0")) for path, problem in (SET_TAG, MOVED_TAG, LOST_TAG)]
    assert others((), ("v1.0.0",), [ruleset(9, "tag", TAG_LOCKED, ["refs/tags/v[0-9].*"])], NOBODY) == ([], [])


def test_next_version_is_not_counted_from_a_tag_that_is_free():
    nightly = Agents({}, {}, {"refs/tags/v*-nightly": "moves every night"}, {})
    found, _notes = others((), ("v1.0.0", "v10-nightly"), [ruleset(9, "tag", TAG_LOCKED, ["refs/tags/v1*"])], nightly)
    assert found == [(path, problem.replace("v1.0.0", "v2.0.0")) for path, problem in (SET_TAG, MOVED_TAG, LOST_TAG)]
    assert others((), ("v0.0.0-nightly",), [], nightly) == ([], [])


@pytest.mark.parametrize(("free", "tags"), [("refs/tags/v2.*", ("v1.0.0", "v2.0.0")), ("refs/tags/v2*", ("v1.0.0",))])
def test_next_version_that_is_free_does_not_hide_the_one_after_it(free: str, tags: tuple):
    lock = ruleset(9, "tag", TAG_LOCKED, ["refs/tags/v1.*"])
    found, _notes = others((), tags, [lock], Agents({}, {}, {free: "a workflow sets it"}, {}))
    assert found == [(path, problem.replace("v1.0.0", "v3.0.0")) for path, problem in (SET_TAG, MOVED_TAG, LOST_TAG)]
    assert others((), tags, [lock], Agents({}, {}, {"refs/tags/v*.0.0": "a workflow sets them", "refs/tags/v1.1.0": "too"}, {})) == ([], [])


def test_only_an_active_ruleset_for_tags_locks_a_tag():
    off = ruleset(9, "tag", TAG_LOCKED, ["~ALL"], enforcement="disabled")
    other = ruleset(10, "branch", TAG_LOCKED, ["~ALL"])
    assert others((), ("v1.0.0",), [off, other], NOBODY) == ([SET_TAG, MOVED_TAG, LOST_TAG], [])


@pytest.mark.parametrize(
    ("actors", "problems"),
    [
        ([actor("RepositoryRole", "always")], [BYPASSED_TAG]),
        ([actor("RepositoryRole", "pull_request"), actor("DeployKey", "always")], []),
    ],
)
def test_version_tag_another_may_change_past_its_lock_is_reported(actors: list, problems: list):
    loose = ruleset(9, "tag", TAG_LOCKED, ["refs/tags/v*"], bypass_actors=actors)
    assert others((), ("v1.0.0",), [loose], NOBODY) == (problems, [])
    assert others((), ("v1.0.0",), [loose, ruleset(10, "tag", TAG_LOCKED, ["~ALL"])], NOBODY) == ([], [])


def test_hidden_bypass_of_a_tag_ruleset_is_not_covered_while_a_missing_lock_is_still_reported():
    hidden = ruleset(9, "tag", ("creation", "update"), ["~ALL"])
    del hidden["bypass_actors"]
    told = "version tags: GitHub shows the bypass actors of ruleset 9 only to a token with write access"
    assert others((), ("v1.0.0", "v2.0.0"), [hidden], NOBODY) == ([LOST_TAG], [told])


def test_tag_a_ruleset_leaves_out_is_the_one_named():
    left_out = ruleset(9, "tag", TAG_LOCKED, ["refs/tags/v*"])
    left_out["conditions"]["ref_name"]["exclude"] = ["refs/tags/v2.*"]
    found, _notes = others((), ("v1.0.0", "v2.1.0"), [left_out], NOBODY)
    assert found == [(path, problem.replace("v1.0.0", "v2.1.0")) for path, problem in (SET_TAG, MOVED_TAG, LOST_TAG)]


def test_rulesets_the_plan_does_not_offer_are_not_covered():
    changes = {**ruled(7, LOCKED, bypass_actors=[]), TAGS: answer([{"ref": "refs/tags/v1.0.0"}]), RULESETS: FORBIDDEN}
    assert branch(changes, NOBODY) == ([], ["version tags: GitHub answered 403 for GET /rulesets"])
