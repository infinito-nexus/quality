#!/bin/sh
data="$0.stub"
suffix=$(cat "$data/suffix")
n=0
for arg in "$@"; do
  case "$arg" in *"$suffix") n=$((n + 1)) ;; esac
done
[ "$n" -gt "$(cat "$data/limit")" ] && exec sleep 600
exec "$(cat "$data/real")" "$@"
