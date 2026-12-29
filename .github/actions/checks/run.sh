#!/usr/bin/env bash
# Run the check task in the project's mise environment, within the time budget of that environment.
set -euo pipefail

export CI_BUDGET_SECONDS=${CI_BUDGET_SECONDS-300}
export TEST_BUDGET_SECONDS=${TEST_BUDGET_SECONDS-20}
for name in CI_BUDGET_SECONDS TEST_BUDGET_SECONDS; do
  if [[ ! "${!name}" =~ ^0*[1-9][0-9]*$ ]]; then
    echo "::error::$name must be a positive integer in seconds."
    exit 1
  fi
done
arguments=(--timeout "${CI_BUDGET_SECONDS}s")
if [[ "$COLLECT_FAILURES" == true ]]; then
  arguments+=(--continue-on-error)
fi
exec mise run "${arguments[@]}" "$TASK"
