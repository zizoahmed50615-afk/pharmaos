#!/usr/bin/env bash
# After applying a multi-file patch, prove a NAMED SYMBOL FROM EACH FILE actually landed.
#
# WHY. On 22 December a lane reported that its IAM patch carries fifteen model declarations and
# proved it on a clean worktree; the tree here did not have them, and the schema-versus-model check
# was red. The cause was not a dropped hunk - the patch had never been applied at all - but the
# lesson holds either way, and it is the shape this programme keeps finding: an exit code that says
# success while the thing it claims to have done did not happen. `git apply` refuses a whole file,
# but `git apply --3way`, a per-file apply, or a patch applied to a tree where the target has moved
# can leave a hunk behind and still exit 0.
#
# USAGE
#   tools/preflight/verify-patch-landed.sh <patch> [<patch> ...]
#
# For every file the patch touches, it takes the first ADDED line that defines a name (a `def`, a
# `class`, a `const`, a column assignment, a `CREATE TABLE`, an `ADD COLUMN`) and greps the file on
# disk for that name. Missing names are printed and the script exits 1.
#
# A file the patch only deletes is skipped, and a file whose added lines define nothing greppable is
# reported as UNCHECKED rather than as passing - a check that cannot check is not a check that passed.
#
# ITS THREE LIMITS, WRITTEN HERE SO ITS OUTPUT IS NOT READ AS MORE THAN IT IS:
#
#   1. "landed" MEANS THE NAME IS IN THE FILE, NOT THAT THE HUNK APPLIED. A file that already carried
#      the name in an older version reads as landed even if this patch's version of it did not apply.
#      The output says "landed" for that reason and never "verified". Where the difference matters,
#      diff the file against the patch.
#   2. UNCHECKED IS UNKNOWN, NOT FINE. The temptation is to read it as "not MISSING, therefore ok". It
#      is a file this script could not form an opinion about, and it stays loud on the last line for
#      exactly that reason.
#   3. THIS PROVES WHAT A PATCH CARRIES, NOT WHAT IT SHOULD HAVE CARRIED. A patch that silently omits a
#      file is invisible here, and that happened on 22 December: an edit anchored on a one-line form of
#      a multi-line entry matched nothing, so the analytics nav entry was never added - while this
#      script correctly reported every file the patch DID touch. The only thing that catches an
#      omission is a test asserting the end state rather than the change, and in that case the nav test
#      was it.
#
# USE IT ON EVERY PATCH APPLICATION and put its output in the commit message for the phase commits, so
# the record that a patch actually landed lives in git history rather than in a report nobody reopens.
set -uo pipefail

if [ $# -lt 1 ]; then
  echo "usage: $0 <patch> [<patch> ...]" >&2
  exit 2
fi

missing=0
unchecked=0

for patch in "$@"; do
  [ -f "$patch" ] || { echo "no such patch: $patch" >&2; exit 2; }
  current=""
  declare -A added
  while IFS= read -r line; do
    case "$line" in
      "+++ b/"*) current="${line#+++ b/}" ;;
      "+++ /dev/null"*) current="" ;;
      "+"*)
        [ -z "$current" ] && continue
        added["$current"]+="$line"$'\n'
        ;;
    esac
  done < "$patch"

  for file in "${!added[@]}"; do
    [ -f "$file" ] || { echo "MISSING FILE  $file (the patch touches it and it is not on disk)"; missing=$((missing+1)); continue; }
    sym=$(printf '%s' "${added[$file]}" | grep -oE '(def|class|async def) [A-Za-z_][A-Za-z0-9_]*|^\+ *[a-z_][a-z0-9_]*: |CREATE TABLE[^(]*|ADD COLUMN IF NOT EXISTS [a-z_]+' | head -1 | sed -E 's/^(def|class|async def) //; s/: $//; s/^\+ *//; s/CREATE TABLE( IF NOT EXISTS)? //; s/ADD COLUMN IF NOT EXISTS //')
    if [ -z "$sym" ]; then
      echo "UNCHECKED     $file (no greppable name in the added lines)"
      unchecked=$((unchecked+1))
      continue
    fi
    if grep -q -- "$sym" "$file"; then
      echo "landed        $file  ($sym)"
    else
      echo "NOT LANDED    $file  (expected to contain: $sym)"
      missing=$((missing+1))
    fi
  done
done

echo ""
if [ "$missing" -gt 0 ]; then
  echo "PATCH LANDING FAILED: $missing file(s) did not receive what the patch adds ($unchecked unchecked)."
  echo "Re-apply properly before running anything that trusts this tree."
  exit 1
fi
echo "PATCH LANDING OK: every checked file carries the name its patch adds ($unchecked unchecked)."
