#!/usr/bin/env bash
# Find the commit of a release that someone merged and that isn't public yet. It looks at the state of the repository
# instead of the push, since a newer run can replace the waiting run of the merge, and a run can stop at any step.
set -euo pipefail

draft=$(gh api "repos/$GH_REPO/contents/release-please-config.json?ref=$GITHUB_SHA" --jq '.content | @base64d | fromjson | .draft')
if [[ "$draft" != true ]]; then
  echo '::error::Set "draft": true at the top of release-please-config.json. Without it a release is public before its files.'
  exit 1
fi
# Release Please removes the label as soon as it has created the draft.
# shellcheck disable=SC2016
merged=$(gh api graphql -F owner='{owner}' -F name='{repo}' -f query='query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: MERGED, labels: ["autorelease: pending"], last: 1) { nodes { mergeCommit { oid } } }
  }
}' --jq '.data.repository.pullRequests.nodes[].mergeCommit.oid')
drafts=$(gh api --paginate "repos/$GH_REPO/releases?per_page=100" \
  --jq '.[] | select(.draft and .author.login == "github-actions[bot]") | .target_commitish')
commit=${merged:-${drafts%%$'\n'*}}
echo "Unfinished release: ${commit:-none}"
echo "commit=$commit" >> "$GITHUB_OUTPUT"
