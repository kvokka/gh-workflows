#!/usr/bin/env bash
# Hand the result of the scan to the next job. A finding or a scan that is incomplete is a result, not a failure.
set -euo pipefail

result=$(python3 -B "$GITHUB_ACTION_PATH/../../../checks/report_vulnerabilities.py" --json "$FOLDER") || echo "::warning::The scan is incomplete."
if [[ -z "$result" ]]; then
  echo "::warning::The scan gave no result."
  exit 1
fi
echo "result=$result" >> "$GITHUB_OUTPUT"
