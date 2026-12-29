#!/usr/bin/env bash
# Stop with an explanation if the deploy key is missing or malformed. Never print any part of it.
set -euo pipefail

if [[ -z "$KEY" ]]; then
  echo "::error::The secret ENGINEERING_PRINCIPLES_KEY is missing. Add it to this repository and pass it to the workflow." \
    "GitHub gives no secrets to pull requests from forks and from Dependabot."
  exit 1
fi
if [[ "$KEY" != "-----BEGIN "*" PRIVATE KEY-----"*"-----END "*" PRIVATE KEY-----"* ]]; then
  echo "::error::The secret ENGINEERING_PRINCIPLES_KEY must be a whole private key," \
    "with its BEGIN and END lines."
  exit 1
fi
