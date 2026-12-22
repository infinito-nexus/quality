#!/bin/sh
[ -z "$CALLS" ] || printf '%s\n' "$*" >> "$CALLS"
for word in "$@"; do
  case "$word" in
    clone) [ -z "$STDERR" ] || { printf '%s\n' "$STDERR" >&2; exit 128; };;
    rev-parse) echo "$SHA"; exit 0;;
  esac
done
