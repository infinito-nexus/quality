#!/bin/bash
case "$1 $2" in
  "pr view") echo "$COMMIT" ;;
  "pr merge") echo "$*" >> "$MERGED" ;;
  "api repos/o/r/commits/$COMMIT") [ "$ANSWER" != error ] || exit 1; echo "$ANSWER" ;;
  *) exit 1 ;;
esac
