#!/bin/sh
data="$0.stub"

value() {
  IFS= read -r found < "$data/$1" || [ -n "$found" ]
  printf '%s' "$found"
}

for last in "$@"; do :; done
if [ "$last" = --batch ]; then
  echo $$ > "$(value pidfile)"
  exec sleep 60
fi
exec "$(value git)" "$@"
