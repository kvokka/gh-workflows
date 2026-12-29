#!/usr/bin/env bash
# Run the global hooks and those of the project on every file and on each incoming commit.
#
# hk merges both sets and runs them. This script adds what hk lacks: it blocks on warnings and on changed files, shows
# the whole tree as staged, limits the time, fails when no hook ran, and scans what a merge commit itself changes.
set -uo pipefail

# Seconds for each stage. The job of 15 minutes needs the rest for setup.
FILES_SECONDS=${FILES_SECONDS:-480}
MESSAGES_SECONDS=${MESSAGES_SECONDS:-60}
HISTORY_SECONDS=${HISTORY_SECONDS:-120}
# Seconds for a stopped command to end its children before the kill.
STOP_SECONDS=${STOP_SECONDS:-10}

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
failed=0

error() {
  local text=${1//'%'/%25}
  text=${text//$'\r'/%0D}
  echo "::error::${text//$'\n'/%0A}"
  failed=1
}

# Run a command from the tools of both layers. A log in a file can't hang on a child that keeps a pipe open.
run() {
  local stage=$1 seconds=$2
  shift 2
  code=0
  timeout --kill-after="$STOP_SECONDS" "$seconds" mise exec -- "$@" > "$work/log" 2>&1 || code=$?
  cat "$work/log"
  case $code in
    0) ;;
    124 | 137) error "$stage: stopped after $seconds seconds." ;;
    *) error "$stage: failed with exit code $code. The log above has the details." ;;
  esac
}

hooks() {
  run "$@"
  local findings
  # hk passes when no step has anything to do. A global step reads every file, so then the configs didn't load.
  if [[ $code -eq 0 ]] && ! grep -qE '^(❯ |no commits in )' "$work/log"; then
    error "$1: no hook ran."
  fi
  findings=$(awk -f "$here/diagnostics.awk" "$work/log")
  if [[ -n "$findings" ]]; then
    error "$1: a hook that passed reported this:"$'\n'"$findings"
  fi
}

changed_files() {
  git update-index -q --refresh
  git diff --name-only HEAD --
}

if [[ ! "$BASE" =~ ^[0-9a-f]{40}$ || "$(git rev-parse HEAD)" != "$HEAD_SHA" ]]; then
  error "Expected a pull request or a push, and a checkout of its head commit."
  exit 1
fi
if [[ "$(git rev-parse --is-shallow-repository)" != false ]]; then
  error "The checks of the commits need full history. Set fetch-depth to 0."
  exit 1
fi
if files=$(changed_files) && [[ -n "$files" ]]; then
  error "The preparation of the project changed tracked files:"$'\n'"$files"
  exit 1
fi

# Files that the preparation leaves behind don't belong to the commit.
export HK_STASH_UNTRACKED=0

files_stage() {
  # A repository without commits shows the whole tree as staged to the hooks that read the index.
  git init --quiet "$work/index"
  git rev-parse --path-format=absolute --git-path objects > "$work/index/.git/objects/info/alternates"
  local tree arguments=(hk run pre-commit --check --all --stash none) plan
  tree=$(git rev-parse 'HEAD^{tree}')
  local -x GIT_DIR="$work/index/.git" GIT_WORK_TREE=$PWD
  git read-tree "$tree"
  git update-index -q --refresh
  hooks "Files" "$FILES_SECONDS" "${arguments[@]}" --no-fail-fast
  # In check mode hk skips such a step and says nothing.
  if plan=$(mise exec -- "${arguments[@]}" --plan --json 2> /dev/null); then
    plan=$(jq -r '.steps[] | select(any(.reasons[]?; .kind == "no_command")) | .name' <<< "$plan")
    if [[ -n "$plan" ]]; then
      error "Files: these steps only fix, so nothing checked them. Give each one a check command:"$'\n'"$plan"
    fi
  fi
}
files_stage
if files=$(changed_files) && [[ -n "$files" ]]; then
  error "Files: the hooks changed tracked files:"$'\n'"$files"
fi

range="$BASE..$HEAD_SHA"
if [[ "$BASE" =~ ^0{40}$ ]]; then
  # The first push to a branch has no previous commit.
  range=$HEAD_SHA
  git log -1 --format=%B > "$work/message"
  hooks "Commit message" "$MESSAGES_SECONDS" hk run commit-msg "$work/message"
else
  hooks "Commit messages" "$MESSAGES_SECONDS" hk run commit-msg --from-ref "$BASE" --to-ref "$HEAD_SHA"
fi

# gitleaks passes when Git fails, and `hk util gitleaks-commits` skips what a merge commit itself changes.
if git rev-list --objects --missing=error "$range" > /dev/null; then
  run "History" "$HISTORY_SECONDS" \
    gitleaks git --no-banner --redact --verbose --log-opts="--diff-merges=first-parent $range"
else
  error "History: Git can't read the commits of $range."
fi
exit "$failed"
