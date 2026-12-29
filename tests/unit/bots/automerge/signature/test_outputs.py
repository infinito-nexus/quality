import pytest

from tests.unit.bots.automerge.test_signature import (
    ASK,
    CALL,
    FIELD,
    MERGE,
    VERIFIED,
    clean,
)

GIVEN = "${{ steps.s.outputs.verified }}"
ASKED = {"id": "s", "run": f'verified={ASK}\necho "verified=$verified" >> "$GITHUB_OUTPUT"'}


@pytest.mark.parametrize(
    ("check", "holds"),
    [
        (f'[ "{GIVEN}" != "true" ] && exit 1', True),
        (f'if [ "{GIVEN}" != "true" ]; then exit 1; fi', True),
        (f'if [ "{GIVEN}" = "true" ]; then echo yes; else exit 1; fi', True),
        (f'if test ! "{GIVEN}" = true; then exit 1; fi', True),
        (f"if [ '{GIVEN}' != true ]; then exit 1; fi", True),
        (f"if [ {GIVEN} != true ]; then exit 1; fi", False),
        (f"[ {GIVEN} != true ] && exit 1\necho went on", False),
        (f'if [ "{GIVEN}" = "false" ]; then exit 1; fi', False),
        (f'[ "{GIVEN}" != "true" ] && echo no', False),
    ],
)
def test_output_between_double_quotes_is_one_word_and_without_quotes_it_may_be_none(check: str, holds: bool):
    assert clean(ASKED, {"run": f"{check}\n{MERGE}"}, files={}) is holds
    assert clean(ASKED, {"run": check}, {"run": MERGE}, files={}) is holds


@pytest.mark.parametrize("file", ["GITHUB_OUTPUT", "GITHUB_ENV"])
def test_answer_written_without_quotes_is_compared_with_quotes_later(file: str):
    write = {"id": "s", "run": f'verified={ASK}\necho verified=$verified >> "${file}"'}
    env = {"env": {"verified": GIVEN}} if file == "GITHUB_OUTPUT" else {}
    for check, holds in (('if [ "$verified" != true ]; then exit 1; fi', True), ("if [ $verified != true ]; then exit 1; fi", False)):
        assert clean(write, {**env, "run": f"{check}\n{MERGE}"}, files={}) is holds


@pytest.mark.parametrize(
    ("given", "holds"),
    [
        ("$verified", True),
        ('"$verified"', True),
        ('"$verified" true', True),
        ("$verified true", False),
    ],
)
def test_answer_handed_on_without_quotes_makes_room_for_the_word_behind_it(given: str, holds: bool):
    stop = 'if [ "$1" != true ]; then exit 1; fi'
    assert clean({"run": f"stop() {{ {stop}; }}\nverified={ASK}\nstop {given}\n{MERGE}"}, files={}) is holds
    assert clean({"run": f"verified={ASK}\nset -- {given}\n{stop}\n{MERGE}"}, files={}) is holds
    files = {"ci/stop.sh": f"#!/bin/bash\n{stop}\n"}
    assert clean({"run": f"verified={ASK}\nci/stop.sh {given}\n{MERGE}"}, files=files) is holds


def test_answer_a_loop_goes_through_is_compared_with_quotes_in_it_but_an_empty_one_has_no_round():
    stop = 'if [ "$each" != true ]; then exit 1; fi'
    assert not clean({"run": f"verified={ASK}\nfor each in $verified; do {stop}; done\n{MERGE}"}, files={})
    assert clean({"run": f'verified={ASK}\nfor each in "$verified"; do {stop}; {MERGE}; done'}, files={})
    assert clean({"run": f"verified={ASK}\nfor each in $verified; do {stop}; {MERGE}; done"}, files={})


PUT = 'echo "verified=$verified" >> "$GITHUB_OUTPUT"'
QUOTED = f'if [ "{GIVEN}" != "true" ]; then exit 1; fi'
STOPPED = f'[ "{GIVEN}" = "true" ] || exit 1'


@pytest.mark.parametrize(
    ("ask", "holds"),
    [
        (f"verified={ASK}\n{PUT}", True),
        (f"verified={ASK} || verified=false\n{PUT}", True),
        (f"if ! verified={ASK}; then verified=no; fi\n{PUT}", False),
        (f"if verified={ASK}; then {PUT}; fi", True),
        (f"{CALL} > answer.json\nverified=$(jq -r {FIELD} answer.json)\n{PUT}", True),
        (f"answer=$({CALL} || true)\nverified=$(jq -r {FIELD} <<< \"$answer\")\n{PUT}", True),
        (f"{CALL} --jq {FIELD} > verified.txt\nverified=$(cat verified.txt)\n{PUT}", True),
        (f'echo "verified=$({CALL} --jq {FIELD})" >> "$GITHUB_OUTPUT"', False),
        (f"verified={ASK} || true\n{PUT}", False),
        (f"set +e\nverified={ASK}\n{PUT}", False),
        (f"export verified={ASK}\n{PUT}", False),
        (f"verified={ASK} other=$(date)\n{PUT}", False),
        (f'verified="$({CALL} --jq {FIELD} || echo unknown)"\n{PUT}', False),
        (f'verified="$({CALL} --jq {FIELD} | cat)"\n{PUT}', False),
        (f"{CALL} --jq {FIELD} > verified.txt || true\nverified=$(cat verified.txt)\n{PUT}", False),
        (f"ask() {{ local verified; if verified={ASK}; then return; fi; }}\nverified=no\nask\n{PUT}", True),
    ],
)
def test_output_pasted_into_a_script_stays_one_word_only_when_a_failed_request_ends_the_step(ask: str, holds: bool):
    assert clean({"id": "s", "run": ask}, {"run": f"{QUOTED}\n{MERGE}"}, files={}) is holds
    assert clean({"id": "s", "run": ask}, {"run": f"{STOPPED}\n{MERGE}"}, files={})
    again = {"env": {"verified": GIVEN}, "run": f'if [ "$verified" != true ]; then exit 1; fi\n{MERGE}'}
    assert clean({"id": "s", "run": ask}, again, files={})


def test_variable_pasted_into_a_script_is_judged_like_an_output():
    check = QUOTED.replace(GIVEN, "${{ env.verified }}")
    for ask, holds in ((f"verified={ASK}", True), (f"verified={ASK} || true", False)):
        write = {"run": f'{ask}\necho "verified=$verified" >> "$GITHUB_ENV"'}
        assert clean(write, {"run": f"{check}\n{MERGE}"}, files={}) is holds


SKIP = f'verified={ASK}\nif [ "$verified" != true ]; then\n  echo "skip=true" >> "$GITHUB_OUTPUT"\n  exit 0\nfi'


@pytest.mark.parametrize(
    ("ask", "condition", "holds"),
    [
        (SKIP, "steps.s.outputs.skip != 'true'", True),
        (SKIP, "steps.s.outputs.skip == ''", True),
        (SKIP, "!steps.s.outputs.skip", True),
        (SKIP, "steps.s.outputs.skip == 'true'", False),
        (SKIP, "steps.s.outputs.skip != 'yes'", False),
        (SKIP.replace("exit 0", "echo no"), "steps.s.outputs.skip != 'true'", True),
        (f'{VERIFIED} || echo "skip=true" >> "$GITHUB_OUTPUT"', "steps.s.outputs.skip != 'true'", True),
        (f'{VERIFIED} && echo "skip=true" >> "$GITHUB_OUTPUT" || true', "steps.s.outputs.skip != 'true'", False),
        (f'if [ -f x ]; then exit 0; fi\n{SKIP}', "steps.s.outputs.skip != 'true'", False),
        (f'if [ -f x ]; then echo a; elif ! {VERIFIED}; then echo "skip=true" >> "$GITHUB_OUTPUT"; fi', "steps.s.outputs.skip != 'true'", False),
        (f'if [ "$MODE" = x ]; then\n{SKIP}\nfi', "steps.s.outputs.skip != 'true'", False),
        (f'{SKIP}\necho "skip=$(cat x)" >> "$GITHUB_OUTPUT"', "steps.s.outputs.skip != 'true'", True),
        (SKIP.replace("exit 0", 'echo "skip=no" >> "$GITHUB_OUTPUT"'), "steps.s.outputs.skip != 'true'", False),
        (f'while read -r line; do {VERIFIED} || echo "skip=true" >> "$GITHUB_OUTPUT"; done < list', "steps.s.outputs.skip != 'true'", False),
    ],
)
def test_output_that_says_to_skip_keeps_the_merge_away(ask: str, condition: str, holds: bool):
    assert clean({"id": "s", "run": ask}, {"if": condition, "run": MERGE}, files={}) is holds
    stop = {"if": "steps.s.outputs.skip == 'true'", "run": "exit 1"}
    if condition == "steps.s.outputs.skip != 'true'":
        assert clean({"id": "s", "run": ask}, stop, {"run": MERGE}, files={}) is holds


BODY = {"BODY": "${{ github.event.pull_request.body }}"}
SAYS_YES = f'if {VERIFIED}; then echo "ok=true" >> "$GITHUB_OUTPUT"; fi'


@pytest.mark.parametrize(
    ("line", "last", "first"),
    [
        ('echo "body=$BODY" >> "$GITHUB_OUTPUT"', False, False),
        ('echo "log=$(cat log)" >> "$GITHUB_OUTPUT"', False, False),
        ('{ echo "body<<EOF"; echo "$BODY"; echo EOF; } >> "$GITHUB_OUTPUT"', False, False),
        ("echo $'n=1\\nok=true' >> \"$GITHUB_OUTPUT\"", False, False),
        ("echo -e 'n=1\\x0aok=true' >> \"$GITHUB_OUTPUT\"", False, False),
        ("printf '%b\\n' 'n=1\\nok=true' >> \"$GITHUB_OUTPUT\"", False, False),
        ('echo "number=${{ github.event.pull_request.number }}" >> "$GITHUB_OUTPUT"', True, True),
        ('echo "sha=$SHA" >> "$GITHUB_OUTPUT"', True, True),
        ('echo "day=$(date +%F)" >> "$GITHUB_OUTPUT"', True, True),
        ('end="$(uuidgen)"\n{ echo "body<<$end"; echo "$BODY"; echo "$end"; } >> "$GITHUB_OUTPUT"', True, True),
    ],
)
def test_value_that_may_hold_a_line_break_can_write_another_output(line: str, last: bool, first: bool):
    merge = {"if": "steps.s.outputs.ok == 'true'", "run": MERGE}
    assert clean({"id": "s", "env": BODY, "run": f"{SAYS_YES}\n{line}"}, merge, files={}) is last
    assert clean({"id": "s", "env": BODY, "run": f"{line}\n{SAYS_YES}"}, merge, files={}) is first


def test_text_a_format_cuts_is_no_known_word():
    merge = {"if": "steps.s.outputs.ok == 'true'", "run": MERGE}
    write = "printf 'ok=%.4s\\n' true-or-not >> \"$GITHUB_OUTPUT\""
    assert not clean({"id": "s", "run": f"{VERIFIED} || {write}"}, merge, files={})


def test_word_the_shell_sets_itself_does_not_keep_what_a_workflow_gives_it():
    warn, leave = {"run": f"{VERIFIED} || echo no"}, {"run": f'if [ "$PWD" = no ]; then exit 0; fi\n{MERGE}'}
    assert not clean(warn, {**leave, "env": {"PWD": "no"}}, files={})
    assert not clean(warn, {"run": 'echo "PWD=no" >> "$GITHUB_ENV"'}, leave, files={})


def test_line_that_is_surely_written_last_decides_what_an_output_holds():
    line = 'echo "body=$BODY" >> "$GITHUB_OUTPUT"'
    merge = {"if": "steps.s.outputs.verified == 'true'", "run": MERGE}
    assert clean({"id": "s", "env": BODY, "run": f"{line}\n{ASKED['run']}"}, merge, files={})
    assert not clean({"id": "s", "env": BODY, "run": f"{ASKED['run']}\n{line}"}, merge, files={})
    assert clean({"id": "s", "run": f'echo "verified=true" >> "$GITHUB_OUTPUT"\n{ASKED["run"]}'}, merge, files={})


def test_variable_a_value_with_a_line_break_may_set_is_not_known():
    warn = {"run": f"{VERIFIED} || echo no"}
    write = {"env": BODY, "run": 'echo "BODY=$BODY" >> "$GITHUB_ENV"'}
    word = {"run": "[ \"$OK\" = yes ] || exit 0\n" + MERGE, "env": {}}
    set_no = {"run": 'echo "OK=no" >> "$GITHUB_ENV"'}
    assert not clean(warn, set_no, write, word, files={})
    assert clean(warn, write, set_no, word, files={})


@pytest.mark.parametrize(
    ("script", "holds"),
    [
        (f"{VERIFIED} || {{no}}", True),
        (f"{{yes}}\n{VERIFIED} || {{no}}", True),
        (f"{{{{ {VERIFIED} || {{no}}; }}}} &", False),
        (f"{{{{ sleep 1; {{yes}}; }}}} &\n{VERIFIED} || {{no}}", False),
        (f"trap '{{yes}}' EXIT\n{VERIFIED} || {{no}}", False),
        (f"{{{{ sleep 1; {{unknown}}; }}}} &\n{VERIFIED} || {{no}}", False),
        (f"trap '{{unknown}}' EXIT\n{VERIFIED} || {{no}}", False),
        (f"trap '{{empty}}' EXIT\n{VERIFIED} || {{no}}", False),
        (f"echo ok=yes > >(sleep 1; {{unknown}})\n{VERIFIED} || {{no}}", False),
        (f"{{{{ sleep 1; {{yes}}; }}}} | {{{{ {VERIFIED} || {{no}}; }}}}", False),
        (f"{{{{ {{yes}}; }}}} | cat\n{VERIFIED} || {{no}}", True),
    ],
)
def test_what_a_script_writes_while_or_after_it_runs_may_come_last_or_never(script: str, holds: bool):
    for file, condition in (("OUTPUT", "steps.s.outputs.ok != 'no'"), ("ENV", "env.ok != 'no'")):
        words = {word: f'echo "ok={word}" >> "$GITHUB_{file}"' for word in ("yes", "no")}
        code = script.format(**words, unknown=f'cat answer >> "$GITHUB_{file}"', empty=f': > "$GITHUB_{file}"')
        assert clean({"id": "s", "run": code}, {"if": condition, "run": MERGE}, files={}) is holds


@pytest.mark.parametrize(
    ("script", "holds"),
    [
        ("{yes}\nls none\n{asked}", True),
        ("trap 'exit 0' EXIT\n{yes}\nls none\n{asked}", False),
        ("trap 'exit 0' ERR\n{yes}\nls none\n{asked}", False),
        ("leave() {{ exit 0; }}\ntrap leave EXIT\n{yes}\nls none\n{asked}", False),
        ("(trap 'exit 0' EXIT\n{yes}\nls none\n{asked})", False),
        ("ci/write.sh", False),
        ("trap 'exit 0' EXIT\ncat answer >> \"$GITHUB_{file}\"\nls none\n{asked}", False),
    ],
)
def test_what_a_later_line_replaces_stays_where_a_trap_ends_the_script_well_between_them(script: str, holds: bool):
    for file, given in (("OUTPUT", "${{ steps.s.outputs.ok }}"), ("ENV", "${{ env.ok }}")):
        lines = {"yes": f'echo "ok=true" >> "$GITHUB_{file}"', "asked": f'echo "ok={ASK}" >> "$GITHUB_{file}"', "file": file}
        files = {"ci/write.sh": "#!/bin/bash\ntrap 'exit 0' EXIT\n{yes}\nls none\n{asked}\n".format(**lines)}
        merge = {"env": {"OK": given}, "run": f'[ "$OK" = true ] || exit 1\n{MERGE}'}
        assert clean({"id": "s", "run": script.format(**lines)}, merge, files=files) is holds


def test_output_counts_under_a_trap_that_ends_well_when_a_later_line_replaces_nothing_that_lets_the_merge_run():
    merge = {"env": {"OK": "${{ steps.s.outputs.ok }}"}, "run": f'[ "$OK" = true ] || exit 1\n{MERGE}'}
    for first in ("", 'echo "ok=no" >> "$GITHUB_OUTPUT"\n'):
        script = f"trap 'exit 0' EXIT\n{first}ls none\necho \"ok={ASK}\" >> \"$GITHUB_OUTPUT\""
        assert clean({"id": "s", "run": script}, merge, files={})
