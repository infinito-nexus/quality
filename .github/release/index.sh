#!/usr/bin/env bash
set -eo pipefail
printf '%s' "$GHCR_TOKEN" | nix run --inputs-from . nixpkgs#crane -- auth login ghcr.io --username "$GITHUB_ACTOR" --password-stdin
amd64="$(cat "$RUNNER_TEMP/digests/amd64")"
arm64="$(cat "$RUNNER_TEMP/digests/arm64")"
nix run --inputs-from . nixpkgs#crane -- index append --docker-empty-base --manifest "$IMAGE@$amd64" --manifest "$IMAGE@$arm64" --tag "$IMAGE:$TAG"
digest="$(nix run --inputs-from . nixpkgs#crane -- digest "$IMAGE:$TAG")"
echo "digest=${digest}" >> "$GITHUB_OUTPUT"
