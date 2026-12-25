# The cheap gate set, and why it is a step rather than a habit

Every gate below runs in under a minute. Together they take about fifteen seconds on this tree. Every red
that reached the remote branch on the night of 25–26 December 2026 would have been caught by one of them,
before the push, for the cost of one command.

What went wrong, recorded because the fix is only obvious after it: four pushes in twenty minutes, each
carrying one fix for one gate — an em dash in Arabic copy, five colloquial strings in a formal block, a
missing `perm.*` string for `sales.credit`, a stale `three-states` ratchet row. Each push started a full
measurement of the tree, and each one cancelled the runs the push before it had started. The gates were
right every time; the sequence was wrong.

## The set

```
tools/preflight/pre-push.sh          # runs all of it, PHARMAOS_PYTHON=<3.12 interpreter with the API installed>
```

which is:

| gate                                | what it catches                                                            | where      |
| ----------------------------------- | -------------------------------------------------------------------------- | ---------- |
| `npx tsc --noEmit -p tsconfig.json` | a prop or a field that does not exist                                      | `apps/web` |
| `npm run check:i18n`                | a key in one dictionary and not the other, a dash where copy wants a comma | `apps/web` |
| `npm run check:copy-register`       | colloquial and formal Arabic in one block, an instruction given twice      | `apps/web` |
| `npm run check:perm-coverage`       | a permission code a role can be granted with no word for it                | `apps/web` |
| `npm run check:permission-strings`  | the same, read from the seed rather than the catalogue                     | `apps/web` |
| `npm run check:three-states`        | a query binding that renders its failure as the empty case                 | `apps/web` |
| `npm run check:manifest`            | a gate that is declared and never runs                                     | `apps/web` |
| `npm run check:api-contract`        | the committed harness contract drifting from the API's declared shapes     | `apps/web` |
| `python -m black --check src tests` | an API file the pinned formatter would rewrite                             | `apps/api` |

`check:api-contract` needs a Python that can import the API app (3.12 with the package installed); the script
takes it from `PHARMAOS_PYTHON` and says NOT RUN, not PASS, when it cannot find one.

## The rule

A push is a measurement of the whole tree. It is not a way to find the next thing to fix. Fix everything the
set reports in **one** commit, then push once.

`tools/preflight/land.sh` runs the set as its step 8 of 9, so the lander cannot push a tree this set would
reject. `SKIP_CHEAP_GATES=1` exists only for a message-only amend.

## For a lane that cannot run the gates

A branch that cannot run these cannot report itself ready. On 26 Dec the POS customer branch arrived with
seven typecheck errors and four gate reds — an em dash, five register breaks, a missing permission string and
a stale ratchet row — against tests that were green. The five commands that would have caught all of it are
the first five rows above.
