from dataclasses import replace

import pytest

from quality import QualityError
from quality.bots.agents.online import OPEN, SHARED, STALE
from quality.bots.agents.switch import Agents, read_switch
from quality.bots.automerge.offline import Workflows
from quality.bots.online import Connection, online_outcome, remote_of
from tests.unit.agents.support import FORBIDDEN, answer, asked, excepting
from tests.unit.bots.support import (
    REPO,
    RULES,
    SLUG,
    catalogue,
    fake_github,
    variant,
)
from tests.unit.bots.test_online import empty_outcome

RULE = "repo.agents.open-secret"
OWN = "/actions/secrets?per_page=100&page=1"
SHARED_LIST = "/actions/organization-secrets?per_page=100&page=1"
SWITCH = "/contents/.quality/agents.yml?ref=main"
PLACE = "settings/secrets/actions"


def listed(*names: str) -> dict:
    return answer({"total_count": len(names), "secrets": [{"name": name, "created_at": "2026-12-01T00:00:00Z"} for name in names]})


def test_secret_outside_an_environment_is_reported_by_its_name():
    found, notes, _paths = asked({OWN: listed("DEPLOY", "REGISTRY"), SHARED_LIST: listed("MAIL")}, RULE, excepting("REGISTRY"))
    assert found == [(f"{PLACE}/DEPLOY", OPEN), (f"{PLACE}/MAIL", SHARED)]
    assert notes == []


def test_exception_without_its_secret_is_reported():
    found, _notes, _paths = asked({OWN: listed(), SHARED_LIST: listed()}, RULE, excepting("GONE"))
    assert found == [(f"{PLACE}/GONE", f".quality/agents.yml {STALE}")]


def test_list_github_refuses_is_not_covered_and_calls_no_exception_stale():
    found, notes, _paths = asked({OWN: listed("DEPLOY"), SHARED_LIST: FORBIDDEN}, RULE, excepting("MAIL"))
    assert found == [(f"{PLACE}/DEPLOY", OPEN)]
    assert notes == ["organization secrets: GitHub answered 403 for GET /actions/organization-secrets"]


def test_only_the_two_lists_of_names_are_asked_for():
    names = [f"KEY_{index}" for index in range(100)]
    pages = {OWN: listed(*names), OWN.replace("&page=1", "&page=2"): listed("LAST"), SHARED_LIST: listed()}
    found, _notes, paths = asked(pages, RULE, excepting())
    assert len(found) == 101
    assert {path.split("?")[0] for path in paths} == {"/actions/secrets", "/actions/organization-secrets"}


def judged(agents: Agents | None, switch: dict, secret: str) -> list:
    """
    Args:
        agents: The Agents of the checked side, or None without its file.
        switch: The answer for .quality/agents.yml of the default branch.
        secret: The only secret of the repository.

    Returns:
        The path of every finding.
    """
    changes = {OWN: listed(secret), SHARED_LIST: listed(), SWITCH: switch}
    github, _transport = fake_github(variant({f"GET {REPO}{path}": body for path, body in changes.items()}))
    side = replace(empty_outcome(), workflows=(Workflows({}, {}, agents),))
    outcome = online_outcome(side, Connection(github, remote_of(github, SLUG), catalogue()), str(RULES), [RULE], True)
    return [hit.path.removeprefix(f"github.com/{SLUG}/{PLACE}/") for hit in outcome.findings]


@pytest.mark.parametrize("secret", ["DEPLOY", "NPM_TOKEN"])
def test_only_a_repository_with_the_file_is_judged_and_a_change_that_deletes_it_too(secret):
    assert judged(None, {"status": 404, "body": {"message": "Not Found"}}, secret) == []
    assert judged(None, answer({"sha": "3f0c5e6a", "encoding": "base64", "content": ""}), secret) == [secret]


def test_exception_of_the_checked_side_counts_before_the_merge():
    assert judged(excepting("DEPLOY"), FORBIDDEN, "DEPLOY") == []


def test_file_names_each_exception_with_its_reason():
    assert read_switch(b"") == excepting()
    assert read_switch(b"open_secrets:\n  - name: registry\n    reason: read-only login\n") == excepting("REGISTRY")
    text = b"spared:\n  - {account: Octocat, reason: merges}\nfree_refs:\n  - {ref: refs/tags/stable, reason: moves}\nopen_locks:\n  - {lock: merge, reason: an app merges}\n"
    assert read_switch(text) == Agents({}, {"octocat": "merges"}, {"refs/tags/stable": "moves"}, {"merge": "an app merges"})


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("secrets: []\n", "unknown keys ['secrets']"),
        ("open_secrets: []\nopen_secrets: []\n", "found duplicate key 'open_secrets'"),
        ("spared: []\nfree_refs: []\nspared: []\n", "found duplicate key 'spared'"),
        ("open_secrets: yes\n", "open_secrets must be a list"),
        ("open_secrets: [KEY]\n", "open_secrets entry 1 must hold name and reason"),
        ("open_secrets:\n  - name: KEY\n", "open_secrets entry 1 is missing key 'reason'"),
        ("open_secrets:\n  - {name: KEY, reason: a, value: b}\n", "open_secrets entry 1 has unknown keys ['value']"),
        ("open_secrets:\n  - {name: KEY, reason: a}\n  - {name: key, reason: b}\n", "names KEY twice"),
        ("spared:\n  - {account: Octocat, reason: a}\n  - {account: octocat, reason: b}\n", "names octocat twice"),
        ("spared:\n  - {account: octocat}\n", "spared entry 1 is missing key 'reason'"),
        ("free_refs:\n  - {ref: refs/tags/stable, reason: a}\n  - {ref: refs/tags/nightly, reason: ' '}\n", "free_refs entry 2 is missing key 'reason'"),
        ("open_locks:\n  - {lock: merge}\n", "open_locks entry 1 is missing key 'reason'"),
        ("open_locks:\n  - {lock: tags, reason: a}\n", "open_locks names tags; only merge and branch-deletion can stay open"),
        ("free_refs:\n  - {ref: stable, reason: a}\n", "free_refs names stable; start it with refs/heads/ or refs/tags/"),
        ("- a\n", "must be a mapping"),
    ],
)
def test_malformed_file_names_the_entry(text: str, error: str):
    with pytest.raises(QualityError) as raised:
        read_switch(text.encode("utf-8"))
    assert error in str(raised.value)
