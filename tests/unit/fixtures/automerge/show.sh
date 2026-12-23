#!/usr/bin/env bash
set -f

show() {
  for word; do
    printf '%s\0' "$word"
  done
  printf '\1'
}
