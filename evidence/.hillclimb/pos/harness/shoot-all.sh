#!/bin/bash
# Shoot every combination and keep the directory describing itself after each one.
#
# A 28-frame shoot outlives the call that started it: a sandbox restart, a killed shell,
# a browser that wedges - any of them leaves the directory holding whatever landed. A
# manifest written once at the end means that directory is an orphan that cannot be told
# apart from a failed run. So the builder runs after every combination, and what is on
# disk always says which tree it is and which frames exist.
#
#   shoot-all.sh <tree> <outdir> [port] [label] [build-id-file]
#
# The build id file is a parameter because a pair is shot from two trees in two directories:
# a fixed relative path reads THIS tree's build id while the frames came from the other one,
# and the manifest refuses them for the right reason at the wrong moment.
set -u
TREE=$1; OUT=$2; PORT=${3:-3100}; LABEL=${4:-P}; BUILD_ID_FILE=${5:-apps/web/.next/BUILD_ID}
cd "$(dirname "$0")/../../.." || exit 1
LOGIN=$(curl -s -X POST "http://127.0.0.1:8000/api/v1/auth/login" -H 'content-type: application/json' \
  -d '{"username":"admin","password":"rehearsal-admin-2026-long"}')
TOK=$(printf '%s' "$LOGIN" | jq -r '.data.access_token')
CSRF=$(printf '%s' "$LOGIN" | jq -r '.data.csrf_token')
if [ -z "$TOK" ] || [ "$TOK" = "null" ]; then echo "no token: is the API up?"; exit 1; fi
mkdir -p "$OUT"
for combo in "390 light" "390 dark" "1440 light" "1440 dark"; do
  set -- $combo
  echo "=== $1 $2 $(date +%H:%M:%S)"
  node .hillclimb/pos/harness/shooter.mjs --token "$TOK" --csrf "$CSRF" --port "$PORT" \
    --only "$1" --theme "$2" --out "$OUT" --label "$LABEL" --tree "$TREE" 2>&1 | tail -3
  node .hillclimb/pos/harness/manifest.mjs --dir "$OUT" --tree "$TREE" \
    --build-id-file "$BUILD_ID_FILE" \
    --font "Segoe UI, Tahoma, Noto Naskh Arabic, Arial, sans-serif" 2>&1 | tail -2
done
echo "ALL DONE $(date +%H:%M:%S)"
