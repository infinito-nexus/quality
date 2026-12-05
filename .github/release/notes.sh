#!/usr/bin/env bash
set -eo pipefail
published="not published: vars.QUALITY_IMAGE_RELEASE is off"
if [[ -n "$DIGEST" ]]; then published="${IMAGE}@${DIGEST}"; fi
printf 'PyPI: https://pypi.org/project/kvb-quality/%s/\nImage: %s\n' "${TAG#v}" "$published" > "$RUNNER_TEMP/notes.md"
gh release create "$TAG" --repo "$GITHUB_REPOSITORY" --verify-tag --title "$TAG" --notes-file "$RUNNER_TEMP/notes.md" dist/*
