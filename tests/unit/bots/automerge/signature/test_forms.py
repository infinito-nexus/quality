import pytest

from tests.unit.bots.automerge.signature.test_answers import judged
from tests.unit.bots.automerge.support import APPROVED, job_of
from tests.unit.bots.automerge.test_signature import (
    ASK,
    CALL,
    ENV,
    FIELD,
    MERGE,
    VERIFIED,
    clean,
    signatures,
)

GIT = 'gh api "repos/$GITHUB_REPOSITORY/git/commits/$SHA"'
GO_FIELD = "{{.commit.verification.verified}}"
NODE = "query($o:String!,$r:String!,$sha:GitObjectID!){repository(owner:$o,name:$r){object(oid:$sha){...on Commit{%s}}}}"
SENT = "-f o=x -f r=y -f sha=\"$SHA\" --jq .data.repository.object.signature.isValid"


def asked(query: str) -> str:
    return f"[ \"$(gh api graphql -f query='{NODE % query}' {SENT})\" = true ]"


@pytest.mark.parametrize(
    "check",
    [
        f"verified={ASK}\n[[ $verified =~ ^true$ ]]",
        f"verified={ASK}\n[[ \"$verified\" =~ ^true$ ]] || exit 1",
        f"verified={ASK}\nif [[ ! $verified =~ true ]]; then exit 1; fi",
        f"[ \"$({CALL} --template '{GO_FIELD}')\" = true ]",
        f"[ \"$({CALL} -t '{{{{ .commit.verification.verified }}}}')\" = true ]",
        f'[ "$(timeout 30 {CALL} --jq {FIELD})" = true ]',
        f'[ "$(timeout --signal=KILL 1m {CALL} --jq {FIELD})" = true ]',
        f'[ "$(command {CALL} --jq {FIELD})" = true ]',
        f"timeout 30s {CALL} --jq {FIELD} | grep -qx true",
        f"[ \"$({CALL} --jq '.commit.verification | .verified')\" = true ]",
        f"[ \"$({CALL} --jq '.commit | .verification | .verified')\" = true ]",
        f"{CALL} | jq -e '.commit.verification | .verified == true'",
        f'[ "$({GIT} --jq .verification.verified)" = true ]',
        f"{GIT} | jq -e .verification.verified",
        '[ "$(gh api repos/o/r/git/commits/$SHA --jq .verification.verified)" = true ]',
        asked("signature{isValid state}"),
        asked("signature { state isValid wasSignedByGitHub }"),
        asked("oid signature{isValid}"),
        asked("oid messageHeadline signature{isValid} committedDate"),
        f"export GH_HOST=github.com\n{VERIFIED}",
        f"[ \"$(GH_HOST=github.com {CALL} --jq {FIELD})\" = true ]",
        f"[ \"$({CALL} --hostname github.com --jq {FIELD})\" = true ]",
        f"{CALL} | jq {FIELD} -e",
        f"{CALL} > answer.json\n[ \"$(jq {FIELD} -r answer.json)\" = true ]",
        f"{CALL} --jq {FIELD} | grep -q -m1 true",
        f"{CALL} --jq {FIELD} | grep -q -e true",
        f"{CALL} --jq {FIELD} | grep -qxe true",
        f'[ "$(gh api "$GITHUB_API_URL/repos/$GITHUB_REPOSITORY/commits/$SHA" --jq {FIELD})" = true ]',
    ],
)
def test_other_usual_form_of_the_check_counts(check: str):
    assert judged(check, {}) == {True}


@pytest.mark.parametrize(
    "check",
    [
        f"verified={ASK}\n[[ $verified =~ ^(true|false)$ ]]",
        f"verified={ASK}\n[[ $verified =~ e$ ]]",
        f"verified={ASK}\n[[ true =~ $verified ]]",
        f"verified={ASK}\n[[ ! $verified =~ ^false$ ]]",
        f"verified={ASK}\n[[ ! $verified =~ ^true$ ]]",
        f"[ \"$({CALL} --template '{{{{.commit.verification.reason}}}}')\" = true ]",
        f"[ \"$({CALL} --template 'true')\" = true ]",
        f"[ \"$({CALL} --template '{{{{if .commit}}}}true{{{{end}}}}')\" = true ]",
        f"[ \"$({CALL} --template '{GO_FIELD}' --jq {FIELD})\" = true ]",
        f'[ "$(timeout {CALL} --jq {FIELD})" = true ]',
        '[ "$(timeout 30 cat answer)" = true ]',
        f"[ \"$({CALL} --jq '.commit | .verified')\" = true ]",
        f"[ \"$({CALL} --jq '.commit.verification.verified | not')\" = true ]",
        f"[ \"$({CALL} --jq '.commit.verification.verified | true')\" = true ]",
        f"[ \"$({CALL} --jq '.commit.verification, .commit | .verified')\" = true ]",
        f'[ "$({GIT} --jq .commit.verification.verified)" = true ]',
        f'[ "$({CALL} --jq .verification.verified)" = true ]',
        f'[ "$({GIT} --jq .verification.reason)" = true ]',
        '[ "$(gh api repos/o/r/git/commits/main --jq .verification.verified)" = true ]',
        '[ "$(gh api repos/o/r/git/tags/$SHA --jq .verification.verified)" = true ]',
        asked("signature{isValid: wasSignedByGitHub}"),
        asked("signature{isValid : wasSignedByGitHub}"),
        asked("signature{other: isValid}"),
        asked("signature{isValid @skip(if: true)}"),
        asked("signature: author{isValid}"),
        asked("parents{nodes{signature{isValid}}}"),
        f"export GH_HOST=example.com\n{VERIFIED}",
        f"export GH_HOST=\"$OTHER\"\n{VERIFIED}",
        f"[ \"$(GH_HOST=example.com {CALL} --jq {FIELD})\" = true ]",
        f"[ \"$({CALL} --hostname example.com --jq {FIELD})\" = true ]",
        f"export GH_CONFIG_DIR=folder\n{VERIFIED}",
    ],
)
def test_form_that_does_not_read_the_answer_proves_nothing(check: str):
    assert judged(check, {}) == {False}


@pytest.mark.parametrize(
    ("host", "counts"),
    [("github.com", True), ("example.com", False), ("${{ vars.HOST }}", False)],
)
def test_host_in_the_environment_counts_only_as_github_itself(host: str, counts: bool):
    assert clean({"env": {"GH_HOST": host}, "run": VERIFIED}, {"run": MERGE}, files={}) == counts


@pytest.mark.parametrize(
    ("shell", "holds"),
    [
        ("bash -e {0}", True),
        ("bash -euo pipefail {0}", True),
        ("/usr/bin/bash --noprofile --norc -eo pipefail {0}", True),
        ("bash {0}", False),
        ("bash -uo pipefail {0}", False),
        ("bash -c 'bash -e {0} || true'", False),
        ("bash -n -e {0}", False),
        ("sudo bash -e {0}", False),
    ],
)
def test_check_on_a_line_of_its_own_needs_a_shell_that_stops_at_errors(shell: str, holds: bool):
    assert clean({"shell": shell, "run": f"{VERIFIED}\n{MERGE}"}, files={}) is holds


@pytest.mark.parametrize(("first", "holds"), [("#!/bin/bash -e", True), ("#!/bin/bash -eu", True), ("#!/bin/bash", False), ("#!/bin/bash -u", False), ("#!/usr/bin/env -S bash -e", True)])
def test_options_in_the_first_line_of_a_script_count_when_it_is_started_by_its_name(first: str, holds: bool):
    files = {"ci/check.sh": f"{first}\n{VERIFIED}\necho went on\n"}
    assert clean({"run": f"./ci/check.sh\n{MERGE}"}, files=files) is holds
    assert not clean({"run": f"bash ci/check.sh\n{MERGE}"}, files=files)


KEPT = f"verified={ASK}"
VERIFIED_IN_QUOTES = f'[ "$(gh api repos/$GITHUB_REPOSITORY/commits/$SHA --jq {FIELD})" = true ]'


@pytest.mark.parametrize(
    "script",
    [
        f"way={FIELD}\nif [ -f x ]; then way=true; fi\n[ \"$({CALL} --jq \"$way\")\" = true ]",
        f"declare -i verified\n{KEPT}\n[ \"$verified\" = 0 ]",
        f"mode=strict\neval \"$CODE\"\nif [ \"$mode\" = strict ]; then {VERIFIED}; fi",
        f"mode=strict\nsource \"$CODE\"\nif [ \"$mode\" = strict ]; then {VERIFIED}; fi",
    ],
)
def test_text_another_command_may_change_proves_nothing(script: str):
    assert judged(script, {}) == {False}


def test_text_the_script_still_holds_as_it_was_written_counts():
    assert judged(f"way={FIELD}\n[ \"$({CALL} --jq \"$way\")\" = true ]", {}) == {True}
    assert judged(f"mode=strict\ndate\nif [ \"$mode\" = strict ]; then {VERIFIED}; fi", {}) == {True}
    assert judged(f"declare -i tries=0\ndeclare -l word=A\n{VERIFIED}", {}) == {True}


PUT_OUT = {"id": "s", "run": f'{KEPT}\necho "verified=$verified" >> "$GITHUB_OUTPUT"'}
TITLED = 'echo "title=${{ github.event.pull_request.title }}" >> "$GITHUB_OUTPUT"'


@pytest.mark.parametrize(
    "check",
    [
        f'read -r verified < <({CALL} --jq {FIELD})\n[ "$verified" = true ]',
        f'printf -v verified %s {ASK}\n[ "$verified" = true ]',
        f"[ \"$({CALL} --jq {FIELD} | tr -d ' ')\" = true ]",
        f'ask() {{ date; {CALL} --jq {FIELD}; }}\n[ "$(ask)" = true ]',
        f"[ \"$({CALL} --jq 'if {FIELD} then true else false end')\" = true ]",
        f"[ \"$({CALL} --jq '{FIELD} // \"no\"')\" = true ]",
        f"{CALL} | jq -e '{FIELD} and .commit.verification.reason == \"valid\"'",
        f"[ -n \"$({CALL} --jq 'select({FIELD}) | .sha')\" ]",
        f"{KEPT}\n[[ $verified == t* ]]",
        f'{KEPT}\n[ "x$verified" = xtrue ]',
        f'ok=0\nif {VERIFIED}; then ok=1; fi\nif (( ! ok )); then exit 1; fi',
        f"{CALL} --jq '\"verified=\\({FIELD})\"' | grep -qx verified=true",
        f"[ \"$({CALL} --jq '{FIELD}|@json')\" = true ]",
        f"{CALL} | grep -q '\"verified\":true'",
        f"{CALL} | command jq -e {FIELD}",
        f"{CALL} | env jq -e {FIELD}",
        f"{CALL} | jq --arg name word -e {FIELD}",
        f"{CALL} --jq {FIELD} | egrep -q '^true$'",
        f"{CALL} --jq {FIELD} | fgrep -qx true",
        f"{CALL} --jq {FIELD} | grep -c true",
        f"bash -c '{VERIFIED_IN_QUOTES}'",
        f'status=0\n{VERIFIED} || status=$?\n[ "${{status:-0}}" -eq 0 ]',
        f'check() {{ {VERIFIED}; }}\nfor each in check date; do "$each" || exit 1; done',
        f"trap 'exit 0' TERM\n{VERIFIED}",
        f"trap 'exit 0' EXIT\n{VERIFIED} || exit 1\n{MERGE}",
        f'errors=0\n{VERIFIED} || errors=$((errors + 1))\n[ "$errors" -eq 0 ]',
        f'for i in $(seq "$MAX"); do verified={ASK}; [ "$verified" = true ] && break; done\n[ "$verified" = true ]',
        f'for i in 1 2 3; do {VERIFIED} && break; if [ "$i" -eq 3 ]; then exit 1; fi; sleep 5; done',
        f"[ \"$({CALL} --jq '{FIELD}|tostring')\" = true ]",
        f'[ "$(env GH_PAGER= {CALL} --jq {FIELD})" = true ]',
        f'[ "$(/usr/bin/{CALL} --jq {FIELD})" = true ]',
        f'[ "$(timeout -k 5 30 {CALL} --jq {FIELD})" = true ]',
        f"{CALL} > answer.json\ntimeout 5 jq -e {FIELD} answer.json",
        f'[ "$(gh api --cache 60s "repos/$GITHUB_REPOSITORY/commits/$SHA" --jq {FIELD})" = true ]',
        f'[ "$(gh api --paginate "repos/$GITHUB_REPOSITORY/commits/$SHA" --jq {FIELD})" = true ]',
    ],
)
def test_form_the_readme_names_as_reported_is_reported(check: str):
    assert judged(check, {}) == {False}


@pytest.mark.parametrize(
    "steps",
    [
        [PUT_OUT, {"if": "fromJSON(steps.s.outputs.verified)", "run": MERGE}],
        [{"run": f'{VERIFIED} || exit 0\necho "OK=true" >> "$GITHUB_ENV"'}, {"if": "env.OK == 'true'", "run": MERGE}],
        [{"run": f"{CALL} > answer.json"}, {"run": f'[ "$(jq -r {FIELD} answer.json)" = true ]\n{MERGE}'}],
        [PUT_OUT, {"if": "steps.s.outputs.verified == 1", "run": MERGE}],
        [PUT_OUT, {"env": {"OK": "${{ steps.s.outputs.verified == 'true' }}"}, "run": f'[ "$OK" = true ] || exit 1\n{MERGE}'}],
        [PUT_OUT, {"env": {"OK": "${{ steps.s.outputs.verified || 'false' }}"}, "run": f'[ "$OK" = true ] || exit 1\n{MERGE}'}],
        [PUT_OUT, {"if": "steps.s.outputs.verified != 'true'", "uses": "actions/github-script@v7", "with": {"script": "core.setFailed('no')"}}, {"run": MERGE}],
        [{**PUT_OUT, "run": f"{PUT_OUT['run']}\n{TITLED}"}, {"if": "steps.s.outputs.verified == 'true'", "run": MERGE}],
        [
            {"id": "s", "run": VERIFIED, "continue-on-error": True},
            {"env": {"RESULT": "${{ steps.s.outcome }}"}, "run": f'[ "$RESULT" = success ]\n{MERGE}'},
        ],
        [{"run": f'[ "$(gh api "repos/$GITHUB_REPOSITORY/commits/$GITHUB_SHA" --jq {FIELD})" = true ]\ngh pr merge --match-head-commit "$GITHUB_SHA" "$URL"'}],
    ],
)
def test_steps_the_readme_names_as_reported_are_reported(steps: list):
    assert not clean(*steps, files={})


@pytest.mark.parametrize(
    "check",
    [
        f"{KEPT}\n[ $verified =~ true ]",
        '[ "$(gh api graphql -f query=\'{query}\' -f o=x -f r=y -f sha="$SHA" -f sha=other --jq {way})" = true ]',
        f'[ "$(gh api -X PATCH "repos/$GITHUB_REPOSITORY/commits/$SHA" --jq {FIELD})" = true ]',
        f'[ "$(gh api -f a=b "repos/$GITHUB_REPOSITORY/commits/$SHA" --jq {FIELD})" = true ]',
        "some-runner ci/check.sh",
        f"ask() {{ {CALL} --jq {FIELD}; }}\nif [ -f x ]; then ask() {{ echo true; }}; fi\n[ \"$(ask)\" = true ]",
    ],
)
def test_question_that_may_be_another_one_does_not_count(check: str):
    text = check.replace("{query}", NODE % "signature{isValid}").replace("{way}", ".data.repository.object.signature.isValid")
    assert judged(text, {"ci/check.sh": f"set -e\n{VERIFIED}\n"}) == {False}


@pytest.mark.parametrize(
    "script",
    [
        'if [ "$MODE" == strict ]; then {check} || exit 1; fi',
        'if [[ "$MODE" = strict ]]; then {check} || exit 1; fi',
        "mode=loose\nmain() {{ local mode; if [ -z \"$mode\" ]; then {check} || exit 1; fi; }}\nmain",
    ],
)
@pytest.mark.parametrize(("shell", "container", "holds"), [("bash", "", True), ("sh", "", False), ("", "alpine", False), ("bash", "alpine", True), ("", "", True)])
def test_script_that_means_another_thing_in_sh_counts_only_in_bash(script: str, shell: str, container: str, holds: bool):
    step = {"env": {"MODE": "strict"}, "run": f"{script.format(check=VERIFIED)}\n{MERGE}", **({"shell": shell} if shell else {})}
    job = {**job_of(APPROVED, step), **({"container": container} if container else {}), "env": ENV}
    assert (signatures(job, files={}) == []) is holds


@pytest.mark.parametrize(
    ("script", "holds"),
    [
        ("{ask} > answer.json\njq -e {field} answer.json", True),
        ('{ask} > answer.json\ncat other > "$PWD/answer.json"\njq -e {field} answer.json', False),
        ("(sleep 1; cat other > answer.json) &\n{ask} > answer.json\njq -e {field} answer.json", False),
        ("(sleep 1; cat other > log) &\n{ask} > answer.json\njq -e {field} answer.json", True),
    ],
)
def test_answer_in_a_file_counts_while_nothing_else_can_write_the_file(script: str, holds: bool):
    assert judged(script.format(ask=CALL, field=FIELD), {}) == {holds}
