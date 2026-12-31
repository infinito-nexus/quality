import pytest

from tests.unit.bots.automerge.test_signature import (
    ASK,
    CALL,
    FIELD,
    GRAPHQL,
    MERGE,
    clean,
)

KEPT = f'answer="$({CALL})"'
FILED = f"{CALL} > answer.json"
WHOLE_GRAPHQL = GRAPHQL.partition(" --jq ")[0]
FORGED = '{"commit":{"verification":{"verified":true}}}'


def judged(check: str, files: dict) -> set:
    """
    Args:
        check: Lines of a script.
        files: Path to text of the other tracked files.

    Returns:
        Whether a job is clean that merges behind them in the same script,
        and one that merges in the next step.
    """
    return {clean({"run": f"{check}\n{MERGE}"}, files=files), clean({"run": check}, {"run": MERGE}, files=files)}


@pytest.mark.parametrize(
    "check",
    [
        f'{KEPT}\nverified=$(jq -r {FIELD} <<<"$answer")\n[ "$verified" = true ]',
        f'{KEPT}\nverified=$(echo "$answer" | jq -r {FIELD})\nif [ "$verified" != true ]; then exit 1; fi',
        f"{KEPT}\n[ \"$(printf '%s' \"$answer\" | jq -r {FIELD})\" = true ]",
        f"{KEPT}\n[ \"$(printf '%s\\n' \"$answer\" | jq -r {FIELD})\" = true ]",
        f'{KEPT}\njq -e {FIELD} <<<"$answer"',
        f'{KEPT}\njq -e {FIELD} <<<"$answer" > /dev/null || exit 1',
        f"{KEPT}\njq -e {FIELD} <<EOF\n$answer\nEOF",
        f'{KEPT}\necho "$answer" | jq -e "{FIELD} == true" > /dev/null',
        f'{KEPT}\nsignature=$(jq .commit.verification <<<"$answer")\n[ "$(jq .verified <<<"$signature")" = true ]',
        f'answer="$({WHOLE_GRAPHQL})"\njq -e .data.repository.object.signature.isValid <<<"$answer"',
        f'verified={ASK}\necho "$verified" | grep -qx true',
        f'verified={ASK}\ngrep -qx true <<<"$verified"',
        f'{FILED}\n[ "$(jq -r {FIELD} answer.json)" = true ]',
        f"{FILED}\njq -e {FIELD} ./answer.json",
        f"{FILED}\njq -e {FIELD} < answer.json",
        f"{FILED}\ncat answer.json | jq -e {FIELD}",
        f'{FILED}\nanswer=$(<answer.json)\njq -e {FIELD} <<<"$answer"',
        f'{FILED}\nanswer=$(cat answer.json)\njq -e {FIELD} <<<"$answer"',
        f'file="$RUNNER_TEMP/answer.json"\n{CALL} > "$file"\njq -e {FIELD} "$file"',
        f'file=$(mktemp)\nother=$(mktemp)\n{CALL} > "$file"\ndate > "$other"\njq -e {FIELD} "$file"\nrm -f "$file"',
        f"{CALL} | jq . > answer.json\njq -e {FIELD} answer.json",
        f"{CALL} --jq {FIELD} > verified\ngrep -qx true verified",
        f'ok() {{ jq -e {FIELD} <<<"$1"; }}\n{KEPT}\nok "$answer" || exit 1',
        f"ok() {{ jq -e {FIELD}; }}\n{CALL} | ok || exit 1",
        f"date > answer.json\n{FILED}\njq -e {FIELD} answer.json",
        f'{FILED}\necho "GitHub answered"\ndate\ncat answer.json\nsleep 1\njq -e {FIELD} answer.json',
        f"{FILED}\negrep -q sha answer.json\ndiff answer.json other.json || true\njq -e {FIELD} answer.json",
        f'{FILED}\ngh pr comment "$URL" --body "asked GitHub"\njq -e {FIELD} answer.json',
        f"{KEPT}\nmake\njq -e {FIELD} <<<\"$answer\"",
        f'gh() {{ command gh "$@"; }}\n{KEPT}\njq -e {FIELD} <<<"$answer"',
    ],
)
def test_answer_kept_as_json_and_read_by_jq_later_is_followed(check: str):
    assert judged(check, {}) == {True}


@pytest.mark.parametrize(
    "check",
    [
        f'{KEPT}\njq -r .commit.verification.reason <<<"$answer"',
        f'{KEPT}\n[ "$(jq -r .commit.verification.reason <<<"$answer")" = valid ]',
        f'{KEPT}\njq -e {FIELD} <<<"$answer" || true',
        f'{KEPT}\njq {FIELD} <<<"$answer"',
        f'{KEPT}\njq -e .verification.verified <<<"$answer" || jq -e .sha <<<"$answer"',
        f'{KEPT}\necho "$answer" | jq -e {FIELD} | cat',
        f"{KEPT}\njq -e {FIELD} <<<'{FORGED}'",
        f"answer='{FORGED}'\njq -e {FIELD} <<<\"$answer\"",
        f"{KEPT}\nanswer='{FORGED}'\njq -e {FIELD} <<<\"$answer\"",
        f"jq -e {FIELD} answer.json",
        f"{FILED}\njq -e {FIELD} other.json",
        f"{FILED}\njq -e {FIELD} answer.json || true",
        f"{FILED}\necho '{FORGED}' > answer.json\njq -e {FIELD} answer.json",
        f"{FILED}\necho '{FORGED}' > ./answer.json\njq -e {FIELD} answer.json",
        f"{FILED}\necho '{FORGED}' | tee answer.json\njq -e {FIELD} answer.json",
        f"{FILED}\n(echo '{FORGED}' > answer.json)\njq -e {FIELD} answer.json",
        f"{FILED}\n{{ echo '{FORGED}'; }} > answer.json\njq -e {FIELD} answer.json",
        f"{FILED}\nmv other.json answer.json\njq -e {FIELD} answer.json",
        f"{FILED}\nif [ -f x ]; then cp other.json answer.json; fi\njq -e {FIELD} answer.json",
        f"{FILED}\ncd sub\njq -e {FIELD} answer.json",
        f'{FILED}\nbash -c "cp other.json answer.json"\njq -e {FIELD} answer.json',
        f"{FILED}\ncurl --output=answer.json https://example.com\njq -e {FIELD} answer.json",
        f"{FILED}\ndd of=answer.json < other.json\njq -e {FIELD} answer.json",
        f"{FILED}\npython3 tool.py\njq -e {FIELD} answer.json",
        f"{FILED}\nmake answers\njq -e {FIELD} answer.json",
        f"{FILED}\ngit checkout -- .\njq -e {FIELD} answer.json",
        f"{FILED}\nsort -oanswer.json other.json\njq -e {FIELD} answer.json",
        f"{FILED}\ngh run download 5\njq -e {FIELD} answer.json",
        f"{FILED}\nother=$(unzip -o answers.zip)\njq -e {FIELD} answer.json",
        f"{FILED}\npushd sub\njq -e {FIELD} answer.json",
        f"date > answer.json\n{CALL} | tee -a answer.json\njq -e {FIELD} answer.json",
        f"{FILED}\njq -e {FIELD} answer.json other.json",
        f"{FILED}\necho '{FORGED}' | tee answer.json | jq -e {FIELD} answer.json",
        f"grep() {{ :; }}\n{CALL} --jq {FIELD} | grep -qx true",
        f"if [ -f x ]; then ask() {{ {CALL}; }}; else ask() {{ echo '{FORGED}'; }}; fi\nask | jq -e {FIELD}",
        f"{CALL} >> answer.json\njq -e {FIELD} answer.json",
        f"if [ -f x ]; then {FILED}; fi\njq -e {FIELD} answer.json",
        f"({FILED}) &\njq -e {FIELD} answer.json",
        f"{CALL} | tee answer.json | jq -e {FIELD} answer.json",
        f"echo '{FORGED}' > answer.json | {CALL} > answer.json\njq -r {FIELD} answer.json | grep -qx true",
        f"echo '{FORGED}' > ./answer.json | {CALL} | tee answer.json\njq -r {FIELD} answer.json | grep -qx true",
        f"{{ echo go; echo '{FORGED}' > answer.json; }} | {CALL} | tee answer.json\njq -r {FIELD} answer.json | grep -qx true",
        f"for each in 1; do echo '{FORGED}' > answer.json; done | {CALL} | tee answer.json\njq -r {FIELD} answer.json | grep -qx true",
        f"write() {{ echo '{FORGED}' > answer.json; }}\nwrite | {CALL} | tee answer.json\njq -r {FIELD} answer.json | grep -qx true",
        f"echo $(echo '{FORGED}' > answer.json) | {CALL} | tee answer.json\njq -r {FIELD} answer.json | grep -qx true",
        f'ask() {{ {CALL}; }}\necho() {{ command echo true; }}\n{KEPT}\necho "$answer" | grep -qx true',
        f'cat() {{ {CALL}; }}\n[ "$(command cat other.json | jq -r {FIELD})" = true ]',
        f'cat() {{ {CALL}; }}\n[ "$(timeout 5 cat other.json | jq -r {FIELD})" = true ]',
        f'jq() {{ {CALL} --jq {FIELD}; }}\n[ "$(command jq -r {FIELD} other.json)" = true ]',
        f"eval -- 'set +e'\n{KEPT}\njq -e {FIELD} <<<\"$answer\"\necho checked",
        f"{KEPT}\n{{ jq -e {FIELD}; }} < other.json",
        f"{CALL} | {{ jq -e {FIELD}; }} < other.json",
        "gh api repos/o/r/commits/main > answer.json\n" + f"jq -e {FIELD} answer.json",
        f"echo '{FORGED}' > answer.json\n{CALL} | tee -a answer.json\njq -r {FIELD} answer.json | grep -qx true",
        f"file=answer.json\nif [ -f x ]; then file=other.json; fi\n{CALL} | tee \"$file\"\njq -r {FIELD} answer.json | grep -qx true",
    ],
)
def test_json_that_is_no_answer_about_the_pinned_commit_proves_nothing(check: str):
    assert judged(check, {}) == {False}


def test_answer_handed_to_a_script_of_the_repository_is_followed():
    files = {"ci/ok.sh": f"#!/bin/bash\njq -e {FIELD} answer.json\n", "ci/fed.sh": f"#!/bin/bash\njq -e {FIELD}\n"}
    assert judged(f"{FILED}\nci/ok.sh", files) == {True}
    assert judged(f"{CALL} | ci/fed.sh", files) == {True}
    assert judged("ci/ok.sh", files) == {False}
    assert judged("cat other.json | ci/fed.sh", files) == {False}


def test_answer_put_out_as_json_is_read_in_the_next_step():
    ask = {"id": "s", "run": f'{KEPT}\necho "json=$answer" >> "$GITHUB_OUTPUT"'}
    read = {"env": {"ANSWER": "${{ steps.s.outputs.json }}"}, "run": f'jq -e {FIELD} <<<"$ANSWER"\n{MERGE}'}
    assert clean(ask, read, files={})
    assert not clean({**ask, "run": 'echo "json=$(cat other)" >> "$GITHUB_OUTPUT"'}, read, files={})


@pytest.mark.parametrize(
    ("ask", "holds"),
    [
        (f"{CALL} > answer.json\njq -e {FIELD} answer.json", True),
        (f"answer=$({CALL})\njq -e {FIELD} <<< \"$answer\"", True),
        (f"{CALL} | jq -e {FIELD}", True),
        (f"{CALL} > answer.json || true\njq -e {FIELD} answer.json", False),
        (f"{CALL} | tee answer.json\njq -e {FIELD} answer.json", False),
        (f"for try in 1 2 3; do {CALL} > answer.json && break; sleep 1; done\njq -e {FIELD} answer.json", False),
        (f"for try in 1 2 3; do {CALL} > answer.json && break; sleep 1; done\n[ \"$(jq -r {FIELD} answer.json)\" = true ]", True),
        (f"{CALL} > answer.json || exit 1\njq -e {FIELD} answer.json", True),
        (f"if {CALL} > answer.json; then jq -e {FIELD} answer.json; else exit 1; fi", True),
        (f"set +e\n{CALL} > answer.json\nset -e\njq -e {FIELD} answer.json", False),
        (f"answer=$({CALL}) || true\njq -e {FIELD} <<< \"$answer\"", False),
        (f"answer=$({CALL} || true)\necho \"$answer\" | jq -e {FIELD}", False),
        (f"{CALL} > answer.json || true\n[ \"$(jq -r {FIELD} answer.json)\" = true ]", True),
        (f"{CALL} --jq {FIELD} > answer.txt || true\ngrep -qx true answer.txt", True),
    ],
)
def test_jq_that_has_to_fail_reads_an_answer_that_is_there_for_sure(ask: str, holds: bool):
    assert clean({"run": f"{ask}\n{MERGE}"}, files={}) is holds


@pytest.mark.parametrize(
    "between",
    [
        "tmp() { mktemp; }\nfirst=$(tmp)\nsecond=$(tmp)\n{call} > \"$first\"\necho '{\"commit\":0}' > \"$second\"\njq -e {field} \"$second\"",
        "{call} > \"$name\"\nread -r name\njq -e {field} \"$name\"",
        "{call} > answer.json\ncp other/answer.json .\njq -e {field} answer.json",
        "{call} > answer.json\ngit checkout main .\njq -e {field} answer.json",
        "{call} > answer.json\npython3 ci/change.py\njq -e {field} answer.json",
        "{call} > answer.json\nnode ci/change.js\njq -e {field} answer.json",
        "{call} > answer.json\necho '{{}}' | tee {{answer.json,copy}}\njq -e {field} answer.json",
        "{call} > answer.json\necho '{{}}' | tee answer.js{{on,}}\njq -e {field} answer.json",
        "set +e\ntrap 'cp other answer.json; echo a > answer.json' ERR\n{call} > answer.json\nfalse\njq -e {field} answer.json || exit 1",
        "{call} --jq {field} > answer\necho 'true ' 1<> answer\n[ \"$(head -n 1 answer)\" = 'true ' ] || exit 1",
        "{call} --jq {field} > answer\necho true 1<> answer\n[ \"$(cat answer)\" = true ] || exit 1",
    ],
)
def test_file_that_may_be_another_one_holds_no_answer(between: str):
    script = between.replace("{call}", CALL).replace("{field}", FIELD)
    assert not clean({"run": f"{script}\n{MERGE}"}, files={"ci/change.py": "print(1)\n", "ci/change.js": "console.log(1)\n"})
