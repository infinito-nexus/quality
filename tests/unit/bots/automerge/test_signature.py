import json
import re
import time

import pytest

from quality.bots.automerge.jobs.repair import FIX, KEEP
from quality.bots.automerge.jobs.workflows import (
    NO_COMMIT,
    NO_VERDICT,
    SECOND,
)
from tests.unit.bots.automerge.support import (
    APPROVED,
    HEAD,
    LABELED,
    OWNERS,
    SIGNATURE,
    WORKFLOW,
    findings,
    fixture,
    job_of,
    workflow,
)

FIELD = ".commit.verification.verified"
ENV = {"SHA": HEAD, "URL": "${{ github.event.pull_request.html_url }}"}
CALL = 'gh api "repos/$GITHUB_REPOSITORY/commits/$SHA"'
ASK = f'"$({CALL} --jq {FIELD})"'
VERIFIED = f"[ {ASK} = true ]"
MERGE = 'gh pr merge --merge --match-head-commit "$SHA" "$URL"'
OTHER = "f" * 40
PIPE_SECONDS = 5
OTHER_HEAD = '"$(gh pr view 5 --json headRefOid --jq .headRefOid)"'
QUERY = "query($o:String!,$r:String!,$sha:GitObjectID!){repository(owner:$o,name:$r){object(oid:$sha){...on Commit{signature{isValid}}}}}"
GRAPHQL = f"gh api graphql -f query='{QUERY}' -f o=x -f r=y -f sha=\"$SHA\" --jq .data.repository.object.signature.isValid"
CHECK = "ci/verified.sh"
APPROVE = ".github/automerge/approve.sh"
SCRIPT = f"#!/bin/bash\nset -euo pipefail\nverified=\"$(gh api \"repos/$1/commits/$2\" --jq {FIELD})\"\n[[ $verified == true ]]\n"


def signatures(*jobs: dict, files: dict) -> list:
    """
    Args:
        jobs: The jobs of a workflow in the labeled event.
        files: Path to text of the other tracked files.

    Returns:
        The message of every repo.bots.merge-signature finding.
    """
    every = findings({WORKFLOW: workflow(LABELED, *jobs), ".github/CODEOWNERS": OWNERS, **files})
    return [reason for rule, _path, _line, reason in every if rule == SIGNATURE]


def clean(*steps: dict, files: dict) -> bool:
    """
    Args:
        steps: The steps of the only job, each with the variables of ENV.
        files: As in signatures().

    Returns:
        Whether the rule reports none of them.
    """
    return not signatures({**job_of(APPROVED, *steps), "env": ENV}, files=files)


@pytest.mark.parametrize(
    "check",
    [
        VERIFIED,
        f"{VERIFIED} || exit 1",
        f"{VERIFIED} || {{ echo no >&2; exit 1; }}",
        f"test {ASK} = true",
        f"[[ {ASK} == true ]]",
        f'verified={ASK}\nif [ "$verified" != true ]; then\n  echo no\n  exit 1\nfi',
        f"verified={ASK}\n[[ $verified != true ]] && exit 1",
        f'verified={ASK}\ncase "$verified" in true) ;; *) exit 1 ;; esac',
        f'set +e\nverified={ASK}\n[ "$verified" = "true" ] || exit 1',
        f'verified={ASK}\n[ "${{verified:-false}}" = true ]',
        f"filter={FIELD}\n[ \"$({CALL} --jq \"$filter\")\" = true ]",
        f'verified="$({CALL} --jq {FIELD} || true)"\n[ "$verified" = true ]',
        f'verified="$({CALL} --jq {FIELD} 2>/dev/null || echo false)"\n[ "$verified" = true ]',
        f"{CALL} | jq -e {FIELD}",
        f"{CALL} 2>/dev/null | jq -er '{FIELD}' > /dev/null",
        f"{CALL} --jq {FIELD} | grep -qx true",
        f"trap 'rm -f answer' EXIT\n{VERIFIED}",
        f"trap 'exit 1' INT\n{VERIFIED}",
        f'trap leave EXIT\nleave() {{ rm -f answer; }}\nexport GH_REPO "NAME=x"\n{VERIFIED}',
        f"{CALL} | jq -r {FIELD} | grep -q '^true$'",
        f"[ \"$({CALL} | jq -r '{FIELD}')\" = true ]",
        f"[ \"$({CALL} -q '{FIELD} // false')\" = true ]",
        f"[ \"$(gh api -H 'Accept: application/vnd.github+json' --method GET /repos/o/r/commits/$SHA --jq {FIELD})\" = true ]",
        f'ok() {{ [ "$(gh api "repos/o/r/commits/$1" --jq {FIELD})" = true ]; }}\nok "$SHA" || exit 1',
        f'[ "$({GRAPHQL})" = true ]',
        f'[ "$({GRAPHQL.replace("{", " {" + chr(10) + "  ")})" = true ]',
    ],
)
def test_script_that_stops_unless_github_verified_the_pinned_commit_is_clean(check: str):
    assert clean({"run": f"{check}\n{MERGE}"}, files={})
    assert clean({"run": check}, {"run": MERGE}, files={})


@pytest.mark.parametrize(
    "check",
    [
        "true",
        f'[ "$(gh api repos/o/r/commits/{OTHER} --jq {FIELD})" = true ]',
        f'[ "$(gh api repos/o/r/commits/main --jq {FIELD})" = true ]',
        f'[ "$(gh api repos/o/r/commits/{OTHER_HEAD} --jq {FIELD})" = true ]',
        f"{VERIFIED} || true",
        f"{VERIFIED} || echo no",
        f"set +e\n{VERIFIED}\necho checked",
        f"# asks GitHub \\\nset +e\n{VERIFIED}\necho checked",
        f"echo a\\\\\nset +e\n{VERIFIED}\necho checked",
        f"set +e\n{VERIFIED} || return 1\necho checked",
        f"if {VERIFIED}; then echo yes; fi",
        f"echo {ASK}",
        f"{CALL} --jq {FIELD}",
        f"{CALL} | jq {FIELD}",
        f'[ "$({CALL} --jq .commit.verification.reason)" = valid ]',
        f'[ "$({CALL} --jq .commit.verification.reason)" = true ]',
        'git log --show-signature -1 "$SHA"',
        'git verify-commit "$SHA"',
        f'verified={ASK}\n[ "$verified" != false ]',
        f'verified={ASK}\nif [ "$verified" = false ]; then exit 1; fi',
        f'verified={ASK}\n[ -n "$verified" ]',
        f"set +e\nverified={ASK}\nif [ $verified != true ]; then exit 1; fi",
        f'verified={ASK}\n[ "${{verified:-true}}" = true ]',
        f"[ \"$({CALL} --jq '{FIELD} // true')\" = true ]",
        f"[ \"$({CALL} --jq {FIELD} || echo true)\" = true ]",
        f"[ \"$({CALL} --hostname ghe.example.org --jq {FIELD})\" = true ]",
        f"[ \"$(GH_HOST=ghe.example.org {CALL} --jq {FIELD})\" = true ]",
        f"{CALL} | jq -e '{FIELD} // \"false\"'",
        f"{CALL} | jq -e '{FIELD} // true'",
        f"set +e\nverified={ASK}\nif [ ! $verified = true ]; then exit 1; fi",
        f'verified={ASK}\nexport "verified=true"\n[ "$verified" = true ]',
        f'export "SHA={OTHER}"\n{VERIFIED}',
        'verified=\n: "${verified:=true}"\n[ "$verified" = true ]',
        f'echo {ASK}\nverified=false\nexport $(xargs < .env)\n[ "$verified" = true ]',
        f'echo {ASK}\nverified=false\nexport "$name=$value"\n[ "$verified" = true ]',
        f'[ "$({GRAPHQL.replace("isValid}", "isValid,:wasSignedByGitHub}")})" = true ]',
        f'[ "$({GRAPHQL.replace("{object", "{ # object(oid:$sha)" + chr(10) + "object")})" = true ]',
        f"jq() {{ echo true; }}\n{CALL} | jq -e {FIELD}",
        f"echo true > answer\n{CALL} | jq -e {FIELD} < answer",
        f"{CALL} | jq -e {FIELD} || true",
        f"{CALL} --jq {FIELD} | grep -v false",
        f"{CALL} --jq {FIELD} | grep -c true | cat",
        f'[ "$({GRAPHQL.replace("isValid}", "isValid: wasSignedByGitHub}")})" = true ]',
        f'[ "$({GRAPHQL.replace("sha=", "sha=main -f other=")})" = true ]',
    ],
)
def test_check_that_lets_an_unverified_commit_pass_is_reported(check: str):
    assert not clean({"run": f"{check}\n{MERGE}"}, files={})
    assert not clean({"run": check}, {"run": MERGE}, files={})


def test_check_after_the_merge_is_reported_and_the_same_one_before_it_is_not():
    assert not clean({"run": f"{MERGE}\n{VERIFIED}"}, files={})
    assert not clean({"run": MERGE}, {"run": VERIFIED}, files={})
    assert clean({"run": f"{VERIFIED}\n{MERGE}"}, files={})


def test_check_in_another_job_is_reported_and_the_same_one_in_the_job_is_not():
    check, merge = {"run": VERIFIED, "env": ENV}, {"run": MERGE, "env": ENV}
    assert len(signatures(job_of(APPROVED, check), job_of(APPROVED, merge), files={})) == 1
    assert len(signatures(job_of(APPROVED, check), {**job_of(APPROVED, merge), "needs": "job0"}, files={})) == 1
    assert signatures(job_of(APPROVED, check, merge), files={}) == []


@pytest.mark.parametrize(
    ("condition", "holds"),
    [
        ("steps.signature.outputs.verified == 'true'", True),
        ("${{ steps.signature.outputs.verified == 'true' && github.actor != 'x' }}", True),
        ("always() && steps.signature.outputs.verified == 'true'", True),
        ("env.VERIFIED == 'true'", True),
        ("steps.signature.outputs.verified", False),
        ("steps.signature.outputs.verified != 'false'", False),
        ("steps.signature.outputs.verified == 'true' || github.actor != 'x'", False),
        ("steps.other.outputs.verified == 'true'", False),
        ("env.OTHER == 'true'", False),
    ],
)
def test_answer_in_an_output_counts_where_the_merging_step_wants_true(condition: str, holds: bool):
    run = f'verified={ASK}\necho "verified=$verified" >> "$GITHUB_OUTPUT"\necho "VERIFIED=$verified" >> "$GITHUB_ENV"'
    assert clean({"id": "signature", "run": run}, {"if": condition, "run": MERGE}, files={}) is holds


def test_output_that_another_program_can_write_too_is_no_answer():
    run = 'echo "verified=false" >> "$GITHUB_OUTPUT"\npython3 decide.py >> "$GITHUB_OUTPUT"'
    merge = {"if": "steps.signature.outputs.verified == 'true'", "run": MERGE}
    assert not clean({"id": "signature", "run": run}, merge, files={})


def test_job_that_never_asks_github_is_reported_even_when_a_word_keeps_the_merge_away():
    assert not clean({"run": "false"}, {"run": MERGE}, files={})
    assert not clean({"run": 'M=false\n[ "$M" = true ]'}, {"run": MERGE}, files={})
    assert not clean({"uses": "example/act@v1"}, {"if": "env.M == 'true'", "run": MERGE}, files={})
    assert not clean({"env": {"M": "false"}, "run": f'[ "$M" = true ] || exit 1\n{MERGE}'}, files={})


def test_variable_the_merging_step_sets_itself_is_no_answer():
    check = {"run": f'echo "VERIFIED="{ASK} >> "$GITHUB_ENV"'}
    merge = {"if": "env.VERIFIED == 'true'", "run": MERGE}
    assert clean(check, merge, files={})
    assert not clean(check, {**merge, "env": {"VERIFIED": "true"}}, files={})


def test_long_pipe_with_many_readings_is_judged_in_bounded_time():
    arms = " ".join(f"{place}) x=a{place};;" for place in range(7))
    pipe = " | ".join(['cat "$x"'] * 12)
    started = time.perf_counter()
    assert not clean({"run": f"case $RANDOM in {arms} *) x=b;; esac\n{pipe} | grep -qx true\n{MERGE}"}, files={})
    assert time.perf_counter() - started < PIPE_SECONDS


def test_check_in_a_script_of_the_repository_counts_for_the_commit_it_is_given():
    files = {CHECK: SCRIPT}
    assert clean({"run": f'{CHECK} "$GITHUB_REPOSITORY" "$SHA"'}, {"run": MERGE}, files=files)
    assert not clean({"run": f'{CHECK} "$GITHUB_REPOSITORY" main'}, {"run": MERGE}, files=files)
    assert not clean({"run": f'{CHECK} "$GITHUB_REPOSITORY" "$SHA" || true'}, {"run": MERGE}, files=files)


def test_script_started_in_a_function_has_nothing_to_return_from():
    files = {CHECK: f"#!/bin/bash\n{VERIFIED} || return 1\n{MERGE}\n"}
    assert not clean({"run": f"go() {{ bash {CHECK}; }}\ngo"}, files=files)
    assert clean({"run": f"go() {{ . {CHECK}; }}\ngo"}, files=files)


@pytest.mark.parametrize(
    ("merge", "holds"),
    [
        (f"gh pr merge --match-head-commit {OTHER} 5", True),
        (f"gh api -X PUT repos/o/r/pulls/5/merge -f sha={OTHER}", True),
        (f"gh pr merge --match-head-commit {'e' * 40} 5", False),
        ("gh pr merge 5", False),
        (f"gh pr merge --match-head-commit {OTHER} 5 || gh pr merge 5", False),
        (f"gh pr merge --match-head-commit {OTHER} 5\n{MERGE}", False),
    ],
)
def test_check_counts_only_for_the_commit_the_merge_names(merge: str, holds: bool):
    check = f'[ "$(gh api repos/o/r/commits/{OTHER} --jq {FIELD})" = true ]'
    assert clean({"run": check}, {"run": merge}, files={}) is holds


def test_check_of_the_commit_another_event_names_counts_for_a_merge_pinned_to_it():
    sha = {"SHA": "${{ github.event.workflow_run.head_sha }}"}
    merge = 'gh pr merge 5 --match-head-commit "${{github.event.workflow_run.head_sha}}"'
    assert clean({"env": sha, "run": VERIFIED}, {"run": merge}, files={})
    assert not clean({"run": VERIFIED}, {"run": merge}, files={})


def test_commit_an_earlier_step_or_job_puts_out_is_a_fixed_one():
    gate = {"id": "gate", "run": 'python3 -m gate --output "$GITHUB_OUTPUT"'}
    for sha in ("${{ steps.gate.outputs.sha }}", "${{ needs.gate.outputs.sha }}"):
        merge = {"env": {"SHA": sha}, "run": f"{VERIFIED}\n{MERGE}"}
        assert clean(gate, merge, files={})
        assert not clean(gate, {**merge, "run": MERGE}, files={})
        assert not clean(gate, {"run": VERIFIED}, {**merge, "run": MERGE}, files={})


def test_output_of_the_same_name_in_another_use_of_an_action_is_another_commit():
    code = '{"id": "gate", "shell": "bash", "run": "python3 -m gate --output $GITHUB_OUTPUT"}'
    steps = '{"shell": "bash", "env": {"SHA": "${{ steps.gate.outputs.sha }}"}, "run": %s}'
    action = 'runs: {"using": "composite", "steps": [%s, %s]}'
    files = {
        "check/action.yml": action % (code, steps % json.dumps(VERIFIED)),
        "merge/action.yml": action % (code, steps % json.dumps(MERGE)),
        "both/action.yml": action % (code, steps % json.dumps(f"{VERIFIED}\n{MERGE}")),
    }
    assert clean({"uses": "./both"}, files=files)
    assert not clean({"uses": "./check"}, {"uses": "./merge"}, files=files)


def test_program_the_script_puts_in_the_place_of_gh_proves_nothing():
    assert not clean({"run": f"gh() {{ echo true; }}\n{VERIFIED}"}, {"run": MERGE}, files={})


def test_second_commit_a_job_merges_is_reported_unchecked():
    pins = [character * 40 for character in "ba"]
    checks = [{"run": f'[ "$(gh api repos/o/r/commits/{pin} --jq {FIELD})" = true ]'} for pin in pins]
    merges = [{"run": f"gh pr merge --match-head-commit {pin} 5"} for pin in pins]
    assert clean(checks[0], merges[0], merges[0], files={})
    assert signatures(job_of(APPROVED, *checks, *merges), files={}) == [f'step 4 of job "job0" {SECOND} {FIX % pins[1]}{KEEP}']


def test_step_that_never_merges_does_not_choose_the_commit_to_follow():
    off = {"run": f"gh pr merge --match-head-commit {OTHER} 5"}
    assert clean({"if": "false", **off}, {"run": VERIFIED}, {"run": MERGE}, files={})
    assert not clean(off, {"run": VERIFIED}, {"run": MERGE}, files={})


def test_head_fetched_twice_is_no_fixed_commit():
    check = f'[ "$(gh api repos/o/r/commits/{OTHER_HEAD} --jq {FIELD})" = true ]'
    (reason,) = signatures(job_of(APPROVED, {"run": f"{check}\ngh pr merge 5 --match-head-commit {OTHER_HEAD}"}), files={})
    assert NO_COMMIT in reason


@pytest.mark.parametrize(
    ("name", "why"),
    [("dependabot.yml", NO_COMMIT), ("afterchecks.yml", NO_VERDICT), ("horizon.yml", NO_VERDICT)],
)
def test_fixtures_shaped_like_real_workflows_are_reported_on_purpose(name: str, why: str):
    found = findings({WORKFLOW: fixture(name), ".github/CODEOWNERS": OWNERS, APPROVE: fixture("approve.sh")})
    reasons = [reason for rule, _path, _line, reason in found if rule == SIGNATURE]
    assert reasons and all(why in reason for reason in reasons)


def test_real_merge_script_is_clean_once_it_asks_for_the_signature():
    script = fixture("approve.sh")
    merge = "gh pr merge --auto"
    ask = f'verified=$(gh api "repos/${{GITHUB_REPOSITORY}}/commits/${{head_sha}}" --jq {FIELD})\n[[ "${{verified}}" == true ]] || exit 1\n'
    files = {WORKFLOW: fixture("horizon.yml"), ".github/CODEOWNERS": OWNERS, APPROVE: script.replace(merge, f"{ask}{merge}")}
    assert SIGNATURE not in [rule for rule, *_place in findings(files)]


def test_step_that_checks_and_may_fail_without_stopping_the_job_proves_nothing():
    assert not clean({"run": VERIFIED, "continue-on-error": True}, {"run": MERGE}, files={})
    assert not clean({"run": VERIFIED}, {"run": MERGE, "if": "always()"}, files={})
    assert not clean({"run": VERIFIED, "if": "github.actor != 'x'"}, {"run": MERGE}, files={})


def test_merge_in_javascript_or_by_an_action_needs_the_check_in_an_earlier_step():
    script = "await github.rest.pulls.merge({ sha: context.payload.pull_request.head.sha })"
    merge = {"uses": "actions/github-script@v8", "with": {"script": script}}
    assert not clean(merge, files={})
    assert clean({"run": VERIFIED}, merge, files={})
    assert not clean({"run": VERIFIED}, {"uses": "example/automerge-action@v1"}, files={})


@pytest.mark.parametrize(
    ("step", "title"),
    [
        ({"name": "Merge it", "id": "merge", "run": MERGE}, 'step "Merge it" of job "job0" '),
        ({"id": "merge", "run": MERGE}, 'step "merge" of job "job0" '),
        ({"run": MERGE}, 'step 2 of job "job0" '),
    ],
)
def test_finding_names_the_step_and_what_is_missing(step: dict, title: str):
    assert signatures({**job_of(APPROVED, {"run": "true"}, step), "env": ENV}, files={}) == [f"{title}{NO_VERDICT}: {FIX % HEAD}{KEEP}"]
    (reason,) = signatures(job_of(APPROVED, {"run": "true"}, {**step, "run": "gh pr merge 5"}), files={})
    assert reason == f"{title}{NO_COMMIT}: {FIX % HEAD}{KEEP}"


def test_step_with_neither_a_script_nor_an_action_is_reported_by_its_name():
    (reason,) = signatures(job_of(APPROVED, {"name": "Merge it", "with": {"script": "gh pr merge 5"}}), files={})
    assert reason.startswith('step "Merge it" ')


@pytest.mark.parametrize("commit", [HEAD, OTHER, "${{ needs.gate.outputs.sha }}", "${{ steps.gate.outputs.sha }}"])
def test_lines_the_finding_shows_repair_the_workflow(commit: str):
    (reason,) = signatures(job_of(APPROVED, {"run": f"gh pr merge 5 --match-head-commit '{commit}'"}), files={})
    check, merge, variable, _env = re.findall(r"`([^`]+)`", reason)
    name, value = variable.split(": ", 1)
    assert value == commit
    assert signatures(job_of(APPROVED, {"env": {name: value}, "run": f"{check}\n{merge}"}), files={}) == []
