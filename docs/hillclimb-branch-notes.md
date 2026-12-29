# Cashier and reports hill climb: branch notes

## Rebasing this branch

This branch was cut from a line that shares **no history** with the release line:
`git merge-base 042f222 8f08be44` returns nothing, so the two are unrelated roots.
A plain `git rebase 8f08be44` therefore replays every commit of this line and conflicts
on files the work never touched (`.github/workflows`, `DECISIONS.md`, `Dockerfile.gate`).

Replay only this branch's own commits:

```sh
git fetch origin feat/enterprise-transformation
git rebase --onto 8f08be44 042f222 feat/ui-cashier-reports-hillclimb
```

That applies clean. After it: `npx tsc -p apps/web/tsconfig.json --noEmit`, then shoot
`ACCc`, `ACCcPostCloseZero` and `R12` to confirm the tree still renders.

## Measured: the tile row at four widths

Taken from the state assertion on `ACCc`, light theme, one run per width (1440 desktop,
1024 mid, 768 tablet, 390 narrow). Money figures carry the currency suffix, so the
measurement matches a decimal anywhere in a leaf element's text, not an exact string.

| columns | 1440 | 1024 | 768 | 390 | figure |
| --- | --- | --- | --- | --- | --- |
| 6 | 195px | 133px | 193px | 140px | 18px at every width |
| 7 | 299px | 206px | 142px | 140px | (figures not in a single leaf) |

The figure does not shrink as the viewport grows, and the six-across tile is wider at
1440 (195px) than at 1024 (133px). A review claiming six across gives 184px at 1440
against 298px at 1024 does not reproduce on this tree.
