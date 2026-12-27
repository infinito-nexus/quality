import pytest

from tests.unit.bots.automerge.signature.test_answers import judged
from tests.unit.bots.automerge.test_signature import (
    ASK,
    CALL,
    FIELD,
    MERGE,
    VERIFIED,
    clean,
)


def flag(bad: str, good: str) -> str:
    return f"ok={bad}\nif {VERIFIED}; then ok={good}; fi"


@pytest.mark.parametrize(
    "check",
    [
        f'{flag("no", "yes")}\n[ "$ok" = yes ]',
        f'{flag("0", "1")}\n[ "$ok" = 1 ] || exit 1',
        f'{flag("0", "1")}\nif [ "$ok" -ne 1 ]; then exit 1; fi',
        f'{flag("0", "1")}\n[ "$ok" -eq 1 ]',
        f'{flag("1", "0")}\nexit_code=$ok\n[ "$exit_code" -eq 0 ]',
        f'{flag("bad", "good")}\nif [[ $ok != good ]]; then exit 1; fi',
        f'verified={ASK}\n[ "$verified" = "yes" ]',
        f"set +e\n{VERIFIED}\nif [ $? -ne 0 ]; then exit 1; fi",
        f'set +e\n{VERIFIED}\nstatus=$?\nset -e\nif [ "$status" -ne 0 ]; then echo no; exit "$status"; fi',
        f'set +e\n{VERIFIED}\nstatus=$?\nset -e\n[ "$status" -eq 0 ] || exit 1',
        f'set +e\n{VERIFIED}\nstatus=$?\nset -e\n[ "$status" = 0 ] || exit 1',
        f'set +e\n{VERIFIED}\nstatus=$?\nset -e\nif [ "$status" != 0 ]; then exit 1; fi',
        f'set +e\n{VERIFIED}\nstatus=$?\nset -e\nif [ "$status" -gt 0 ]; then exit 1; fi',
        f'status=0\n{VERIFIED} || status=$?\n[ "$status" -eq 0 ]',
        f'status=0\n{VERIFIED} || status=1\n[ "$status" -eq 0 ]',
    ],
)
def test_word_or_status_a_script_keeps_for_the_answer_counts(check: str):
    assert judged(check, {}) == {True}


@pytest.mark.parametrize(
    "check",
    [
        f'{flag("yes", "yes")}\n[ "$ok" = yes ]',
        f'{flag("no", "yes")}\n[ "$ok" = no ]',
        f'{flag("no", "yes")}\n[ "$ok" != maybe ]',
        f'{flag("1", "1")}\n[ "$ok" -eq 1 ]',
        f'{flag("01", "1")}\n[ "$ok" -eq 1 ]',
        f'{flag("0", "1")}\n[ "$ok" -ge 0 ]',
        f'{flag("no", "yes")}\n[[ $ok == *o ]]',
        f'{flag("no", "yes")}\nok=$(date)\n[ "$ok" = yes ]',
        f'verified={ASK}\n[ "$verified" = false ]',
        f'verified={ASK}\n[ "$verified" = null ]',
        f'verified={ASK}\n[ "$verified" = "" ]',
        f"[ \"$({CALL} --jq '{FIELD} // \"true\"')\" = true ]",
        f"set +e\n{VERIFIED}\ndate\nif [ $? -ne 0 ]; then exit 1; fi",
        f"set +e\n{VERIFIED}\nif [ $? -eq 0 ]; then exit 1; fi",
        f"set +e\n{VERIFIED}\nif [ $? -eq 1 ]; then exit 1; fi",
        f"set +e\n{VERIFIED}\nif [ $? -gt 1 ]; then exit 1; fi",
        f'set +e\n{VERIFIED}\nstatus=$?\nstatus=0\n[ "$status" -eq 0 ] || exit 1',
        f'set +e\n{VERIFIED} || true\n[ $? -eq 0 ] || exit 1',
        f'set +e\nlocal=$( {VERIFIED} ) | cat\n[ $? -eq 0 ] || exit 1',
        f'set +e\nlocal ok=no\nif {VERIFIED}; then ok=yes; fi\n[ "$ok" = no ] && exit 1\ntrue',
    ],
)
def test_word_or_status_the_other_answers_leave_too_proves_nothing(check: str):
    assert judged(check, {}) == {False}


@pytest.mark.parametrize(
    ("script", "condition"),
    [
        (f'if {VERIFIED}; then echo ok=yes >> "$GITHUB_OUTPUT"; else echo ok=no >> "$GITHUB_OUTPUT"; fi', "steps.check.outputs.ok == 'yes'"),
        (f'{flag("0", "1")}\necho "ok=$ok" >> "$GITHUB_OUTPUT"', "steps.check.outputs.ok == '1'"),
        (f'{flag("false", "true")}\necho "ok=$ok" >> "$GITHUB_OUTPUT"', "steps.check.outputs.ok == 'true'"),
        (f'if {VERIFIED}; then echo ok=1 >> "$GITHUB_OUTPUT"; fi', "steps.check.outputs.ok"),
        (f'if {VERIFIED}; then echo ok=1 >> "$GITHUB_OUTPUT"; fi', "steps.check.outputs.ok != ''"),
    ],
)
def test_word_an_output_holds_only_for_a_verified_commit_counts(script: str, condition: str):
    check = {"id": "check", "run": script}
    assert clean(check, {"if": condition, "run": MERGE}, files={})
    assert clean(check, {"if": f"!({condition})", "run": "exit 1"}, {"run": MERGE}, files={})
    assert not clean(check, {"if": f"!({condition})", "run": MERGE}, files={})
    assert not clean(check, {"if": f"{condition} || github.actor == 'x'", "run": MERGE}, files={})


def test_word_an_output_may_hold_for_another_answer_too_proves_nothing():
    check = {"id": "check", "run": f'{flag("no", "yes")}\necho "ok=$ok" >> "$GITHUB_OUTPUT"'}
    for condition in ("steps.check.outputs.ok != 'maybe'", "steps.check.outputs.ok == 'NO'", "steps.check.outputs.ok", "steps.check.outputs.ok != ''"):
        assert not clean(check, {"if": condition, "run": MERGE}, files={})


@pytest.mark.parametrize(
    "script",
    [
        '[ "${MODE:0:4}" = skip ] || {check}',
        '[ "${MODE/-signature/}" = skip ] || {check}',
        '[ "${MODE#skip-}" = signature ] || {check}',
        'list=(true false)\n[ "$list" = true ] || {check}',
        'IFS=,\nset -- $LIST\n[ "$1" = yes ] || {check}',
        "[[ $EIGHT -eq 8 ]] || {check}",
        'REPLY=no\nread -r < file\n[ "$REPLY" = yes ] || {check}',
        'MAPFILE=no\nmapfile < file\n[ "$MAPFILE" = yes ] || {check}',
        'OPTARG=no\ngetopts a: name\n[ "$OPTARG" = yes ] || {check}',
        'count=1\ncount[0]=2\n[ "$count" = 2 ] || {check}',
        'count=()\ncount+=(2)\n[ "$count" = 2 ] || {check}',
        'set -- a b\nIFS=-\n[ "$*" = a-b ] || {check}',
        "[ -z \"$0\" ] || {check} || true",
        'readonly mode=a\nmode=b || true\n[ "$mode" = a ] || {check}',
        'declare -u mode\nmode=a\n[ "$mode" = A ] || {check}',
        'mode=no\nwait -n -p mode\n[ "$mode" != no ] || {check}',
        'mode=no\nexec {mode}> file\n[ "$mode" != no ] || {check}',
        "count=1\nsum='count=9'\n(( $sum ))\n[ \"$count\" = 9 ] || {check}",
        'one=0\nfor name in two one; do let "$name=1"; done\n[ "$one" -eq 1 ] || {check}',
        'mode=no\nset() { mode=yes; }\nmode=yes set\n[ "$mode" = yes ] || {check}',
        'if [ "${MODE^^}" = SKIP-SIGNATURE ]; then echo no; else {check}; fi',
    ],
)
def test_text_the_shell_works_out_is_no_known_word(script: str):
    env = {"MODE": "skip-signature", "LIST": "yes,no", "EIGHT": "010"}
    assert not clean({"env": env, "run": f"{script.replace('{check}', VERIFIED)}\n{MERGE}"}, files={})


@pytest.mark.parametrize(("shell", "holds"), [("bash", True), ("sh", False), ("dash {0}", False)])
def test_redirection_only_bash_knows_makes_a_command_of_its_own_in_another_shell(shell: str, holds: bool):
    check = f"{CALL} | jq -e {FIELD} &> /dev/null || exit 1"
    assert clean({"shell": shell, "run": f"{check}\n{MERGE}"}, files={}) is holds
    program = shell.split()[0]
    assert clean({"run": f"{program} ci/check.sh\n{MERGE}"}, files={"ci/check.sh": f"set -e\n{check}\n"}) is holds
    assert clean({"run": f"ci/check.sh\n{MERGE}"}, files={"ci/check.sh": f"#!/bin/{program}\nset -e\n{check}\n"}) is holds


@pytest.mark.parametrize(
    ("script", "holds"),
    [
        (f'{flag("no", "yes")}\nif [ "$ok" = no ]; then exit 1; fi', {True}),
        (f'{flag("0", "1")}\n[ "$ok" = 0 ] && exit 1\necho went on', {True}),
        (f'{flag("fail", "pass")}\nif [[ $ok == fail ]]; then exit 1; fi', {True}),
        (f'{flag("fail", "pass")}\nif [ "$ok" != fail ]; then echo yes; else exit 1; fi', {True}),
        (f'{flag("fail", "pass")}\ncase "$ok" in fail) exit 1 ;; esac', {True}),
        (f'{flag("fail", "pass")}\ncase "$ok" in none | fail) exit 1 ;; *) echo yes ;; esac', {True}),
        (f'{flag("fail", "pass")}\ncase "$ok" in Fail) exit 1 ;; esac', {False}),
        (f'failed=false\n{VERIFIED} || failed=true\nif [ "$failed" = true ]; then exit 1; fi', {True}),
        (f'require=true\nif [ "$require" = true ]; then {VERIFIED} || exit 1; fi', {True}),
        (f'require=false\nif [ "$require" = true ]; then {VERIFIED} || exit 1; fi', {False}),
        (f'require=$(cat x)\nif [ "$require" = true ]; then {VERIFIED} || exit 1; fi', {False}),
        (f'error=""\n{VERIFIED} || error="not verified"\nif [ -n "$error" ]; then exit 1; fi', {True}),
        (f'error=""\n{VERIFIED} || error="not verified"\n[ -z "$error" ] || exit 1', {True}),
        (f'error=\n{VERIFIED} || error=no\nif [ "$error" ]; then exit 1; fi', {True}),
        (f'error=""\n{VERIFIED} || error=$(cat x)\nif [ -n "$error" ]; then exit 1; fi', {False}),
        (f'error=""\n{VERIFIED} || error="not verified"\nif [ -z "$error" ]; then exit 1; fi', {False}),
        (f'verified={ASK}\nif [ -n "$verified" ]; then echo yes; else exit 1; fi', {False}),
    ],
)
def test_word_the_script_sets_itself_is_told_from_and_known_again(script: str, holds: set):
    assert judged(script, {}) == holds


GOES_ON = f"{VERIFIED} || echo no"


@pytest.mark.parametrize(
    "script",
    [
        'if [ -n "$0" ]; then {merge}; fi',
        'ok=0\n(( ok[b[0]=0]=1 ))\n[ "$ok" = 1 ] || exit 1\n{merge}',
        'ok=0\n(( ok[b[0]]=1 ))\n[ "$ok" = 1 ] || exit 1\n{merge}',
        'flag=-a\nif [ "$flag" = "-a" ]; then {merge}; fi',
        'flag=-a\nif [ -n "$flag" ]; then {merge}; fi',
        "if [[ -a file ]]; then {merge}; fi",
        "[ -o noglob ] || {merge}",
        'flag=-o\nif [ "$flag" != x ]; then {merge}; fi',
        'stop() {{ [ -n "$2" ] || exit 1; }}\nstop $(printf "5 squash")\n{merge}',
        'stop() {{ [ -n "$2" ] || exit 1; }}\nstop $GIVEN\n{merge}',
        'stop() {{ [ -n "$2" ] || exit 1; }}\nstop *.md\n{merge}',
        'stop() {{ [ -n "$2" ] || exit 1; }}\nset -- a b\nstop "${{@:1}}"\n{merge}',
        'set -- $(cat words)\n[ "$2" = good ] || exit 1\n{merge}',
        'IFS=,\nwords=a,b\nset -- $words\n[ "$2" = b ] || exit 1\n{merge}',
        'set -- a\nshift 2 || true\n[ -n "$1" ] || exit 1\n{merge}',
        'act() {{ gh pr "$2" --merge --match-head-commit "$SHA" "$URL"; }}\nact $GIVEN merge',
    ],
)
def test_words_that_can_stand_at_another_place_are_not_known(script: str):
    assert not clean({"run": f"{GOES_ON}\n{script.format(merge=MERGE)}"}, files={})


@pytest.mark.parametrize(
    "script",
    [
        'verified=no\nif {check}; then verified=yes; fi\n[[ $line =~ ^[[:space:]]*verified=[a-z]+$ ]] || true\n[ "$verified" = yes ] || exit 1',
        'check() {{ if [ "$1" = strict ]; then {check} || exit 1; fi; }}\ncheck strict $GIVEN',
        'check() {{ if [ "$2" = strict ]; then {check} || exit 1; fi; }}\ncheck "$GIVEN" strict',
        'mode=strict\nif [ "$mode" = strict ]; then {check} || exit 1; fi',
        'mode=Strict\nif [ "${{mode,,}}" = strict ]; then {check} || exit 1; fi',
        "flag=-a\nif [ \"$flag\" = -a ]; then {check} || exit 1; fi",
    ],
)
def test_words_that_surely_stand_at_their_place_are_known(script: str):
    assert judged(script.format(check=VERIFIED), {}) == {True}


def test_program_with_a_folder_in_front_is_no_command_of_the_shell():
    for name in ("test", "false", "exit"):
        for line in (f"script/{name}", f"script/{name} -z unit", f"./{name}"):
            assert not clean({"run": GOES_ON}, {"run": line}, {"run": MERGE}, files={})
    assert clean({"run": "script/test"}, {"run": VERIFIED}, {"run": MERGE}, files={})


def test_file_that_exists_already_is_not_written_where_the_shell_refuses_it():
    write = f'file=$(mktemp)\necho true >| "$file"\n{CALL} --jq {FIELD} > "$file" || true\ngrep -qx true "$file" || exit 1\n{MERGE}'
    assert clean({"run": write}, files={})
    for option in ("set -o noclobber", "set -C"):
        assert not clean({"run": f"{option}\n{write}"}, files={})
