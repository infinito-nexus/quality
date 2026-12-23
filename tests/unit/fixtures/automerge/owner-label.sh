#!/usr/bin/env bash
# Environment:
#   GH_TOKEN           token that reads the pull request and its issue events
#   GITHUB_EVENT_PATH  payload of the pull_request_target labeled event
#   GITHUB_REPOSITORY  owner/name of this repository
# Exit codes:
#   0  the sender is listed for "*" in the checked-out .github/CODEOWNERS, the latest
#      operator-approved label event of the pull request is the sender adding it, and the
#      live pull request is open, against the default branch, labelled and at the event head
#   1  any of these does not hold
set -euo pipefail

number=$(jq -r .pull_request.number "$GITHUB_EVENT_PATH")
head_sha=$(jq -r .pull_request.head.sha "$GITHUB_EVENT_PATH")
sender=$(jq -r .sender.login "$GITHUB_EVENT_PATH")
default_branch=$(jq -r .repository.default_branch "$GITHUB_EVENT_PATH")

awk -v owner="@${sender}" '$1 == "*" { found = 0; for (i = 2; i <= NF; i++) if ($i == owner) found = 1 } END { exit !found }' .github/CODEOWNERS

last=$(gh api --paginate "repos/${GITHUB_REPOSITORY}/issues/${number}/events" \
  --jq '.[] | select((.event == "labeled" or .event == "unlabeled") and .label.name == "operator-approved") | "\(.event) \(.actor.login)"' | tail -n 1)
test "$last" = "labeled ${sender}"

live=$(gh api "repos/${GITHUB_REPOSITORY}/pulls/${number}" \
  --jq '[.state, .head.sha, .base.ref, (any(.labels[]; .name == "operator-approved") | tostring)] | join(" ")')
test "$live" = "open ${head_sha} ${default_branch} true"
