#!/usr/bin/env bash
set -eo pipefail
base="${BASE_INPUT:-${PR_BASE:+origin/$PR_BASE}}"  # nocheck: clean.default-value -- precedence of the three event sources, an empty result fails below
base="${base:-$PUSH_BEFORE}"  # nocheck: clean.default-value -- precedence of the three event sources, an empty result fails below
if [[ ( -z "$base" || "$base" =~ ^0+$ ) && -n "$DEFAULT_BRANCH" ]]; then base="$(git merge-base "origin/${DEFAULT_BRANCH}" HEAD)" || exit 2; fi
if [[ -z "$base" || "$base" =~ ^0+$ ]]; then echo "::error::no base for the differential gate: pass inputs.base-ref" >&2; exit 2; fi
test "$(git rev-parse --is-shallow-repository)" = false
sha="$(git rev-parse --verify "${base}^{commit}")"
echo "sha=${sha}" >> "$GITHUB_OUTPUT"
