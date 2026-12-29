#!/usr/bin/env bash
# Run the project's checks and reject changes to tracked files.
set -euo pipefail

revision=$(git rev-parse HEAD)
status=0
mise exec -- bash "$GITHUB_ACTION_PATH/run.sh" || status=$?
if ! git diff --cached --exit-code --name-status "$revision" -- ||
   ! git diff --exit-code --name-status --; then
  echo "::error::Project checks must leave tracked files and the Git index unchanged."
  exit 1
fi
exit "$status"
