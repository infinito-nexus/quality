#!/bin/sh
staged="$(git diff --cached --name-only)"
echo "$* $(git rev-parse HEAD) ${staged}" >>"${STUB_LOG}"
case "${staged}" in slow*) sleep "${STUB_SLEEP}" ;; esac
echo stub quality
exit "${STUB_EXIT}"
