#!/usr/bin/env bash
# Run the checks of the plugin that read the Git index and the settings of the project. Report all failures together.
set -uo pipefail

checks="$1/hooks/git"
failed=0

fail() {
  echo "::error::$1 The log above has the details."
  failed=1
}

python3 -B "$checks/markers.py" || fail "Markers of laws or owner decisions stand outside their permitted places."
git ls-files -z | xargs -0r python3 -B "$checks/code_file_lines.py" || fail "Source files are too long."
python3 -B "$checks/changelog.py" || fail "The changelog breaks its layout."
exit "$failed"
