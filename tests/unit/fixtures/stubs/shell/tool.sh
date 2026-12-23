#!/bin/sh
data="$0.stub"
name="${0##*/}"

emit() {
  while IFS= read -r line || [ -n "$line" ]; do
    printf '%s\n' "$line"
  done < "$1"
}

value() {
  IFS= read -r found < "$data/$1" || [ -n "$found" ]
  printf '%s' "$found"
}

if [ -f "$data/log" ]; then
  log=$(value log)
  case "$(value log_format)" in
    name) printf '%s\n' "$name $*" >> "$log" ;;
    args) printf '%s\n' "$*" >> "$log" ;;
    pwd) printf '%s\n' "$PWD" "$@" >> "$log" ;;
  esac
fi
if [ -f "$data/touch" ]; then
  : >> "$(value touch)"
fi
if [ -f "$data/stdout" ]; then
  emit "$data/stdout"
fi
if [ -f "$data/cat" ]; then
  emit "$(value cat)"
fi
if [ -f "$data/stderr" ]; then
  emit "$data/stderr" >&2
fi
if [ -f "$data/background" ]; then
  sleep 600 &
  echo $! > "$(value background)"
  wait
fi
if [ -f "$data/sleep" ]; then
  exec sleep "$(value sleep)"
fi
if [ -f "$data/signal" ]; then
  kill -KILL $$
fi
if [ -f "$data/exit" ]; then
  exit "$(value exit)"
fi
exit 0
