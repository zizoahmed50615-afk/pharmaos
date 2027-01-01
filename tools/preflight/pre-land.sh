#!/usr/bin/env bash
# Run the CI job's steps against the tree you are about to land, in the job's order.
#
# WHY THIS EXISTS. A pre-landing checklist held in someone's head is a population of
# one, and it misses exactly the step that person did not think of. Measured 21 Dec
# 2026: a change was verified with tsc, vitest, a design gate and ruff, and landed -
# and pnpm lint, which is step 3 of the JS job, failed the branch, so the twelve design
# gates and the fifty static gates after it never ran. "Verified" has to mean the job's
# steps, not a subset someone remembered.
#
# WHAT IT RUNS, in the JS job's order (see .github/workflows/ci.yml):
#   format:check, lint, typecheck, build, check:i18n, the twelve design gates, the fifty
#   static register gates, then vitest. Plus the Python side's ruff ratchet and black.
#
# WHAT IT DOES NOT COVER, said plainly rather than left to trust: the browser gates (33
# of them need a renderer, and check:receipt-print is one of those now - it exits 78
# without a rendered bundle, so it belongs to the step that builds one, not here), the
# database gates (api-tests, web-tests, body-attr, licence-activation, upgrade-path), the
# wheel/SBOM/OSV job, the migration gates, and the Windows installer job. A green run here is not a green CI run; it is the JS job's
# static half plus Python lint, which is where tonight's misses were.
#
# Usage:  tools/preflight/pre-land.sh            # everything it covers
#         tools/preflight/pre-land.sh --js       # the JS half only
#         tools/preflight/pre-land.sh --api      # ruff + black only
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
MODE="${1:-all}"
failed=()

# A RIG THAT BORROWS IS WORSE THAN A RIG THAT IS ABSENT, because the absent one stops.
#
# WHY THIS EXISTS. A worktree whose apps/web/node_modules was a symlink into another checkout made tsc
# resolve @pharmaos/ui there, so a patch that HAD landed looked like a patch that had not (measured 22 Dec:
# cardOnPhone present 8 times in the file, and tsc still reporting a DataTableProps without it). The same
# fault then blocked a build and an employee chain. One fault, three symptoms, every one of them a confident
# number about a tree nobody was looking at.
#
# So before any step runs: every node_modules this script will use must resolve inside THIS worktree, or the
# script refuses with the path it found. Exit 78, the repository's "could not measure" code, because a
# borrowed rig is an abstention and not a failure of the tree.
guard_rig() {
  local bad=0
  local link real
  for link in node_modules apps/web/node_modules apps/web/node_modules/@pharmaos/ui packages/ui/node_modules; do
    [ -e "$ROOT/$link" ] || continue
    real="$(readlink -f "$ROOT/$link" 2>/dev/null || true)"
    case "$real" in
      "$ROOT"/*) ;;
      *)
        echo "REFUSING TO MEASURE: $link resolves to $real, which is outside this worktree ($ROOT)." >&2
        echo "  Every verdict below would describe that tree instead of this one, so none of them would be" >&2
        echo "  about the code being landed. Install in the worktree and run again:" >&2
        echo "    pnpm install --frozen-lockfile" >&2
        bad=1
        ;;
    esac
  done
  return "$bad"
}

if ! guard_rig; then
  exit 78
fi

# THE EXIT CODE IS THE COMMAND'S, NOT THE PAGER'S. A first version piped output through
# `tail`, so `black --check` reported OK while saying "No module named black": the status
# came from tail. Output is captured to a file, the status is read from the command, and
# only then is the tail printed.
run() {
  local label="$1"; shift
  local logf
  logf="$(mktemp)"
  echo ""
  echo "== $label"
  if "$@" >"$logf" 2>&1; then
    tail -4 "$logf"
    echo "-- $label OK"
  else
    tail -20 "$logf"
    echo "-- $label FAILED"
    failed+=("$label")
  fi
  rm -f "$logf"
}

PYTHON="${PYTHON:-python3}"

api_side() {
  run "python: ruff ratchet" bash -c "cd '$ROOT' && '$PYTHON' tools/lint-rules/check_ruff.py --ratchet tools/lint-rules/ruff.ratchet.json"
  # CI'S POPULATION, NOT A NEIGHBOURING ONE. This arm used to run
  # `black --check apps/api/src apps/api/tests packages` FROM THE ROOT, and black takes its
  # configuration from the common ancestor of the paths it is given - so adding `packages` moved that
  # ancestor to the repository root, where there is no pyproject.toml, and black fell back to
  # line-length 88 and reported every API file as unformatted. The workflow's own comment beside its
  # catalogue step documents exactly this ("measured: 375 files would be reformatted with the paths
  # combined"). An arm that measures a population CI does not have reports a red that means nothing,
  # which is the same defect as a gate whose population excludes its subject, one level down.
  #
  # So: the API tree the way queue-check.yml checks it, and the catalogue toolchain the way its own
  # step checks it - two calls, each with the config that belongs to it.
  run "python: black --check (apps/api)" bash -c "cd '$ROOT/apps/api' && '$PYTHON' -m black --check src tests"
  run "python: black --check (catalogue toolchain)" bash -c "cd '$ROOT/apps/api' && '$PYTHON' -m black --check --config pyproject.toml ../../tools/catalog-egypt"
}

js_side() {
  local web="$ROOT/apps/web"
  # BEFORE ANY BUCKET RUNS: does this file's bucket list still cover check:all? The buckets are hand-written
  # and nothing compared them with the chain, so a lane could run "fifty static register gates" and never
  # touch the rendered sweeps that live in check:all. The comparison is both directions and prints the
  # difference lists; a gate this harness does not run is pinned by name and the list may only fall.
  run "js: the buckets cover check:all" bash -c "cd '$ROOT' && node tools/design-rules/check-preflight-buckets.mjs"
  run "js: format:check" bash -c "cd '$web' && pnpm run format:check"
  run "js: lint" bash -c "cd '$web' && pnpm run lint"
  run "js: typecheck" bash -c "cd '$web' && pnpm run typecheck"
  run "js: check:i18n" bash -c "cd '$web' && pnpm run check:i18n"
  run "PRE-LAND (local, twelve design gates)" bash -c "cd '$web' && for gate in check:design check:colour check:direction check:states check:format check:numeral-system check:money check:tokens check:tables check:fields check:leading check:contrast; do echo \"-- \$gate\"; pnpm run \"\$gate\" || exit 1; done"
  run "PRE-LAND (local, fifty static gates - NOT the whole register)" bash -c "cd '$web' && for gate in check:announced-errors check:arabic-register check:api-contract check:api-types check:arabic-units check:bidi-isolation check:build check:calc-spacing check:cause-arms check:conflict-markers check:controls check:date-inputs check:dateformat check:dynamic-keys check:error-chrome check:escapes check:focus check:frames-provenance check:gate-subjects check:harness-parses check:hidden-facts check:hidden-overlay check:jsx-comment-text check:manifest check:migration-immutability check:migration-versions check:models-match-migrations check:option-labels check:perm-coverage check:permission-strings check:permissions-source check:populations check:probe-files check:primitives check:printed-equals-compared check:register check:rehearsal-key check:route-coverage check:state-copy-literals check:state-pages check:state-params check:statecolour check:statehierarchy check:states-queue check:stateshape check:theme-tokens check:three-states check:title-facts check:token-params check:use-before-define check:fixture-money check:license-status-copy check:migration-count check:error-subjects check:small-type-content check:compliance-adapters check:null-on-error check:numeric-isolation check:ratchet-hygiene check:holdout check:test-sessions check:page-coverage check:cli-output-reach check:no-explicit-any check:skills; do echo \"-- \$gate\"; pnpm run \"\$gate\" || exit 1; done"
  run "js: vitest" bash -c "cd '$web' && npx vitest run --reporter=dot"
}

# PHASES, BECAUSE THE SHELL THAT RUNS THESE HAS A TWO-MINUTE CEILING. --js runs the whole
# JS half and is the way to run it on a machine without that ceiling; --phase runs one
# step so the same script can be driven to the end in a few calls instead of a remembered
# subset. The ceiling is why the suite runner chunks too, and it is the same reason a
# single unbroken pass cannot be had here.
phase() {
  local web="$ROOT/apps/web"
  case "$1" in
    format)    run "js: format:check" bash -c "cd '$web' && pnpm run format:check" ;;
    lint)      run "js: lint" bash -c "cd '$web' && pnpm run lint" ;;
    typecheck) run "js: typecheck" bash -c "cd '$web' && pnpm run typecheck" ;;
    i18n)      run "js: check:i18n" bash -c "cd '$web' && pnpm run check:i18n" ;;
    design)    run "js: twelve design gates" bash -c "cd '$web' && for gate in check:design check:colour check:direction check:states check:format check:numeral-system check:money check:tokens check:tables check:fields check:leading check:contrast; do echo \"-- \$gate\"; pnpm run \"\$gate\" || bad=\"\$bad \$gate\"; done; [ -z \"\${bad:-}\" ] || { echo \"FAILED GATES:\$bad\"; exit 1; }" ;;
    static)    run "js: fifty static register gates" bash -c "cd '$web' && for gate in check:announced-errors check:api-contract check:api-types check:arabic-units check:bidi-isolation check:build check:calc-spacing check:cause-arms check:conflict-markers check:controls check:date-inputs check:dateformat check:dynamic-keys check:error-chrome check:escapes check:focus check:frames-provenance check:gate-subjects check:harness-parses check:hidden-facts check:hidden-overlay check:jsx-comment-text check:manifest check:migration-immutability check:migration-versions check:models-match-migrations check:option-labels check:perm-coverage check:permission-strings check:permissions-source check:populations check:probe-files check:primitives check:printed-equals-compared check:register check:rehearsal-key check:route-coverage check:state-copy-literals check:state-pages check:state-params check:statecolour check:statehierarchy check:states-queue check:stateshape check:theme-tokens check:three-states check:title-facts check:token-params check:use-before-define check:fixture-money check:license-status-copy check:migration-count check:error-subjects check:small-type-content check:compliance-adapters check:null-on-error check:numeric-isolation check:ratchet-hygiene check:holdout check:test-sessions check:page-coverage check:cli-output-reach check:no-explicit-any check:skills; do echo \"-- \$gate\"; pnpm run \"\$gate\" || bad=\"\$bad \$gate\"; done; [ -z \"\${bad:-}\" ] || { echo \"FAILED GATES:\$bad\"; exit 1; }" ;;
    vitest)    run "js: vitest" bash -c "cd '$web' && npx vitest run --reporter=dot" ;;
    *) echo "unknown phase: $1 (format lint typecheck i18n design static vitest)"; exit 2 ;;
  esac
}

case "$MODE" in
  --api) api_side ;;
  --js)  js_side ;;
  --phase) phase "${2:?usage: --phase format|lint|typecheck|i18n|design|static|vitest}" ;;
  *)     api_side; js_side ;;
esac

echo ""
if [ ${#failed[@]} -gt 0 ]; then
  echo "PRE-LAND FAILED (${#failed[@]}): ${failed[*]}"
  echo "This is where the job would fail, in the job's order. Fix these before landing."
  exit 1
fi
echo "PRE-LAND OK: every step this script covers passed, in the job's order."
