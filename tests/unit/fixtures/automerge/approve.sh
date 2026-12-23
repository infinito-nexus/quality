#!/usr/bin/env bash
# Environment:
#   GH_TOKEN           merge App token
#   GITHUB_EVENT_PATH  payload of the pull_request_target event
#   GITHUB_REPOSITORY  owner/name of this repository
#   TITLE              title of the merge-approved check run
set -euo pipefail

head_sha=$(jq -r .pull_request.head.sha "$GITHUB_EVENT_PATH")
pr_url=$(jq -r .pull_request.html_url "$GITHUB_EVENT_PATH")

gh api -X POST "repos/${GITHUB_REPOSITORY}/check-runs" \
  -f name=merge-approved -f head_sha="${head_sha}" -f status=completed -f conclusion=success \
  -f "output[title]=${TITLE}" -f "output[summary]=Approves ${head_sha} only; a new push needs a new approval."
gh pr merge --auto --merge --match-head-commit "${head_sha}" "${pr_url}" ||
  gh pr merge --merge --match-head-commit "${head_sha}" "${pr_url}"
