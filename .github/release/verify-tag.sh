#!/usr/bin/env bash
set -euo pipefail
: "${TAG:?}" "${SIGNERS:?}" "${GNUPGHOME:?}" "${BUILT_SHA:?}"
install -d -m 700 "$GNUPGHOME"
signers_file="$GNUPGHOME/release-signers.asc"
git show "$SIGNERS" > "$signers_file"
gpg --batch --import "$signers_file"
git tag -v "$TAG"
named="$(git for-each-ref --format='%(tag)' "refs/tags/${TAG}")"
test "$named" = "$TAG"
tagged="$(git rev-parse --verify "refs/tags/${TAG}^{commit}")"
built="$(git rev-parse --verify "${BUILT_SHA}^{commit}")"
test "$tagged" = "$built"
