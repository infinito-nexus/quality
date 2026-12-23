#!/usr/bin/env bash
exec 3>&1 2>/dev/null
GITHUB_OUTPUT=$(mktemp)
trap 'rm "$GITHUB_OUTPUT"' EXIT
export HEAD=headsha GITHUB_OUTPUT

gh() {
  if [ "$2" = merge ]; then
    echo "merge $3 $5" >&3
  fi
  return $((MASK >> $3 & 1))
}

maybe() {
  return $((MASK >> $1 & 1))
}

ended() {
  local line last=nothing
  while read -r line; do
    last=$line
  done < "$GITHUB_OUTPUT"
  echo "wrote $last"
  echo "end $1"
}
