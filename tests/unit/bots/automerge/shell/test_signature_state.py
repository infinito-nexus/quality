import pytest

from tests.unit.bots.automerge.signature.test_answers import judged
from tests.unit.bots.automerge.test_signature import (
    ASK,
    CALL,
    FIELD,
    MERGE,
    OTHER,
    VERIFIED,
    clean,
)

ARGS, SAY = "ci/args.sh", "ci/say.sh"
BY_ARGUMENT = f'[ "$(gh api "repos/o/r/commits/$1" --jq {FIELD})" = true ]'
BY_NAME = f'[ "$(gh api "repos/o/r/commits/$commit" --jq {FIELD})" = true ]'
FILED = f"{CALL} > answer.json"
FROM_FILE = f"jq -e {FIELD} answer.json"
WRITTEN = f'ok={ASK}\necho "ok=$ok" >> "$GITHUB_OUTPUT"'
GATED = {"if": "steps.check.outputs.ok == 'true'", "run": MERGE}
UNLESS_ZERO = 'if [ "$code" != 0 ]; then exit 1; fi'


@pytest.mark.parametrize(
    ("before", "sourced", "holds"),
    [
        (f'set -- "$SHA"\n. {ARGS}', "echo hello", True),
        (f'set -- "$SHA"\n. {ARGS} x', "echo hello", True),
        (f". {ARGS}", 'set -- "$SHA"', True),
        (f'set -- "$SHA"\n. {ARGS}', f"set -- {OTHER}", False),
        (f'set -- "$SHA" {OTHER}\n. {ARGS}', "shift", False),
        (f'set -- "$SHA" {OTHER}\n. {ARGS}', "shift\nreturn 0", False),
        (f"set -- {OTHER}\n. {ARGS} x", 'set -- "$SHA"', False),
        (f'set -- {OTHER}\nwhile true; do . {ARGS} "$SHA"; done', "break", False),
    ],
)
def test_arguments_that_a_sourced_file_changes_are_those_behind_it(before: str, sourced: str, holds: bool):
    assert judged(f"{before}\n{BY_ARGUMENT}", {ARGS: f"{sourced}\n"}) == {holds}


def test_arguments_behind_a_sourced_file_nobody_knows_are_unknown():
    assert judged(f'set -- "$SHA"\n. "$OTHER"\n{BY_ARGUMENT}', {}) == {False}


def test_arguments_that_a_function_changes_are_its_own():
    assert judged(f'leave() {{ set -- {OTHER}; }}\nset -- "$SHA"\nleave\n{BY_ARGUMENT}', {}) == {True}


@pytest.mark.parametrize(("prefix", "holds"), [("", True), ("other=x ", True), (f"commit={OTHER} ", False)])
def test_variable_set_in_front_of_a_sourced_file_counts_in_it(prefix: str, holds: bool):
    assert judged(f'commit="$SHA"\n{prefix}. ci/check.sh', {"ci/check.sh": f"{BY_NAME}\n"}) == {holds}


@pytest.mark.parametrize(
    ("value", "holds"),
    [
        ("$(date)", True),
        ("$(date -u '+%Y-%m-%d %H:%M')", True),
        ("$(date -d yesterday +%s)", True),
        ("$(git rev-parse --short HEAD)", True),
        ('$(basename "$0")', True),
        ("$(wc -l < README.md)", True),
        ('$(mktemp "$RUNNER_TEMP/x.XXXX")', True),
        ("$(gh pr view 5 --json number --jq .number)", True),
        ("$(gh api user --jq '.login')", True),
        ("$(gh pr list --json number --jq '.[0].number')", True),
        ("$(gh api repos/o/r/pulls/5 --jq=.head.sha)", True),
        ('$(gh api "repos/$GITHUB_REPOSITORY/commits/main" -q .sha)', True),
        ("${{ github.event.pull_request.number }}", True),
        ("${{ github.head_ref }}", True),
        ("$(date +%Y%nok=true)", False),
        ("$(date +%-nok=true)", False),
        ("$(date '+%Y%nok=true%nid')", False),
        ("$(date -f days.txt)", False),
        ("$(git rev-parse HEAD ok=true)", False),
        ("$(git rev-parse HEAD^@)", False),
        ("$(git rev-parse a..b)", False),
        ("$(basename -a a b)", False),
        ('$(basename "$BODY")', False),
        ("$(dirname a b)", False),
        ("$(wc -l a b)", False),
        ("$(cat id)", False),
        ('$(jq -nr --arg id "$BODY" $id .id)', False),
        ("$(gh pr view 5 .id)", False),
        ("$(gh pr view 5\ncat id --jq .id)", False),
        ("$(gh pr view 5 # --jq .id\n)", False),
        ("$(gh pr list # --jq .id\n)", False),
        ("$(gh pr list --head \"${GITHUB_REF#refs/heads/}\" --json number --jq '.[0].number')", True),
        ("$(date\ncat id)", False),
        ("$(gh pr view 5 \\\n--json id --jq .id)", True),
        ("$(gh pr list --json url --jq '.[].url')", False),
        ("$(gh api https://example.test/payload --jq .id)", False),
        ("$(gh api https://example.test/payload --jq=.id)", False),
        ('$(gh api "repos/$BODY" --jq .id)', False),
        ("$(gh api repos/o/r/pulls/../contents/a.json --jq .id)", False),
        ("$(gh api repos/o/r/contents/a.json -H Accept:application/vnd.github.raw --jq .id)", False),
        ("$(gh api repos/o/r/deployments/5 --jq .payload.id)", False),
        ("$(gh api repos/o/r/commits/main/check-runs --jq .check_runs[0].external_id)", False),
        ("${{ inputs.name }}", False),
        ("${{ steps.x.outputs.id }}", False),
        ("${{ github.event.client_payload.id }}", False),
        ("${{ github.event.release.name }}", False),
        ("$(jq -r .login)", False),
        ("$(jq -r < payload.json '.login')", False),
        ('$(gh pr view "$url")', False),
        ("$(gh pr view 5 --json body --jq '.body, .id')", False),
    ],
)
def test_value_that_may_hold_a_line_break_can_begin_another_output(value: str, holds: bool):
    check = {"id": "check", "run": f'{WRITTEN}\necho "day={value}" >> "$GITHUB_OUTPUT"'}
    assert clean(check, GATED, files={}) is holds


@pytest.mark.parametrize(("line", "holds"), [("echo seen=yes", True), ("echo ok=true", False)])
def test_file_that_runs_a_second_time_writes_its_output_again(line: str, holds: bool):
    asked = f'echo "ok="{ASK} >> "$GITHUB_OUTPUT"\nbash {SAY}\n'
    check = {"id": "check", "run": asked * 2}
    assert clean(check, GATED, files={SAY: f'{line} >> "$GITHUB_OUTPUT"\n'}) is holds


@pytest.mark.parametrize(("name", "holds"), [("other.json", True), ("answer.json", False)])
def test_file_that_runs_a_second_time_writes_its_file_again(name: str, holds: bool):
    assert judged(f"{FILED}\nbash {SAY}\n{FILED}\nbash {SAY}\n{FROM_FILE}", {SAY: f'echo "$BODY" > {name}\n'}) == {holds}


@pytest.mark.parametrize(
    ("name", "holds"),
    [
        ("$GITHUB_STEP_SUMMARY", True),
        ("$TARGET.log", True),
        ("log-$GITHUB_RUN_ID", True),
        ("log-${{ inputs.name }}.txt", True),
        ("log-${{ inputs.name }}", False),
        ("$(mktemp)", True),
        ("$TARGET/other.json", True),
        ("$TARGET", False),
        ("$TARGET.json", False),
        ("answer.$TARGET", False),
        ("${{ inputs.path }}", False),
        ("$RUNNER_TEMP/$TARGET", False),
        ("${DIR}/other.json", True),
        ('$(dirname "$0")/other.json', True),
        ("answer$[N].json", False),
        ("${TARGET//x/y}", False),
        ("$(cat conf/name)", False),
    ],
)
def test_name_nobody_knows_may_be_that_of_the_file_with_the_answer(name: str, holds: bool):
    assert judged(f'{FILED}\necho "$BODY" > "{name}"\n{FROM_FILE}', {}) == {holds}


@pytest.mark.parametrize(
    "line",
    [
        'echo "$BODY" | tee "{name}"',
        '( echo "$BODY" > "{name}" )',
        'x="$(echo "$BODY" > "{name}")"',
        '{{ echo "$BODY" > "{name}"; }} | cat',
        f"bash {SAY}",
        'echo "$BODY" > $"{name}"',
    ],
)
@pytest.mark.parametrize(("name", "holds"), [("$TARGET.log", True), ("$TARGET", False)])
def test_name_nobody_knows_counts_wherever_a_command_writes_it(line: str, name: str, holds: bool):
    written = line.format(name=name)
    assert judged(f"{FILED}\n{written}\n{FROM_FILE}", {SAY: f'echo "$BODY" > "{name}"\n'}) == {holds}


def test_name_that_is_read_may_be_that_of_the_file_with_the_answer():
    assert judged(f'{FILED}\nread -r TARGET\necho "$BODY" > "$TARGET"\n{FROM_FILE}', {}) == {False}


@pytest.mark.parametrize(("answer", "holds"), [(f'"$({CALL})"', True), (f'"$({CALL} || true)"', False)])
@pytest.mark.parametrize(("first", "then"), [(".commit", ".verification.verified"), (FIELD, "."), (f"'{FIELD} | .'", ".")])
def test_what_jq_prints_of_an_answer_that_may_be_an_error_may_be_one_too(answer: str, holds: bool, first: str, then: str):
    assert judged(f'answer={answer}\npart="$(jq {first} <<<"$answer")"\njq -e {then} <<<"$part"', {}) == {holds}


@pytest.mark.parametrize("answer", [f'"$({CALL})"', f'"$({CALL} || true)"'])
def test_what_jq_prints_of_it_is_still_compared_with_true(answer: str):
    assert judged(f'answer={answer}\npart="$(jq -r {FIELD} <<<"$answer")"\n[ "$part" = true ]', {}) == {True}


@pytest.mark.parametrize("sum_of", ["let a", ": $((a))", "(( a )) || true"])
@pytest.mark.parametrize(("inner", "holds"), [("2", True), ("code=0", False)])
def test_sum_follows_the_variables_in_a_variable(sum_of: str, inner: str, holds: bool):
    assert judged(f"a=b\nb=c\nc='{inner}'\ncode=1\n{VERIFIED} && code=0\n{sum_of}\n{UNLESS_ZERO}", {}) == {holds}


@pytest.mark.parametrize(("size", "holds"), [(3, True), (50, False)])
def test_sum_through_too_many_variables_may_set_any(size: int, holds: bool):
    chain = "\n".join(f"v{place}=v{place + 1}" for place in range(size))
    assert judged(f"{chain}\ncode=1\n{VERIFIED} && code=0\nlet v0\n{UNLESS_ZERO}", {}) == {holds}


def test_sum_of_variables_that_name_each_other_ends():
    assert judged(f"a=b\nb=a\n: $((a))\n{VERIFIED}", {}) == {True}


@pytest.mark.parametrize(
    ("shell", "check", "holds"),
    [
        ("bash", f"{VERIFIED}\ntrue", True),
        ("${{ matrix.shell }}", f"{VERIFIED}\ntrue", False),
        ("${{ matrix.shell }}", f"{VERIFIED} || exit 1\ntrue", True),
    ],
)
def test_shell_nobody_knows_may_go_on_after_a_failure(shell: str, check: str, holds: bool):
    assert clean({"shell": shell, "run": check}, {"run": MERGE}, files={}) is holds


@pytest.mark.parametrize(("check", "holds"), [(VERIFIED, False), (f"{VERIFIED} || exit 1", True)])
def test_command_that_an_action_runs_may_go_on_after_a_failure(check: str, holds: bool):
    assert clean({"uses": "nick-fields/retry@v3", "with": {"command": f"{check}\n{MERGE}"}}, files={}) is holds
