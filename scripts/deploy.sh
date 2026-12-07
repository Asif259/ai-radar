#!/usr/bin/env bash
# Publish the read-only dashboard to Vercel with freshly collected data.
# Only committed files and a new database go up: never .env, data/providers.json or your own database.
set -euo pipefail
cd "$(dirname "$0")/.."
stage="$(mktemp -d)/ai-radar"
trap 'rm -rf "$(dirname "$stage")"' EXIT
mkdir -p "$stage"
git archive HEAD | tar -x -C "$stage"
sed -n '/^\[theme\]/,$p' "$stage/.streamlit/config.toml" > "$stage/theme.toml"
cat "$stage/deploy/streamlit.toml" "$stage/theme.toml" > "$stage/.streamlit/config.toml"
rm -rf "$stage/tests" "$stage/docs"
# .gitignore hides data/ from uploads; .vercelignore replaces it so the snapshot goes up.
printf ".vercel\n.env*\nnone.json\n" > "$stage/.vercelignore"
# INTEL_PROVIDERS points nowhere, so no AI key is ever used for the public data.
INTEL_DB="$stage/data/public.db" INTEL_PROVIDERS="$stage/none.json" uv run python -m intel.collect \
  || echo "Some sources failed; deploying what was collected."
rows=$(python3 -c 'import sqlite3,sys; print(sqlite3.connect(sys.argv[1]).execute("select count(*) from items").fetchone()[0])' "$stage/data/public.db")
[ "$rows" -gt 0 ] || { echo "Nothing collected; keeping the current deployment."; exit 1; }
# CI sets VERCEL_ORG_ID and VERCEL_PROJECT_ID; on your Mac, link by project name.
[ -n "${VERCEL_PROJECT_ID:-}" ] || vercel link --yes --project ai-radar --cwd "$stage"
vercel deploy --prod --yes --cwd "$stage" ${VERCEL_TOKEN:+--token "$VERCEL_TOKEN"}
