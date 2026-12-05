#!/usr/bin/env bash
set -eo pipefail
if [[ ! "$QUALITY_REF" =~ ^[0-9a-f]{40}$ ]]; then echo "::error::job.workflow_sha is no full commit SHA" >&2; exit 2; fi
if [[ ! "$TOOL" =~ ^[a-z][a-z0-9-]*$ ]]; then echo "::error::inputs.tool must name a package of the quality flake" >&2; exit 2; fi
read -ra words <<< "$ARGS"
nix shell "github:infinito-nexus/quality/${QUALITY_REF}#${TOOL}" --command "$TOOL" "${words[@]}"
