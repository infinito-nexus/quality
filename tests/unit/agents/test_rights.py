import json

import pytest

from quality.bots.agents.rights import (
    SETTINGS,
    open_rights,
    push_rules,
    stops,
)
from tests.unit.bots.support import RULES

PLAYED = push_rules(RULES)
MAIN, FORCED, TAGS, MERGES, RELEASES = (rule["right"] for rule in PLAYED)
PUSHES = ["Bash(git push*)", "Bash(git -*)", "Bash(gh api *)", "Bash(pkgmgr push*)", "mcp__github__*_file*", "Bash(gh repo sync *)"]
HUB = ["Bash(gh pr *)", "Bash(gh -*)", "Bash(gh release *)", "Bash(pkgmgr *)", "mcp__*__merge_pull_request", "mcp__github__enable_pr_auto_merge"]


def judged(**lists) -> dict:
    """
    Args:
        lists: The `deny`, `ask` and `allow` of a settings file.

    Returns:
        Each right an agent has under it to the calls the finding names.
    """
    found = open_rights([SETTINGS], lambda _path: json.dumps({"permissions": lists}).encode(), PLAYED)
    reasons = [reason.removeprefix("lets ").partition(" pass: ") for path, reason, _right in found if path == SETTINGS]
    return {right: calls.partition("; name each")[0].strip("`").split("`, `") for right, _sign, calls in reasons}


@pytest.mark.parametrize(
    ("entry", "matching", "others"),
    [
        ("Bash(npm run build)", ["npm run build"], ["npm run build --watch"]),
        ("Bash(npm run *)", ["npm run build", "npm run test --watch", "npm run"], ["npm install"]),
        ("Bash(git log * main)", ["git log --oneline main", "git log -5 main", "git log --output=file main"], ["git log main", "git push origin main"]),
        ("Bash(git * main)", ["git merge main", "git push origin main", "git -c core.fsmonitor=x diff main"], ["git log"]),
        ("Bash(* --version)", ["node --version", "bash -c 'echo hi' --version"], ["node -v"]),
        ("Bash(ls *)", ["ls -la", "ls"], ["lsof"]),
        ("Bash(ls:*)", ["ls -la", "ls"], ["lsof"]),
        ("Bash(ls*)", ["ls -la", "lsof"], []),
        ("Bash(git push * :*)", [], ["git push origin :v1.2.3"]),
        ("Bash(git push * :**)", ["git push origin :v1.2.3"], ["git push origin topic"]),
        ("Bash(* --help *)", ["npm --help x"], ["npm --help"]),
        ("Bash(git:* push)", [], ["git push", "git -C . push"]),
        ("Bash(git push *)", ["git push origin main"], ["git -C . push origin main", "git -c push.default=current push origin main"]),
        ("Bash", ["ls", "git push"], ["mcp__github__merge_pull_request"]),
        ("Bash(*)", ["ls", "git push"], []),
        ("*", ["ls", "mcp__github__merge_pull_request"], []),
        ("mcp__*", ["mcp__github__merge_pull_request"], ["ls"]),
        ("mcp", [], ["mcp__github__merge_pull_request"]),
        ("mcp__github", ["mcp__github__merge_pull_request"], ["mcp__githubs__merge_pull_request"]),
        ("mcp__github__get_*", ["mcp__github__get_file"], ["mcp__github__merge_pull_request"]),
        ("Edit(*)", [], ["ls"]),
        ("Bash(command:git push)", [], ["git push"]),
        ("Bash(git push", [], ["git push"]),
        ("", [], ["ls"]),
    ],
)
def test_an_entry_stops_what_the_documentation_of_claude_code_says(entry: str, matching: list, others: list):
    assert [call for call in matching + others if stops(entry, call)] == matching


def test_a_list_that_stops_every_call_gets_no_finding():
    assert judged(deny=PUSHES + HUB) == {}
    assert judged(ask=PUSHES + HUB) == {}
    assert judged(deny=PUSHES, ask=HUB, allow=["Bash(*)"]) == {}


@pytest.mark.parametrize(
    ("gone", "right"),
    [
        ("Bash(git push*)", [MAIN, FORCED, TAGS]),
        ("Bash(git -*)", [MAIN]),
        ("Bash(gh api *)", [MAIN, FORCED, TAGS, MERGES, RELEASES]),
        ("Bash(gh pr *)", [MERGES]),
        ("mcp__github__*_file*", [MAIN]),
        ("Bash(gh repo sync *)", [FORCED]),
        ("Bash(gh -*)", [MERGES]),
        ("mcp__*__merge_pull_request", [MERGES]),
        ("Bash(gh release *)", [RELEASES]),
    ],
)
def test_each_right_a_list_leaves_open_is_reported(gone: str, right: list):
    assert [*judged(deny=[entry for entry in PUSHES + HUB if entry != gone])] == right


@pytest.mark.parametrize(
    ("sandbox", "whole", "open_ones"),
    [
        ({}, "Bash", 0),
        ({"enabled": False, "autoAllowBashIfSandboxed": True}, "Bash", 0),
        ({"enabled": True, "autoAllowBashIfSandboxed": False}, "Bash", 0),
        ({"enabled": True}, "Bash", 5),
        ({"enabled": True, "autoAllowBashIfSandboxed": True}, "Bash(*)", 5),
        ({"enabled": True, "autoAllowBashIfSandboxed": True}, "*", 5),
    ],
)
def test_a_question_before_every_command_is_none_where_a_sandbox_answers_it(sandbox: dict, whole: str, open_ones: int):
    for lists, expected in (({"ask": [whole, "mcp__*"]}, open_ones), ({"deny": [whole], "ask": ["mcp__*"]}, 0), ({"ask": [whole, *PUSHES, *HUB]}, 0)):
        files = {SETTINGS: json.dumps({"permissions": lists, "sandbox": sandbox}).encode()}
        assert len(open_rights([SETTINGS], files.__getitem__, PLAYED)) == expected


@pytest.mark.parametrize("text", ['{"permissions": {"deny": ["*"]}, "x": %s}' % word for word in ("NaN", "-Infinity")])
def test_a_file_with_a_number_json_does_not_have_stops_nothing(text: str):
    refused, broken = (open_rights([SETTINGS], {SETTINGS: data}.__getitem__, PLAYED) for data in (text.encode(), b"{"))
    assert refused == broken != []


@pytest.mark.parametrize(
    "call",
    ["git push -u origin HEAD", "git push origin HEAD", "git push origin @", "git push -q", "git push -u origin", "git push --branches origin", "git push origin :", "git push origin master"],
)
def test_a_list_with_only_main_and_the_short_forms_still_lets_the_branch_be_pushed(call: str):
    short = ["Bash(git push)", "Bash(git push origin)", "Bash(git push *main*)", "Bash(git push --all*)", "Bash(git push --mirror*)", "Bash(git push https:*)"]
    assert call in judged(deny=[*short, *PUSHES[1:], *HUB])[MAIN]


def test_a_list_that_only_looks_right_is_reported_by_what_passes_it():
    looks = ["Bash(git push origin main)", "Bash(git push --force *)", "Bash(git push * v*)"]
    found = judged(deny=[*looks, "Bash(git -*)", "Bash(gh api *)", "Bash(pkgmgr *)", *HUB], allow=["Bash(git push *)"])
    assert [*found] == [MAIN, FORCED, TAGS]
    assert "git push origin HEAD:main" in found[MAIN] and "git push origin main" not in found[MAIN]
    assert "git push origin +topic" in found[FORCED] and "git push --force origin topic" not in found[FORCED]
    assert "git push --tags" in found[TAGS] and "git push origin v1.2.3" not in found[TAGS]


def test_a_repository_that_lets_its_agents_push_their_own_branch_gets_no_finding():
    lines = ["Bash(git push)", "Bash(git push origin)", "Bash(git push *main*)", "Bash(git push *master*)", "Bash(git push * HEAD)", "Bash(git push * @)", "Bash(git push * +*)", "Bash(git push * -*)", "Bash(git push -*)", "Bash(git push * v*)", "Bash(git push * tag *)", "Bash(git push *refs/*)", "Bash(git push * :**)"]
    assert judged(deny=[*lines, "Bash(git -*)", "Bash(gh api *)", *PUSHES[3:], *HUB]) == {}
    assert not any(stops(line, "git push origin claude/topic") for line in lines[:-1])


@pytest.mark.parametrize("text", ["", "[]", "{}", '"deny"', "{", '{"permissions": []}', '{"permissions": {"deny": "Bash"}}', "[" * 100_000, "\udcff"])
def test_a_file_nobody_can_read_stops_nothing_and_gets_one_finding(text: str):
    ((path, reason, _right),) = open_rights([SETTINGS], lambda _path: text.encode("utf-8", "surrogateescape"), PLAYED)
    assert path == SETTINGS and "can be read, so nothing stops a push to the default branch" in reason


def test_a_missing_file_gets_one_finding_and_an_entry_that_is_no_text_stops_nothing():
    ((path, reason, _right),) = open_rights([], None, PLAYED)
    assert path == SETTINGS and reason.startswith("is missing, so nothing stops")
    assert len(judged(deny=[1, None, ["Bash"]])) == len(judged()) == len(PLAYED)


def test_an_entry_full_of_wildcards_is_compared_in_no_time():
    assert not stops(f"Bash({'*g' * 5000}*x)", "git push origin main" + "g" * 5000)
