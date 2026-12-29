#!/usr/bin/env bash
# THE PUSH GUARD: a push must not silently discard a CI verdict it leaves behind.
#
# Why this exists. On 28 Dec 2026 a push was made while CI was measuring the tip, and the run for the
# commit in between came back CANCELLED - the verdict was never produced and never will be. The same
# evening, one push queued behind a running API gate instead, because the two workflows have different
# concurrency groups: the API gate queues, CI cancels. A sentence like "do not push while CI is
# measuring" survives until the next urgent fix, which is why this is a script and not a habit.
#
# WHAT IT REFUSES: a push where some in-flight CI run is measuring a commit this push would LEAVE
# BEHIND - a commit that is not an ancestor of what is being pushed. That verdict is about to be
# destroyed, and destroying it silently is the defect.
#
# WHAT IT ALLOWS, and says so out loud: a push whose history CONTAINS the measured commit. The verdict
# still applies to that code, because the commit is under the tip being pushed. The line printed says
# which run is contained, so nobody has to guess which of the two cases they are in - AND it says that
# this allowance is spent once the push lands: the new tip owes its own verdict, and the next push is
# refused while that run is in flight. Without that second sentence "contained is fine" reads as a
# standing permission, which is the shape of every rule that gets leaned on until it breaks.
#
# HOW IT SEES, and why there are three ways. gh is not installed on the box the push is made from;
# the push token and curl are. On 28 Dec 2026 the guard printed NOT MEASURED on every push made from
# that box, because its only eye was the one tool that is missing - so the single moment it is needed
# was the moment it could not see, and it resolved that by allowing the action. It now reads the run
# list over the REST API with the push token when gh is absent.
#
# WHAT IT DOES WHEN IT STILL CANNOT SEE: it says so in a banner that cannot be mistaken for a pass,
# names the question that went unanswered, and exits 3 - a code that is neither "allowed" nor
# "refused". Refusing outright would block every push on a box with no network, and a guard that
# blocks everything gets commented out; exiting 0, which is what it used to do, is a guard that
# reports rather than guards. 3 is the honest third answer: this push was not checked.
#
# Usage: tools/preflight/push-guard.sh [--branch <name>] [--head <sha>]
#   --head is what the push WOULD make the tip; it defaults to HEAD.
#   PHARMAOS_RUNS_JSON=<file> feeds a run list instead of calling GitHub, for proving both arms.
#   PHARMAOS_GH_TOKEN_FILE=<file> names the token to read GitHub with (defaults to the push token).
# Exit: 0 the push is allowed (with the reason printed); 1 the push would discard a verdict;
#       3 NOT MEASURED - the run list could not be read, so this push is going out UNGUARDED.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BRANCH="feat/enterprise-transformation"
HEAD_SHA="$(git -C "$ROOT" rev-parse HEAD)"
while [ $# -gt 0 ]; do
  case "$1" in
    --branch) BRANCH="${2:-$BRANCH}"; shift 2 ;;
    --head) HEAD_SHA="${2:-$HEAD_SHA}"; shift 2 ;;
    *) shift ;;
  esac
done

runs_json=""
if [ -n "${PHARMAOS_RUNS_JSON:-}" ]; then
  runs_json="$(cat "$PHARMAOS_RUNS_JSON")"
# THE TOKEN IS TRIED BEFORE gh, because gh on this box is INSTALLED AND NOT LOGGED IN: it exits
# without a list, and "gh is present" therefore proves nothing about whether GitHub can be read. On
# 28 Dec 2026 that combination is what produced NOT MEASURED while a working token sat in the vault.
elif [ -r "${PHARMAOS_GH_TOKEN_FILE:-/home/sandbox/.vault/github-pharmaos-push-token-d6e901/password}" ] \
     && command -v curl >/dev/null 2>&1; then
  # NO gh: READ THE SAME LIST OVER THE REST API. The statuses are the same five, filtered here for
  # the same reason - one place where an OR is an OR.
  token_file="${PHARMAOS_GH_TOKEN_FILE:-/home/sandbox/.vault/github-pharmaos-push-token-d6e901/password}"
  runs_json="$(curl -sS --max-time 20 \
    -H "Authorization: Bearer $(cat "$token_file")" \
    -H 'Accept: application/vnd.github+json' \
    "https://api.github.com/repos/zizoahmed50615-afk/pharmaos/actions/runs?branch=${BRANCH}&per_page=40" \
    2>/dev/null \
    | jq -c '[.workflow_runs[]? | select(.status == "in_progress" or .status == "pending" or .status == "waiting" or .status == "queued") | {databaseId: .id, name: .name, status: .status, headSha: .head_sha}]' \
    2>/dev/null)" || runs_json=""
elif command -v gh >/dev/null 2>&1; then
  # THE FILTER IS IN jq, NOT IN gh. gh's --status takes ONE value: passing it three times keeps the
  # last and drops the rest, so a guard asking for in_progress+pending+waiting got an empty list and
  # reported "nothing in flight" about a CI run that was in fact running. Measured 28 Dec 2026. The
  # branch filter is gh's; the status filter is ours, where an OR is an OR.
  runs_json="$(gh run list --repo zizoahmed50615-afk/pharmaos --branch "$BRANCH" --limit 30 \
    --json databaseId,name,status,headSha 2>/dev/null \
    | jq -c '[.[] | select(.status == "in_progress" or .status == "pending" or .status == "waiting" or .status == "queued")]' \
    2>/dev/null)" || runs_json=""
fi

# THE THIRD ANSWER. Not allowed, not refused: unchecked. It names the question that went unanswered,
# so nobody reads this as a verdict, and it exits 3 so a caller cannot mistake it for a pass.
if [ -z "$runs_json" ]; then
  echo "PUSH GUARD: NOT MEASURED - THIS PUSH IS PROCEEDING UNGUARDED."
  echo "  The question that was not answered: is a CI run in flight on ${BRANCH}, and if so on which commit?"
  echo "  Why: no run list came back - PHARMAOS_RUNS_JSON unset, gh absent, and the REST call with"
  echo "  ${PHARMAOS_GH_TOKEN_FILE:-the push token} returned nothing (no token, no network, or a bad response)."
  echo "  What that means: a push that would discard a verdict it leaves behind would go through unnoticed."
  echo "  Exit 3. This is not a pass and it is not a refusal - nothing about the queue was checked."
  exit 3
fi

# BOTH WORKFLOWS ARE WATCHED NOW, and each is judged by what a push would actually do to it: CI
# cancels an in-flight run, so a CI run on a commit this push leaves behind is a verdict about to be
# destroyed; design queues (cancel-in-progress false), so the same run survives and only gets said out
# loud. The API gate queues too and is not checked.
# THREE OUTCOMES, and the middle one is the one that cannot degenerate.
#
#   in flight on THIS TIP      -> refused. The tip owes a verdict; superseding it before it lands is
#                                 the same as discarding it, one step at a time. This is what turns
#                                 "contained is fine" into "contained is fine once, then you wait".
#   in flight on an ANCESTOR   -> allowed, once: the new tip's own run re-establishes the verdict for
#                                 the same code, and blocking it would make every push wait a full CI
#                                 pass to buy nothing.
#   in flight on a NON-ANCESTOR -> refused: that verdict is destroyed and nothing re-establishes it.
refused=""
contained=""
owed=""
queued=""
while IFS=$'\t' read -r run_id run_name run_sha; do
  [ -n "$run_id" ] || continue
  case "$run_name" in
    CI*) workflow=ci ;;
    Design*) workflow=design ;;
    *) continue ;;
  esac
  if [ "$run_sha" = "$HEAD_SHA" ]; then
    owed="${owed}${owed:+; }${run_name} ${run_id} on the tip itself (${run_sha:0:8})"
  elif git -C "$ROOT" merge-base --is-ancestor "$run_sha" "$HEAD_SHA" 2>/dev/null; then
    contained="${contained}${contained:+; }${run_name} ${run_id} on ${run_sha:0:8} is contained in this push"
  elif [ "$workflow" = design ]; then
    # A DESIGN RUN IS NO LONGER DESTROYED BY A PUSH. design-gates carries cancel-in-progress false, so a
    # run on a commit this push leaves behind QUEUES and finishes, and its verdict survives. Refusing
    # here would block the push to save evidence that is not at risk - and a refusal that protects
    # nothing is the same instrument failure as an allow that checks nothing. It is said out loud
    # instead, so nobody has to know that from memory.
    queued="${queued}${queued:+; }${run_name} ${run_id} on ${run_sha:0:8} is NOT in this push's history and will QUEUE rather than be cancelled - its verdict survives"
  else
    refused="${refused}${refused:+; }${run_name} ${run_id} on ${run_sha:0:8} is NOT in this push's history"
  fi
done < <(printf '%s' "$runs_json" | jq -r '.[] | [.databaseId, .name, .headSha] | @tsv')

if [ -n "$queued" ]; then
  echo "PUSH GUARD: note - a design run this push leaves behind is not at risk:"
  echo "  $queued"
fi

if [ -n "$refused" ]; then
  echo "PUSH GUARD: REFUSED - this push would discard a CI verdict it leaves behind:"
  echo "  $refused"
  echo "  Push a commit that contains the measured one, or wait for that run to finish."
  exit 1
fi
if [ -n "$owed" ]; then
  echo "PUSH GUARD: REFUSED - this tip owes a verdict and the run is still in flight:"
  echo "  $owed"
  echo "  Wait for it. A contained push is allowed once; the tip it produces has to be allowed to finish."
  exit 1
fi
if [ -n "$contained" ]; then
  echo "PUSH GUARD: allowed - the in-flight run is on a commit this push CONTAINS:"
  echo "  $contained"
  # THE ALLOWANCE IS SPENT BY THE PUSH THAT USES IT. The tip this push produces has no verdict of its
  # own until CI measures it, and the branch above refuses any push made while that run is in flight.
  echo "  This tip now owes a verdict - do not push again until it lands."
  exit 0
fi
echo "PUSH GUARD: allowed - no CI run is in flight on ${BRANCH}."
exit 0
