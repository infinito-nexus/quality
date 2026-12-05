#!/usr/bin/env bash
set -eo pipefail
if [[ ! "$QUALITY_REF" =~ ^[0-9a-f]{40}$ ]]; then echo "::error::inputs.quality-ref must be a full commit SHA" >&2; exit 2; fi
nix build "github:infinito-nexus/quality/${QUALITY_REF}#default" --out-link "$RUNNER_TEMP/quality"
echo "ref=${QUALITY_REF}" >> "$GITHUB_OUTPUT"
