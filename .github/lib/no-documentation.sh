#!/usr/bin/env bash
# Show that this run leaves out the check of the documentation, and refuse that in a project that could have it.
set -euo pipefail

if [[ -e .vale.ini ]]; then
  echo "::error::This project has a .vale.ini. Remove 'documentation: false' from its workflow file."
  exit 1
fi
message="Nobody checked the documentation: the workflow file says 'documentation: false'."
echo "::notice::$message"
echo "$message" >> "$GITHUB_STEP_SUMMARY"
