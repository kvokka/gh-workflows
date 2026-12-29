#!/usr/bin/env bash
# Build the archive of the commands for a release. mise installs it from there and expects this layout.
set -euo pipefail

version=$(jq -er '."."' .release-please-manifest.json)
mkdir -p dist
git archive --prefix="gh-workflows-$version/" --add-file=LICENSE --output="dist/gh-workflows-$version.tar.gz" "${1:-HEAD}:checks"
