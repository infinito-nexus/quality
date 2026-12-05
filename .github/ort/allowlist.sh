#!/usr/bin/env bash
set -eo pipefail
mkdir -p "$RUNNER_TEMP/ort/config"
yq -o=json 'explode(.)' rules/legal.yml | jq -r --arg project "$PROJECT_LICENSE" '.[] | select(.id == "legal.dependency-license") | .enforcer.any as $e | $e.allow[$project][] | $e.groups[.][]' > "$RUNNER_TEMP/ort/config/allowed.txt"
test -s "$RUNNER_TEMP/ort/config/allowed.txt"
chmod -R a+rwX "$RUNNER_TEMP/ort"
