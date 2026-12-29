# gate-verdicts — where a gate's certificate lives, and why it is not in this tree

Nothing in this directory is written by a person. It holds one file, this one, and the certificates
themselves live on two refs, each keyed by the commit it measures:

| ref               | written by                                                                             | what it holds                                                                                                                                                                       |
| ----------------- | -------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `api-gate-record` | the API gate run (`gate-image.yml`, through `apps/api/scripts/record_gate_verdict.py`) | `gate-verdicts/<sha>.green.txt` for a full green sweep, `gate-verdicts/<sha>.txt` for a completed verdict of any colour, and `gate-claims/<sha>.claim.txt` while a run is in flight |
| `release-record`  | the release record run (`release-record.yml`)                                          | `gate-verdicts/release-<sha>.md` — the five design-register rows with the exit code of each row's own command, and the workflows that sha had when the file was written             |

## Why the record is on a ref and not committed to the branch

A certificate is a claim about a commit. A record commit that lands on top of the commit it certifies
moves the tip away from the tree the record is about, so the next push needs a new sweep, which writes
another record commit, which needs another sweep. That loop was measured on 28 December 2026 and this
is the shape that ends it: the ref is keyed by the sha, so a verdict about a commit is stored beside
the commit and never above it. A reader who greps this tree, finds no certificate and concludes the
gate never ran has found this decision, not a missing verdict:

    git fetch --no-tags origin +refs/heads/api-gate-record:refs/heads/api-gate-record
    git show api-gate-record:gate-verdicts/<sha>.green.txt

`apps/api/scripts/gate_last_green.py` is the reader both the register row (`check:api-gate-fresh`) and
the merge gate in `ci.yml` use. It answers from the ref, never from a copy in the tree, because a copy
in the tree is a copy somebody can edit.

## The rules this directory exists to hold

1. **A certificate is written by the run that measured the tree, and by nothing else.** Both writers
   above refuse anything that is not their own closing line: `record_gate_verdict.py` accepts only
   `api gate: COMPLETE - N of N chunks pass` from a checkout that is the sha it names, and the release
   record is built from each row's exit code and the tail of its own log.
2. **A red verdict is a completed verdict and is recorded as one**, with its colour and its failing
   chunks on their own lines, so a reader in a hurry cannot mistake a fresh red record for a
   certificate. Only a full green sweep writes a `.green.txt`.
3. **A record that a person edited is not evidence.** If a record is wrong, the run that wrote it is
   wrong and the run is what gets fixed. There is no edit to a file in this directory that improves
   what a gate measured.
