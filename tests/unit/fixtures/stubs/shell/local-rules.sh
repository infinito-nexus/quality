#!/bin/sh
IFS= read -r real < "$0.stub/real"
IFS= read -r rules < "$0.stub/rules"
for word in "$@"; do
  shift
  [ "$word" != p/security-audit ] || word="$rules"
  set -- "$@" "$word"
done
exec "$real" "$@"
