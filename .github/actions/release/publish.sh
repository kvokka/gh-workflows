#!/usr/bin/env bash
# Upload the files to each draft that Release Please created for this commit, then publish it.
set -euo pipefail
shopt -s nullglob

files=("$GITHUB_WORKSPACE"/dist/*)
drafts=$(gh api --paginate "repos/$GH_REPO/releases?per_page=100" --jq '.[]
  | select(.draft and .author.login == "github-actions[bot]" and .target_commitish == env.COMMIT) | "\(.tag_name) \(.id)"' | sort)
if [[ -z "$drafts" ]]; then
  echo "::notice::The release of $COMMIT is public already."
  exit
fi
tags=()
while read -r tag id; do
  # Release Please creates the draft again if it stopped before it could mark the pull request.
  if [[ " ${tags[*]} " == *" $tag "* ]]; then
    gh api --method DELETE "repos/$GH_REPO/releases/$id"
  else
    tags+=("$tag")
  fi
done <<< "$drafts"
type=$(gh api "repos/$GH_REPO/contents/release-please-config.json?ref=$COMMIT" --jq '.content | @base64d | fromjson | .["changelog-type"]')
for tag in "${tags[@]}"; do
  notes=()
  if [[ "$type" == github ]]; then
    # The release pull request misses what someone merged seconds before it. GitHub lists all that this commit holds.
    release=$(gh api "repos/$GH_REPO/commits/$COMMIT/pulls" --jq '.[0].number')
    body=$(gh api "repos/$GH_REPO/releases/generate-notes" -f tag_name="$tag" -f target_commitish="$COMMIT" --jq .body |
      grep -v "/pull/$release\$")
    notes=(--notes "$body")
  fi
  if (( ${#files[@]} )); then
    gh release upload "$tag" --clobber "${files[@]}"
  fi
  # GitHub creates the tag now.
  gh release edit "$tag" --draft=false "${notes[@]}"
done
