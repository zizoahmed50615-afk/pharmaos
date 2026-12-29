# Handing a change over as a patch

Written on 18 December 2026, after one evening in which three patches collided on migration
numbers and four patch artefacts reached the tree.

## The one rule that is not obvious

**A patch that adds a migration does not choose the migration's number.** Leave the prefix as a
placeholder and let the person applying it assign the next free one, exactly as they assign the
commit. A number that must be unique across concurrent work cannot be chosen by the person who
cannot see the tree it will land in: three migrations collided in one evening (`20261218000100`,
`20261218000300`, `20261218000400`), each from a patch cut against a tree that did not have the
other, and each would have applied in filename order on some machine.

## What the person applying it owes the sender

- the sha256 of the file they received, computed themselves rather than taken from the message;
- the file count in the patch against the file count in the claim;
- the dry-run output, whole, so a fuzz or an offset is visible and not summarised away;
- the hunk and the line number for anything that does not apply, and no hand-placement of a hunk
  whose context did not match;
- a check for `.orig` and `.rej` before committing: `patch` leaves them silently, and `git add -A`
  commits them. The API gate refuses a tree carrying either.

## What the sender owes the person applying it

- `diff -ruN` output applies with `patch -p1` at the repository root; `git apply` refuses it;
- no `# noqa`, no config widening, no assertion weakened to make a red go away;
- the base it was cut against, named by commit, and whether that base is the tip it will land on.

## Two things that are not patches

A generated file is not a claim the sender can make for the tree it lands in: regenerate it there,
in the same commit that changes what it describes. And a red that a patch did not cause - a
database two migrations behind, a sandbox restart that took Postgres with it - is not a finding;
check what measured it before you report what it measured.
