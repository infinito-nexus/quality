#!/usr/bin/env bash
set -eo pipefail
status=0
sudo unshare --net -- setpriv --reuid="$(id -u)" --regid="$(id -g)" --init-groups -- env PATH="$PATH" HOME="$HOME" "$RUNNER_TEMP/quality/bin/quality" check --all --db "$RUNNER_TEMP/quality-db" --sarif "$RUNNER_TEMP/quality.sarif" > /dev/null || status=$?
test "$status" -le 1
