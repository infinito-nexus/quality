import pytest

from tests.unit.bots.automerge.signature.test_answers import judged
from tests.unit.bots.automerge.test_signature import (
    ASK,
    MERGE,
    VERIFIED,
    clean,
)

WAIT = "sleep 5"
OF_ONE = VERIFIED.replace("$SHA", "$sha")
SKIP = 'echo "skip=true" >> "$GITHUB_OUTPUT"'
COUNTED = 'count=$((count + 1))\n[ "$count" -lt 5 ] || exit 1'


@pytest.mark.parametrize(
    "check",
    [
        f"until {VERIFIED}; do {WAIT}; done",
        f"count=0\nuntil {VERIFIED}; do\n{COUNTED}\n{WAIT}\ndone",
        f"count=0\nuntil {VERIFIED}; do\ncount=$((count + 1))\nif [ $count -ge 5 ]; then echo no; exit 1; fi\n{WAIT}\ndone",
        f"while ! {VERIFIED}; do {WAIT}; done",
        f'verified={ASK}\nwhile [ "$verified" != true ]; do\n{COUNTED}\n{WAIT}\nverified={ASK}\ndone',
        f'verified=false\nuntil [ "$verified" = true ]; do\n{COUNTED}\nverified={ASK}\ndone',
        f"while true; do {VERIFIED} && break; {WAIT}; done",
        f"while :; do\nif {VERIFIED}; then break; fi\n{COUNTED}\ndone",
        f'for try in 1 2 3; do\nverified={ASK}\nif [ "$verified" = true ]; then break; fi\n{WAIT}\ndone\n[ "$verified" = true ] || exit 1',
        f'for try in $(seq 5); do\nverified={ASK}\n[ "$verified" = true ] && break\n{WAIT}\ndone\n[ "$verified" = true ]',
        f'for try in $(seq 1 5); do\nverified={ASK}\n[ "$verified" = true ] && break\n{WAIT}\ndone\n[ "$verified" = true ]',
        f'for try in {{1..5}}; do\nverified={ASK}\n[ "$verified" = true ] && break\n{WAIT}\ndone\n[ "$verified" = true ]',
        f'ok=false\nfor try in $(seq 5); do\nif {VERIFIED}; then ok=true; break; fi\n{WAIT}\ndone\n[ "$ok" = true ] || exit 1',
        f"n=0\nuntil {VERIFIED}; do\n((n+=1))\nif [ $n -ge 3 ]; then exit 1; fi\n{WAIT}\ndone",
        f"n=0\nuntil {VERIFIED}; do\n((n++)) || true\n(( n < 5 )) || exit 1\n{WAIT}\ndone",
        f"check() {{\n{VERIFIED} && return 0\n[ \"$1\" -gt 0 ] || return 1\n{WAIT}\ncheck $(($1 - 1))\n}}\ncheck 5",
        f"SECONDS=0\nuntil {VERIFIED}; do {WAIT}; [ $SECONDS -lt 60 ] || exit 1; done",
        f"for ((i = 0; i < 5; i++)); do {VERIFIED} && break; {WAIT}; done\n{VERIFIED}",
        f"for try in $(seq 5); do {VERIFIED} && exit_code=0 && break; exit_code=1; {WAIT}; done\n{VERIFIED}",
        f"for each in $(seq 010); do {VERIFIED} || exit 1; done",
        f"for each in $(seq 01 5); do {VERIFIED} || exit 1; done",
        f"for ((i = 0; i < 010; i++)); do {VERIFIED} || exit 1; done",
        f"for ((i = 07; i < 010; i++)); do {VERIFIED} || exit 1; done",
        f'for sha in "$SHA"; do {OF_ONE} || exit 1; done',
        f'for sha in "$SHA"; do\n{OF_ONE} || {{ echo no; exit 1; }}\ndone',
        f'for name in "pre-$NAME"; do {VERIFIED} || exit 1; done',
    ],
)
def test_loop_that_asks_again_until_the_commit_is_verified_counts(check: str):
    assert judged(check, {}) == {True}


@pytest.mark.parametrize(
    "check",
    [
        f"until {VERIFIED}; do break; done",
        f"until {VERIFIED} || [ $((count += 1)) -ge 5 ]; do {WAIT}; done",
        f'until {VERIFIED}; do\ncount=$((count + 1))\n[ "$count" -lt 5 ] || break\ndone',
        f"while {VERIFIED}; do {WAIT}; done",
        f"while ! {VERIFIED} && [ $SECONDS -lt 60 ]; do {WAIT}; done",
        f'verified={ASK}\nwhile [ "$verified" != true ]; do\nverified=$(date)\ndone',
        f'verified={ASK}\nwhile [ "$verified" = false ]; do\n{WAIT}\nverified={ASK}\ndone',
        f"while read -r line; do {VERIFIED} || exit 1; done < file",
        f"for try in $(seq 5); do {VERIFIED} && break; {WAIT}; done",
        f'for try in $TRIES; do\nverified={ASK}\n[ "$verified" = true ] && break\ndone\n[ "$verified" != false ]',
        f"for each in $(cat list); do {VERIFIED} || exit 1; done",
        f"for each in $(seq 0); do {VERIFIED} || exit 1; done",
        f"for each in $(seq 5 1); do {VERIFIED} || exit 1; done",
        f"for each in $(seq 00); do {VERIFIED} || exit 1; done",
        f"for ((i = 8; i < 010; i++)); do {VERIFIED} || exit 1; done",
        f"for ((i = 0; i < 08; i++)); do {VERIFIED} || exit 1; done",
        f"for sha in $SHAS; do {VERIFIED} || exit 1; done",
        f'for each in "$@"; do {VERIFIED} || exit 1; done',
        f'list=()\nfor each in "${{list[@]}}"; do {VERIFIED} || exit 1; done',
        f'for sha in "$OTHER"; do {OF_ONE} || exit 1; done',
        f'for sha in "$SHA"; do {OF_ONE} || break; done',
        f"timeout 60 bash -c 'until {VERIFIED}; do {WAIT}; done' || true",
        f"(until {VERIFIED}; do exit 0; done)",
        f"until {VERIFIED}; do {WAIT}; done &\nwait",
        f"until {VERIFIED}; do {WAIT}; done | cat",
        f"until {VERIFIED}; do continue; done || true",
        f"check() {{ until {VERIFIED}; do return 0; done; }}\ncheck",
        f"n=0\nuntil {VERIFIED}; do\n((n+=1))\nif [ $n -ge 3 ]; then break; fi\n{WAIT}\ndone",
        f"n=0\nuntil {VERIFIED}; do ((++n)); [ $n -lt 3 ] || break; done",
        f"n=0\nwhile [ $n -lt 3 ]; do {VERIFIED} && break; let n+=1; done",
        f"n=0\nwhile [ $n -lt 3 ]; do {VERIFIED} && break; let 'n += 1'; done",
        f"n=0\nuntil {VERIFIED}; do : $((n++)); [ $n -lt 3 ] || break; done",
        f"n=0\nuntil {VERIFIED}; do last=${{tries[n++]}}; [ $n -lt 3 ] || break; done",
        f"n=0\nuntil {VERIFIED}; do [[ n++ -lt 9 ]]; [ $n -lt 3 ] || break; done",
        f"declare -i n=1\nuntil {VERIFIED}; do n+=1; [ $n -ne 2 ] || break; done",
        f"SECONDS=0\nuntil {VERIFIED}; do {WAIT}; if [ $SECONDS -ge 60 ]; then break; fi; done",
        *(
            f'n=0\nuntil {VERIFIED}; do\n[ "$n" -ge 5 ] && break\n{step}\ndone'
            for step in ('echo "${try:-$((n++))}"', 'echo "$[n++]"', "tries=($((n += 1)))", 'echo "${note:-try $((n += 1))}"', "declare -a tries=([n++]=1)")
        ),
        f'set -- 1 2 4 8 16 32\nuntil {VERIFIED}; do\n[ -n "$1" ] || break\nsleep "$1"\nshift\ndone',
        f"stop() {{ [ -f stop ] && break; }}\nuntil {VERIFIED}; do {WAIT}; stop; done",
        f"late=no\ntrap 'late=yes' ALRM\n(sleep 9; kill -ALRM $$) &\nuntil {VERIFIED}; do\n[ \"$late\" = yes ] && break\n{WAIT}\ndone",
        f"(while true; do eval 'exit 0'; done) || {VERIFIED}",
        f"i=5\nfor ((i = 0; i < 1; i++)); do {VERIFIED} || echo no; done\n[ $i -eq 5 ]",
        f"for ((i = 9; i < 011; i++)); do {VERIFIED} || exit 1; done",
        f"seq() {{ :; }}\nfor try in $(seq 5); do {VERIFIED} || exit 1; done",
    ],
)
def test_loop_that_ends_without_a_verified_commit_proves_nothing(check: str):
    assert judged(check, {}) == {False}


@pytest.mark.parametrize(
    ("script", "holds"),
    [
        (f"for each in 1 2; do {VERIFIED} || {SKIP}; done", True),
        (f"for each in 1 2; do if ! {VERIFIED}; then {SKIP}; fi; done", True),
        (f"set +e\nfor each in 1 2; do {VERIFIED}; done\ndate", False),
        (f"for each in $LIST; do {VERIFIED} || {SKIP}; done", False),
        (f"for each in 1 2; do [ -f x ] && break; {VERIFIED} || {SKIP}; done", False),
        (f"for each in 1 2; do [ -f x ] || continue; {VERIFIED} || {SKIP}; done", False),
        (f"for each in 1 2; do [ -f x ] && ! {VERIFIED} && {SKIP}; done || true", False),
        (f"for each in 1 2; do {VERIFIED} || {SKIP}; done\n[ -f x ] && echo skip= >> \"$GITHUB_OUTPUT\"", False),
        (f"while [ -f x ]; do {VERIFIED} || {SKIP}; done", False),
        (f"for each in {{1..3}}; do {VERIFIED} || {SKIP}; done", True),
        (f"shopt -s nullglob\nfor each in ci/*.sh; do {VERIFIED} || {SKIP}; done", False),
        (f"shopt -s nullglob\nfor each in 'ci'/*.sh; do {VERIFIED} || {SKIP}; done", False),
        (f"for each in {{a,b}}; do {VERIFIED} || {SKIP}; done", True),
        (f"for each in {{,}}; do {VERIFIED} || {SKIP}; done", False),
        (f"shopt -s nullglob\nname='*.sh'\nfor each in \"ci\"/$name; do {VERIFIED} || {SKIP}; done", False),
        (f"shopt -s nullglob\nfor each in \"ci\"/$(echo '*.sh'); do {VERIFIED} || {SKIP}; done", False),
        (f"list=()\nall='list[@]'\nfor each in \"${{!all}}\"; do {VERIFIED} || {SKIP}; done", False),
        (f"select each in a b; do {VERIFIED} || {SKIP}; break; done", False),
        (f"for each in 1 2; do {{ {VERIFIED} || {SKIP}; }} & done", False),
        (f"for each in 1 2; do {VERIFIED} || {SKIP}; done &", False),
    ],
)
def test_output_a_loop_writes_for_sure_keeps_the_merge_away(script: str, holds: bool):
    assert clean({"id": "s", "run": script}, {"if": "steps.s.outputs.skip != 'true'", "run": MERGE}, files={}) is holds


def test_loop_that_cannot_end_well_fails_the_chain_behind_it_as_its_last_round_does():
    assert judged(f"verified=no\nwhile [ $verified = no ]; do verified=yes; false; done || exit 1\n{VERIFIED}", {}) == {True}
    assert judged(f"if ! while true; do {VERIFIED} || break; done; then exit 1; fi", {}) == {False}


@pytest.mark.parametrize(
    "again",
    [
        'go() { if [ "$1" = force ]; then {merge}; return; fi; if {check}; then {merge}; else go force; fi; }\ngo normal',
        'go() { if [ "$1" -ge 5 ]; then {merge}; return; fi; {check} || go $(($1 + 1)); }\ngo 0',
        'mode=strict\ngo() { if [ "$mode" = strict ] && ! {check}; then mode=loose; go; else {merge}; fi; }\ngo',
        "ci/go.sh strict",
    ],
)
def test_function_or_script_that_calls_itself_is_followed_with_other_words_too(again: str):
    def filled(text: str) -> str:
        return text.replace("{merge}", MERGE).replace("{check}", VERIFIED)

    script = filled('#!/bin/bash\nif [ "$1" = strict ] && ! {check}; then ci/go.sh loose; else {merge}; fi\n')
    assert not clean({"run": filled(again)}, files={"ci/go.sh": script})


def test_function_that_only_calls_itself_again_never_reaches_the_merge():
    script = f"go() {{ {VERIFIED} || go; }}\ngo\n{MERGE}"
    assert clean({"run": script}, files={})
    assert not clean({"env": {"FUNCNEST": "9"}, "run": script}, files={})
    assert not clean({"run": f"FUNCNEST=9\n{script}"}, files={})
