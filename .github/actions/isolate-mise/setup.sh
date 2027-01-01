#!/usr/bin/env bash
# The runner clears RUNNER_TEMP before and after each job. Keep installed tools in MISE_DATA_DIR.
set -euo pipefail

settings=$(mktemp -d "$RUNNER_TEMP/settings.XXXXXXXX")
{
  echo "MISE_CONFIG_DIR=$settings/mise"
  echo "MISE_GLOBAL_CONFIG_FILE=$settings/mise/config.toml"
  echo "MISE_SYSTEM_CONFIG_FILE=$settings/system.toml"
  echo "MISE_STATE_DIR=$settings/state"
  # mise also searches ancestors of the checkout and of the global hooks moved into RUNNER_TEMP.
  # Reports run from .shared/gh-workflows and must ignore any project left in the workspace.
  echo "MISE_CEILING_PATHS=$GITHUB_WORKSPACE/.shared:${GITHUB_WORKSPACE%/*}:$RUNNER_TEMP"
  echo "GH_CONFIG_DIR=$settings/gh"
} >> "$GITHUB_ENV"
