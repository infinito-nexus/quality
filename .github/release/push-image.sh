#!/usr/bin/env bash
set -eo pipefail
printf '%s' "$GHCR_TOKEN" | nix run --inputs-from . nixpkgs#skopeo -- login ghcr.io --username "$GITHUB_ACTOR" --password-stdin
mkdir -p "$RUNNER_TEMP/digests"
nix run --inputs-from . nixpkgs#skopeo -- --insecure-policy copy --digestfile "$RUNNER_TEMP/digests/$ARCH" "docker-archive:$RUNNER_TEMP/image" "$DESTINATION"
