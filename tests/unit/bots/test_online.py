import base64
import threading
from dataclasses import replace

import pytest

from quality.bots.agents.online import AGENT_CHECKS
from quality.bots.automerge.online import ONLINE_CHECKS
from quality.bots.catalogue import (
    MERGE_PIN,
    MISSING_EVIDENCE,
    NOT_ON_GITHUB,
    SETTING_OFF,
    load_catalogue,
)
from quality.bots.github import MOST_PAGES, urllib_transport
from quality.bots.online import (
    NO_PULL,
    NO_STATE,
    Connection,
    connect,
    online_outcome,
    remote_of,
)
from quality.bots.protection import ACTOR_BYPASS, Branch
from quality.report import Outcome, exit_code
from tests.unit.bots.support import (
    API,
    BRANCH_RUNS,
    CHECK_RUNS,
    REPO,
    RULES,
    SCORECARD_RUN,
    SLUG,
    add_scorecard_run,
    catalogue,
    drop_app_runs,
    fake_github,
    recorded,
    repository_with,
    settings_off,
    synthetic_rules,
    uncovered,
    variant,
)
from tests.unit.online.support import LOCAL, Site

ONLINE = (MISSING_EVIDENCE, SETTING_OFF, *ONLINE_CHECKS, *AGENT_CHECKS)
PULLS = f"GET {REPO}/pulls?state=all&sort=created&direction=desc&per_page=1"
RULE_PLACE = f"{REPO}/rules/branches/main"
OTHER_RULE = {"type": "deletion", "ruleset_id": 7}
CHECK_RULE = {
    "type": "required_status_checks",
    "ruleset_id": 9,
    "parameters": {"required_status_checks": [{"context": "test", "integration_id": 1}]},
}
UNPROTECTED = {f"GET {REPO}/branches/main": {"status": 200, "body": {"name": "main", "protected": False}}}
BYPASSED = {f"GET {REPO}/rulesets/9": {"status": 200, "body": {"id": 9, "bypass_actors": [{"actor_type": "Integration"}]}}}


def empty_outcome() -> Outcome:
    return Outcome([], [], [], [], [], [], [], None, None, None, None)


def checked(responses: dict) -> tuple:
    return checked_with(responses, RULES)


def checked_with(responses: dict, rules) -> tuple:
    github, transport = fake_github(responses)
    connection = Connection(github, remote_of(github, SLUG), load_catalogue(rules.resolve()))
    return online_outcome(empty_outcome(), connection, str(rules), None, True), transport


def findings(outcome) -> list:
    return sorted((hit.rule.id, hit.path) for hit in outcome.findings)


def test_without_token_every_online_rule_is_not_covered(tmp_path):
    rules = str(synthetic_rules(tmp_path))
    assert connect({"GITHUB_REPOSITORY": SLUG}, None, rules) is None
    outcome = online_outcome(empty_outcome(), None, rules, None, True)
    assert outcome.findings == []
    assert outcome.notes == uncovered(ONLINE, "no GITHUB_TOKEN or GH_TOKEN in the environment")
    assert exit_code(outcome) == 0


def test_without_github_remote_every_online_rule_is_not_covered_even_with_a_connection():
    github, transport = fake_github(recorded())
    connection = Connection(github, remote_of(github, SLUG), catalogue())
    asked = len(transport.calls)
    told = uncovered((MERGE_PIN,), NOT_ON_GITHUB)
    outcome = online_outcome(replace(empty_outcome(), notes=told), connection, str(RULES), None, False)
    assert outcome.findings == []
    assert outcome.notes == told + uncovered(tuple(check for check in ONLINE if check != MERGE_PIN), NOT_ON_GITHUB)
    assert len(transport.calls) == asked


def test_recorded_quality_repository_misses_only_the_scorecard_run():
    outcome, transport = checked(recorded())
    assert findings(outcome) == [("repo.bots.missing-evidence", f"github.com/{SLUG}/tree/main/scorecard")]
    assert outcome.notes == []
    assert transport.writes() == []
    assert exit_code(outcome) == 1


def test_every_required_check_run_present_is_clean():
    assert checked(add_scorecard_run(recorded()))[0].findings == []


def test_scorecard_run_is_read_on_the_default_branch_head_not_the_pull_request():
    outcome, transport = checked(add_scorecard_run(recorded()))
    assert outcome.findings == []
    assert BRANCH_RUNS.removeprefix("GET ") in [path for _method, path, _body in transport.calls]
    on_pull = recorded()
    on_pull[CHECK_RUNS]["body"]["check_runs"].append(dict(SCORECARD_RUN))
    assert findings(checked(on_pull)[0]) == [("repo.bots.missing-evidence", f"github.com/{SLUG}/tree/main/scorecard")]


def test_every_default_branch_page_reads_the_head_resolved_once():
    responses = recorded()
    filler = [{"name": f"job {index}", "app": {"slug": "github-actions"}} for index in range(100)]
    responses[BRANCH_RUNS]["body"] = {"total_count": 101, "check_runs": filler}
    responses[f"{BRANCH_RUNS}&page=2"] = {"status": 200, "body": {"total_count": 101, "check_runs": [dict(SCORECARD_RUN)]}}
    outcome, transport = checked(responses)
    assert outcome.findings == []
    pages = [path for _method, path, _body in transport.calls if "/check-runs" in path and "/commits/9315" not in path]
    assert pages == [BRANCH_RUNS.removeprefix("GET "), f"{BRANCH_RUNS}&page=2".removeprefix("GET ")]


def test_check_runs_on_a_later_page_count_as_evidence():
    responses = drop_app_runs(add_scorecard_run(recorded()), "coderabbitai")
    filler = [{"name": f"job {index}", "app": {"slug": "github-actions"}} for index in range(100)]
    rest = responses[CHECK_RUNS]["body"]["check_runs"]
    responses[CHECK_RUNS]["body"] = {"total_count": 100 + len(rest) + 1, "check_runs": filler}
    coderabbit = {"name": "CodeRabbit", "app": {"slug": "coderabbitai"}}
    responses[f"{CHECK_RUNS}&page=2"] = {"status": 200, "body": {"total_count": 0, "check_runs": [*rest, coderabbit]}}
    outcome, transport = checked(responses)
    assert outcome.findings == []
    pages = [path for _method, path, _body in transport.calls if "/check-runs" in path]
    assert pages == [CHECK_RUNS.removeprefix("GET "), f"{CHECK_RUNS}&page=2".removeprefix("GET "), BRANCH_RUNS.removeprefix("GET ")]


def test_missing_app_check_run_is_reported():
    responses = drop_app_runs(add_scorecard_run(recorded()), "coderabbitai")
    assert findings(checked(responses)[0]) == [("repo.bots.missing-evidence", f"github.com/{SLUG}/pull/32/coderabbit")]


def test_every_security_setting_that_is_off_is_reported():
    outcome = checked(add_scorecard_run(settings_off()))[0]
    where = f"github.com/{SLUG}/settings"
    assert findings(outcome) == sorted(("repo.bots.setting-off", f"{where}/{setting['name']}") for setting in catalogue().settings)


def test_settings_without_admin_view_are_not_covered():
    responses = variant({f"GET {REPO}": repository_with(security_and_analysis=None)})
    outcome = checked(add_scorecard_run(responses))[0]
    assert outcome.findings == []
    assert outcome.notes == [
        f"not_covered: repo.bots.setting-off: secret-scanning: {NO_STATE}",
        f"not_covered: repo.bots.setting-off: push-protection: {NO_STATE}",
    ]


def test_private_repository_checks_only_the_bots_and_settings_it_needs():
    responses = variant({f"GET {REPO}": repository_with(private=True, visibility="private", security_and_analysis=None)})
    outcome, transport = checked(responses)
    assert outcome.findings == []
    assert outcome.notes == []
    requested = [path for _method, path, _body in transport.calls]
    assert PULLS.removeprefix("GET ") not in requested
    assert f"{REPO}/private-vulnerability-reporting" not in requested


def test_repository_without_pull_request_leaves_evidence_not_covered():
    outcome = checked(add_scorecard_run(variant({PULLS: {"status": 200, "body": []}})))[0]
    assert outcome.findings == []
    assert outcome.notes == [f"not_covered: repo.bots.missing-evidence: {name}: {NO_PULL}" for name in ("coderabbit", "codeql")]


def test_scanning_opt_out_on_the_default_branch_is_not_covered(tmp_path):
    scanning = b"tools:\n  rater: {enabled: false, reason: the org rates centrally}\n"
    contents = {"status": 200, "body": {"sha": "0" * 40, "content": base64.b64encode(scanning).decode("ascii")}}
    outcome = checked_with(variant({f"GET {REPO}/contents/.quality/scanning.yml?ref=main": contents}), synthetic_rules(tmp_path))[0]
    assert outcome.findings == []
    assert outcome.notes == [
        "not_covered: repo.bots.missing-evidence: rater: disabled in .quality/scanning.yml: the org rates centrally"
    ]


def page(place: str, number: int) -> str:
    return f"{API}{place}?per_page=100&page={number}"


def rules_page(number: int, rules: list, following: str | None) -> dict:
    """
    Args:
        number: Place of the page, 1 for the first.
        rules: The branch rules on it.
        following: The address its Link header calls the next page, None on
            the last page, whose header still names the first one.

    Returns:
        Its request key to the answer.
    """
    query = "per_page=100" if number == 1 else f"per_page=100&page={number}"
    first = f'<{page(RULE_PLACE, 1)}>; rel="first"'
    link = first if following is None else f'{first}, <{following}>; rel="next", <{page(RULE_PLACE, 99)}>; rel="last"'
    return {f"GET {RULE_PLACE}?{query}": {"status": 200, "body": rules, "link": link}}


def branch_on(*pages: dict) -> tuple:
    github, transport = fake_github(variant({**UNPROTECTED, **BYPASSED, **{key: entry for part in pages for key, entry in part.items()}}))
    return Branch(github, SLUG, "main"), transport


@pytest.mark.parametrize("place", [RULE_PLACE, "/repositories/77/rules/branches/main"])
def test_branch_rule_on_the_last_page_counts(place: str):
    branch, transport = branch_on(
        rules_page(1, [OTHER_RULE] * 100, page(place, 2)), rules_page(2, [OTHER_RULE], page(place, 3)), rules_page(3, [CHECK_RULE], None)
    )
    assert branch.problems(False) == ([ACTOR_BYPASS], [])
    asked = [path for _method, path, _body in transport.calls if path.startswith(RULE_PLACE)]
    assert asked == [f"{RULE_PLACE}?per_page=100{query}" for query in ("", "&page=2", "&page=3")]


@pytest.mark.parametrize("status", [403, 404])
def test_page_of_branch_rules_github_refuses_is_not_covered(status: int):
    refused = {f"GET {RULE_PLACE}?per_page=100&page=2": {"status": status, "body": {"message": "no"}}}
    branch, _transport = branch_on(rules_page(1, [CHECK_RULE], page(RULE_PLACE, 2)), refused)
    reason = f"GitHub answered {status} for GET {RULE_PLACE}"
    assert branch.problems(False) == ([], [reason])


@pytest.mark.parametrize("following", ["https://api.github.com.example.org/repos/x?page=2", "http://api.github.com/repos/x?page=2", "https://[/"])
def test_page_of_branch_rules_on_another_host_is_not_covered_and_never_asked(following: str):
    branch, transport = branch_on(rules_page(1, [CHECK_RULE], following))
    assert branch.problems(False) == ([], [f"GitHub names a next page that lies elsewhere for GET {RULE_PLACE}"])
    assert [path for _method, path, _body in transport.calls if "/rules/" in path] == [f"{RULE_PLACE}?per_page=100"]


@pytest.mark.parametrize("body", [None, {"message": "later"}, "later"])
def test_page_of_branch_rules_that_is_no_list_is_not_covered(body: object):
    later = {f"GET {RULE_PLACE}?per_page=100&page=2": {"status": 200, "body": body}}
    branch, _transport = branch_on(rules_page(1, [CHECK_RULE], page(RULE_PLACE, 2)), later)
    reason = f"GitHub sent no list for GET {RULE_PLACE}"
    assert branch.problems(False) == ([], [reason])


def test_next_page_with_characters_no_request_can_hold_is_asked_for_escaped():
    escaped = {f"GET {RULE_PLACE}?page=2&after=%C3%A9%20%01%2B": {"status": 200, "body": [CHECK_RULE]}}
    branch, _transport = branch_on(rules_page(1, [OTHER_RULE], f"{API}{RULE_PLACE}?page=2&after=\u00e9 \x01%2B"), escaped)
    assert branch.problems(False) == ([ACTOR_BYPASS], [])


def test_branch_rules_without_a_last_page_are_not_covered():
    again = rules_page(2, [CHECK_RULE], page(RULE_PLACE, 2))
    branch, transport = branch_on(rules_page(1, [CHECK_RULE], page(RULE_PLACE, 2)), again)
    assert branch.problems(False) == ([], [f"GitHub has more than {MOST_PAGES} pages for GET {RULE_PLACE}"])
    assert len([path for _method, path, _body in transport.calls if "/rules/" in path]) == MOST_PAGES


@pytest.mark.parametrize(("status", "headers", "link"), [(200, {"Link": "<x>"}, "<x>"), (200, {}, None), (404, {"link": "<y>"}, "<y>")])
def test_transport_hands_on_the_link_header(status: int, headers: dict, link: str | None):
    site = Site({})
    host = f"{LOCAL}:{site.server_port}"
    site.answers[f"{host}/rules"] = (status, headers, b"[]")
    threading.Thread(target=site.serve_forever, daemon=True).start()
    try:
        assert urllib_transport({"timeout": 5, "max_bytes": 100}, {})("GET", f"http://{host}/rules", {}, None) == (status, b"[]", link)
    finally:
        site.shutdown()
        site.server_close()
