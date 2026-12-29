#!/usr/bin/env bash
# Move the checkouts of this repository and of the dotfiles out of the project, so that no hook reads them.
set -euo pipefail

shared="$RUNNER_TEMP/shared-hooks"
mv .shared-hooks "$shared"
tools="$shared/dotfiles/home/dot-config/mise/conf.d/hooks.toml"
for file in "$shared/dotfiles/home/dot-config/hk/config.pkl" "$tools"; do
  if [[ ! -f "$file" ]]; then
    echo "::error::The pinned commit of the dotfiles has no ${file#"$shared/dotfiles/"}."
    exit 1
  fi
done
echo "SHARED_HOOKS=$shared" >> "$GITHUB_ENV"
echo "tools-hash=$(sha256sum < "$tools" | cut -d ' ' -f 1)" >> "$GITHUB_OUTPUT"
for repository in gh-workflows dotfiles; do
  echo "$repository: $(git -C "$shared/$repository" rev-parse HEAD)"
done
echo "project: $(git rev-parse HEAD)"
