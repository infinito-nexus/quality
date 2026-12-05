#!/usr/bin/env bash
set -eo pipefail
cp -a -- "$GITHUB_WORKSPACE/." "$RUNNER_TEMP/ort-project"
yq -o=json 'explode(.)' rules/legal.yml | python3 .github/ort/excludes.py > "$RUNNER_TEMP/ort-project/.ort.yml"
chmod -R a+rwX "$RUNNER_TEMP/ort-project"
