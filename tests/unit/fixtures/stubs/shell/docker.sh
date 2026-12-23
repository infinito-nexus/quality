#!/bin/sh
data="$0.stub"
echo "docker $*" >> "$(cat "$data/log")"
if [ "$1" = image ] && [ "$2" = inspect ]; then
  if grep -qxF -- "$6" "$data/refs"; then
    cat "$data/id"
    exit 0
  fi
  echo "Error: No such image: $6" >&2
  exit 1
fi
if [ "$1" = save ]; then printf docker-archive > "$3"; exit 0; fi
exit 3
