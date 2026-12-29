import pytest

from tests.unit.bots.automerge.signature.test_answers import judged
from tests.unit.bots.automerge.test_signature import (
    ASK,
    CALL,
    FIELD,
    MERGE,
    clean,
)

QUESTION = f"{CALL} --jq {FIELD}"


@pytest.mark.parametrize(
    "fallback",
    [
        "echo unknown",
        'echo "not verified"',
        "echo no-answer",
        "printf unknown",
        "printf '%s' no",
        "echo -n no",
        "false",
        "exit 1",
        "echo no >&2",
        "echo true >/dev/stderr",
        "echo true >>/dev/stderr",
        "echo true >/dev/fd/2",
        "echo true >/dev/tty",
        "echo true >>/dev/null",
        "{ echo no >&2; exit 1; }",
        "{ echo unknown; }",
        ": > /dev/null",
    ],
)
@pytest.mark.parametrize("check", ['[ "$verified" = true ]', 'if [ "$verified" != "true" ]; then exit 1; fi', 'grep -qx true <<<"$verified"'])
def test_word_in_place_of_a_failed_answer_counts_as_no(fallback: str, check: str):
    assert judged(f'verified="$({QUESTION} || {fallback})"\n{check}', {}) == {True}


@pytest.mark.parametrize(
    "fallback",
    [
        "echo true",
        "echo TRUE",
        "echo untrue",
        'echo "$other"',
        "echo $RANDOM",
        "echo -e 'no\\ntrue'",
        "printf 'tr%s' ue",
        "printf '\\164rue'",
        "cat other",
        "{ echo no; echo true; }",
        "{ echo no; cat other; }",
        "echo no > file",
        "echo true >/dev/stdout",
        "echo true >/dev/fd/1",
        "echo true >&1",
        "tr a-z",
    ],
)
def test_fallback_that_may_print_true_proves_nothing(fallback: str):
    assert judged(f'verified="$({QUESTION} || {fallback})"\necho "$verified" | grep -qi true', {}) == {False}


@pytest.mark.parametrize("word", ["unknown", '"not verified"', "0"])
def test_word_a_variable_holds_when_the_answer_fails_counts_as_no(word: str):
    assert judged(f'verified={ASK} || verified={word}\n[ "$verified" = true ]', {}) == {True}
    assert judged(f'verified={word}\nif {QUESTION} | grep -q true; then verified=true; fi\n[ "$verified" = true ]', {}) == {True}
    assert judged(f'verified={ASK} || verified={word}\n[ "$verified" != false ]', {}) == {False}
    assert judged(f'verified={ASK} || verified={word}\n[ "$verified" = {word} ]', {}) == {False}


@pytest.mark.parametrize(
    ("fallback", "holds"),
    [
        ("echo '{}'", True),
        ("printf '{}'", True),
        ('echo "[]"', True),
        ("echo '{}' >&2", True),
        ('echo \'{"commit":{"verification":{"verified":true}}}\'', False),
        ("cat old.json", False),
    ],
)
def test_json_without_a_field_in_place_of_a_failed_answer_counts_as_no(fallback: str, holds: bool):
    kept = f"json=$({CALL} || {fallback})"
    assert judged(f'{kept}\n[ "$(jq -r {FIELD} <<<"$json")" = true ]', {}) == {holds}
    assert judged(f'{kept}\n[ "$(jq -r {FIELD} <<<"$json")" != false ]', {}) == {False}
    assert judged(f'verified=$({CALL} --jq {FIELD} || {fallback})\n[ "$verified" != "{{}}" ]', {}) == {False}


def test_word_in_an_output_counts_as_no():
    ask = {"id": "ask", "run": f'verified="$({QUESTION} || echo unknown)"\necho "verified=$verified" >> "$GITHUB_OUTPUT"'}
    assert clean(ask, {"if": "steps.ask.outputs.verified == 'true'", "run": MERGE}, files={})
    assert not clean(ask, {"if": "steps.ask.outputs.verified != 'false'", "run": MERGE}, files={})
    assert not clean(ask, {"if": "steps.ask.outputs.verified", "run": MERGE}, files={})


@pytest.mark.parametrize(
    "found",
    ["grep -q true", "grep -qw true", "grep -wq true", "grep -q -w true", "grep -qi true", "grep -qE '^true'", "grep -q 'true$'", "grep --quiet --word-regexp true", "grep true > /dev/null"],
)
def test_grep_for_true_counts_because_github_answers_true_false_or_null(found: str):
    assert judged(f"{QUESTION} | {found}", {}) == {True}
    assert judged(f"if ! {QUESTION} | {found}; then exit 1; fi", {}) == {True}
    assert judged(f'verified={ASK}\n{found} <<<"$verified"', {}) == {True}


@pytest.mark.parametrize(
    "found",
    ["grep -qv true", "grep -q -v false", "grep -q ''", "grep -q e", "grep -qE 'true|false'", "grep -qc true | true", "grep -q true || true", "grep -q true &", "grep -qf words"],
)
def test_grep_that_other_answers_pass_proves_nothing(found: str):
    assert judged(f"{QUESTION} | {found}", {}) == {False}


def test_grep_for_true_in_the_whole_answer_proves_nothing():
    assert judged(f"{CALL} | grep -q true", {}) == {False}
    assert judged(f'answer="$({CALL})"\ngrep -q true <<<"$answer"', {}) == {False}


@pytest.mark.parametrize(
    "check",
    [
        'case "$verified" in true) ;; unknown) echo "no answer" ;; *) exit 1 ;; esac',
        'if [ "$verified" = unknown ]; then echo "no answer"; else [ "$verified" = true ] || exit 1; fi',
        '[ "$verified" = true ] || [ "$verified" = unknown ] || exit 1',
    ],
)
def test_script_that_goes_on_with_the_word_for_a_failed_answer_proves_nothing(check: str):
    assert judged(f'verified="$({QUESTION} || echo unknown)"\n{check}', {}) == {False}
    assert judged(f'ask() {{ {QUESTION} || echo unknown; }}\nverified="$(ask)"\n{check}', {}) == {False}
    ask = {"id": "ask", "run": f'echo "verified=$({QUESTION} || echo unknown)" >> "$GITHUB_OUTPUT"'}
    for condition in ("steps.ask.outputs.verified == 'true' || steps.ask.outputs.verified == 'unknown'", "steps.ask.outputs.verified == 'unknown'"):
        assert not clean(ask, {"if": condition, "run": MERGE}, files={})
