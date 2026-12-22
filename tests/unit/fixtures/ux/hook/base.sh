#!/usr/bin/env bash
set -eu
count=$(git diff --cached --name-only | wc -l)
if [ "$count" -eq 0 ]; then
  echo "nothing is staged; run git add first" >&2
  exit 1
fi
echo "$count" > .git/staged
