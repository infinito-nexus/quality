#!/usr/bin/env bash
# Environment:
#   GH_TOKEN           merge App token
#   GITHUB_EVENT_PATH  payload of the pull_request_target unlabeled or edited event
#   GITHUB_REPOSITORY  owner/name of this repository
#   TITLE              title of the failing merge-approved check runs
# Exit codes:
#   0  auto-merge is off and every commit of the pull request carries a failing merge-approved
#   1  at least one of these calls failed; the others still ran
set -uo pipefail

number=$(jq -r .pull_request.number "$GITHUB_EVENT_PATH")
head_sha=$(jq -r .pull_request.head.sha "$GITHUB_EVENT_PATH")
pr_url=$(jq -r .pull_request.html_url "$GITHUB_EVENT_PATH")
status=0

armed=$(gh pr view "${pr_url}" --json autoMergeRequest --jq '.autoMergeRequest != null') || armed=unknown
if [ "$armed" != false ]; then
  gh pr merge --disable-auto "${pr_url}" || status=1
fi

commits=$(gh api --paginate "repos/${GITHUB_REPOSITORY}/pulls/${number}/commits" --jq '.[].sha') || status=1

while read -r sha; do
  [ -n "$sha" ] || continue
  gh api -X POST "repos/${GITHUB_REPOSITORY}/check-runs" \
    -f name=merge-approved -f head_sha="${sha}" -f status=completed -f conclusion=failure \
    -f "output[title]=${TITLE}" -f "output[summary]=Approval of ${sha} withdrawn." || status=1
done <<< "${head_sha}
${commits}"

exit "$status"
