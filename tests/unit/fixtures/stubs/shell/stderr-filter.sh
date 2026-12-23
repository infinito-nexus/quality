#!/bin/sh
data="$0.stub"
log=$(mktemp)
"$(cat "$data/real")" "$@" 2>"$log"
code=$?
grep -v "$(cat "$data/silent")" "$log" >&2
rm -f "$log"
exit $code
