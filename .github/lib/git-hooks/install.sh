#!/usr/bin/env bash
# Install the tools of the global hooks and make the dotfiles the global layer of hk and mise in the next steps.
set -euo pipefail

config="$SHARED_HOOKS/dotfiles/home/dot-config"
export MISE_GLOBAL_CONFIG_FILE="$config/mise/conf.d/hooks.toml"
# Outside the project, whose lockfile doesn't list these tools.
mise -C "$SHARED_HOOKS" install
{
  echo "MISE_GLOBAL_CONFIG_FILE=$MISE_GLOBAL_CONFIG_FILE"
  echo "HK_CONFIG_DIR=$config/hk"
  # The installed tools of the project already match its lockfile. A project that sets locked would hide the global ones.
  echo "MISE_LOCKED=0"
} >> "$GITHUB_ENV"
