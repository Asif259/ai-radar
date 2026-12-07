#!/bin/zsh
# Run every collector once. Used by the daily schedule; safe to run by hand.
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"  # launchd starts with a bare PATH
cd "${0:A:h}/.."
mkdir -p data
{
  echo "=== $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  if [[ -f .env ]]; then
    uv run --env-file .env python -m intel.collect
  else
    uv run python -m intel.collect
  fi
} >> data/collect.log 2>&1
