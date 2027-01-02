# The register's aggregate: what it must fail on, and the plant that proves it does

Written 31 December 2026 by the lane that found the defect. This is a **requirement** for the write
lane, not a description of what the code does today. Where it describes today's code, it names the
line it read.

## The defect it exists to close

On `c3a1108b` (run [52873697336](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52873697336)):

| job                                                                        | conclusion                                                                 |
| -------------------------------------------------------------------------- | -------------------------------------------------------------------------- |
| The register, quarter b                                                    | success                                                                    |
| The register, quarter c                                                    | **failure** (step 14, `check:register, quarter c, with its progress file`) |
| The register, quarter d                                                    | **failure** (step 14, same step, quarter d)                                |
| The register's aggregates, do the four quarters union to the declared list | **success**                                                                |

A job whose name reads as the register's verdict concluded success while two of the four quarters it
aggregates had failed. The run itself is red, so the _run_ is not lying; the _job_ is answering a
narrower question than its name asks, and any reader or script that takes a green aggregate as "the
register passed" is reading a green that unions two reds.

Why it happens, read from the code at `main`:

- Each quarter job uploads its progress file with `if: always()` (`design-gates.yml`, "Hand the record
  to the aggregates job"), so **a failed quarter still hands over a record**. That is deliberate and
  right: the record is what makes the failure visible in one place.
- The aggregate downloads `register-*` and runs `node scripts/check-register.mjs --prove-union a b c
d --merge-out <record>` (`design-gates.yml`, "Prove the union, then write the one record").
  `--prove-union` refuses a row in two slices, a declared row in none, and a row that is not declared
  (`apps/web/scripts/check-register.mjs`, the `proveIdx` branch). **It judges the membership of the
  union, not the verdict of any row in it.**
- `check:populations` then runs against the merged record. It asks whether every declared sentence was
  produced, not whether each one passed.
- Nothing in the chain exits non-zero because a row in the merged record says FAIL.

## The requirement

The aggregate job **MUST** be a function of the verdicts in the merged record, not only of their names.
In order of what a reader needs:

1. **MUST fail (exit 1) when any row in the merged record is not PASS.** Every verdict that is not a
   pass counts: `FAIL`, `HUNG`, `NOT RUN`, `ABSTAINED`, `NOT MEASURED`, and any row whose text contains
   a line the register itself treats as a verdict (`check-register.mjs` already has `verdictReason()`
   for exactly this; the aggregate must reuse it rather than re-invent it).
   **Amended 31 December 2026:** a row that exits 69 with a first line beginning NOT APPLICABLE is a
   declared abstention rather than a red, and abstentions are bounded by a declared budget. See
   Amendments 1 and 2 at the end of this file. They are part of the requirement, not exceptions beside
   it.
2. **MUST name the red rows, not just the count.** One line per red row: quarter, gate name, verdict,
   and the first line of what it said, in the same shape the register's own table uses. A count alone
   sends the reader back to four job logs.
3. **MUST fail when a quarter job concluded failure even if its record is absent or unreadable.** The
   aggregate's condition already runs on `needs.register.result != 'skipped'` and `!= 'cancelled'`
   (`design-gates.yml`, `register-aggregates.if`); a `failure` reaches the aggregate, and from there
   "a quarter failed and wrote no record" is a red, never a skip.
4. **MUST end SKIPPED, with both shas named, when the run is superseded**, and never success. The
   existing relevance guard in this job does this; it stays and its sentence stays.
5. **MUST exit 78 (not measured), never 0, when it cannot read its inputs**: zero artifacts, an empty
   `--record`, a missing quarter file. `check:populations` already distinguishes 78 from 1; the
   aggregate must not collapse the two.
6. **MUST state its question in its name.** Either rename the job to what it will now answer, or split
   it: one job that proves the union ("do the four quarters union to the declared list") and one that
   returns the verdict ("every row in the union is PASS"). A job name is a claim about what its colour
   means; today's name is narrower than a reader's reading of it.
7. **MUST print the four quarter conclusions it read**, verbatim from `needs.*.result`, so the
   aggregate's own summary contains the evidence for its colour.
8. **MUST NOT be the only place the verdict exists.** The register's one-sentence job at the end of the
   run already prints the counts; it must also print the number of red rows from the merged record, so
   a reader who opens only the run sees the same fact.

## The plant

A guard nobody has seen fail is a guard nobody knows works. The shape is the one the till gateway
already uses ("Prove the no-capture rule can go red, then hold it over every installer script"):
**prove the rule can go red, then hold it over the real aggregate.**

**P1. A record the test builds, not a copy it keeps.** Four slices (a, b, c, d) that union cleanly,
whose rows are 3 PASS, 1 FAIL, 1 NOT RUN, 1 HUNG and 1 ABSTAINED. The union proof must accept them
(membership is clean), and the verdict step must reject them.

This paragraph used to say "a fixture under `apps/web/scripts/__fixtures__/register/`", and the copy
that lived there was wrong three times: check:probe-files on 1 Jan, check:data-packaging on 2 Jan, and
the count typed into three assertions before that. Each time a step was added to `check:all` and the
stored fixture was not, the self-test failed for a reason that had nothing to do with the rule it
proves - and one of those fixes moved the row count while leaving the contents, which is how the same
failure came back. A stored copy of a population that nothing keeps true is the defect the register
exists to name, so the copy is gone: the four slices are generated from `check:all` on every run.

The names must be real, because the verdict classifies a row partly by whether its gate is declared
measurable in this environment and that declaration is keyed by step name. The union RULE needs no real
names, so it is proved separately, on a list the self-test invents and then perturbs: a row in no slice,
a row in two slices, and a row that is not declared at all must each be refused by name. Adding a step
to `check:all` cannot touch that arm, which is the property the stored fixture lacked.

**P2. Both directions, in one job.** A `--self-test` mode of the aggregate's script that runs the
fixture twice:

- the fixture as above **MUST exit 1** and name exactly the four non-PASS rows;
- a second fixture that is identical but all-PASS **MUST exit 0** and name zero red rows.
  If only the red direction is asserted, a script that always exits 1 passes the plant.

**P3. The mutation check, which is the part that makes the plant worth having.** The self-test runs the
same fixture against a copy of the script with the verdict check removed and **MUST observe exit 0
there**. That is what proves the plant bites the guard rather than the input: if disabling the guard
does not change the plant's answer, the plant is testing the fixture, not the code.

**P4. It runs before the real aggregate, in the same job, on every run**, and costs seconds. A plant
that only runs on `workflow_dispatch` is a plant that is red the day someone needs it.

**P5. The plant's own failure mode is named.** The fixture is generated, so it cannot go missing; what
can go wrong is the environment. If the declaration names fewer than five gates this environment can
measure, the red fixture cannot be built honestly - the extra rows would be counted NOT MEASURABLE HERE
and the plant would be proving the declaration instead of the refusal - so the self-test says so and
exits 1 rather than building a plant that passes for the wrong reason. A plant that silently passes
when its population is gone is the same defect one level down.

## What this rule is not

- It is not a demand that the aggregate re-run the gates. The quarter jobs measure; the aggregate
  judges what they wrote.
- It is not a claim that the run-level verdict was wrong at `c3a1108b`. The run was red. The defect is
  the gap between a green job and the question its name asks.
- It does not change any quarter's behaviour, and it does not touch the union proof's membership rules,
  which are correct and were tested on 30 December.

## Amendments, 31 December 2026

Both were accepted by the owner of the plan in the message that asked for the deviation to be written
down here rather than left in a chat, so the document and the code say the same thing.

### Amendment 1: a 69 is a declared abstention, and a silent one is a red

MUST 1 as first written fails on every row that is not PASS, `ABSTAINED` included. Taken literally that
makes the aggregate red on every run forever: `check:pack-verifier` prints "NOT APPLICABLE no pack
found: ..." on every run with no pack, which is correct behaviour for that gate. A gate that is always
red is a gate everyone learns to ignore, which is the failure mode this rule exists to prevent.

So: exit 69 counts as a declared abstention **only when the row's own first line, trimmed, begins with
NOT APPLICABLE**. A 69 that says nothing is `ABSTAINED, undeclared` and is red like any other
non-verdict, because a gate that abstained without saying so has not given a verdict.

The abstention count is a number in the verdict output on every run, on the job summary line and not only
in a log:

    verdict: 91 row(s) from 4 record(s) - 0 not PASS, 1 declared not applicable, budget 3

so an abstention can never be mistaken for a pass by a reader, and a rising count is noticed by a person
rather than argued about later.

Code: `apps/web/scripts/check-register.mjs`, `rowVerdict()`, `case 69`. Proved both directions in
`--verdict --self-test`: the red fixture carries one declared abstention and it is not called red, and
one undeclared 69 is called red.

### Amendment 2: the abstention budget

Amendment 1 opened a hole and the verifier found it the same night. With all 91 rows set to exit 69 with
a first line beginning "NOT APPLICABLE", the union proof exited 0 and the verdict exited 0, printing
"0 not PASS, 91 declared not applicable". A register in which nothing was measured read exactly as green
as one in which everything passed, and the only difference was a count in a log.

So abstentions are bounded. `ABSTENTION_BUDGET = 3` is declared in the script, printed with every
verdict, and exceeding it is NOT MEASURED, exit 78, with this sentence:

    NOT MEASURED: N abstentions exceeds the declared budget of 3. A register where most rows abstain has
    measured almost nothing, and calling that a pass is how a green stops meaning anything.

Three, because today's only legitimate abstention is `check:pack-verifier`'s single row on a run with no
pack, and three leaves room for two more before somebody has to think about it. Raising the budget is a
decision with a reason written down, not a number to nudge when the register goes red.

The self-test now tries the three cases neither lane tried before: a register where every row abstains
(exit 78), a register one row over the budget (4 abstentions, exit 78), and a record with no rows at all
(exit 78, not "0 row(s), 0 not PASS" and exit 0). A verdict over nothing is not a verdict, and the
verdict must not be right by accident just because the union proof above it refused the empty record
first. The success line of that self-test, on the branch that carries all of this, is
`verdict self-test: 13/13 checks passed`.
### Amendment 3, 1 January 2027: a guard's exemption is a claim, and a directory prefix is the widest claim it can make

Same defect class as the aggregate above, one level down: a green that answers a narrower question than its name.

What happened. tools/guards/secret-scan.py reported 0 findings over the tree and the history. gitleaks 8.30.1, default rules, no allowlist, on the same tree at `869b078`, reported 19 findings in 11 files. The difference is not the tool: the guard's own `secret_assignment` pattern matches all five of the values that matter, and the guard could not see them because `tools/guards/secret-allow.json` exempts `^apps/web/harness/` as a prefix. The five harness role passwords live in that path. The guard whose entire job was to find them reported zero.

The numbers. The allowlist has six entries. Three are directory prefixes, and together they exempt 985 of the 3,108 tracked files (31.7%): `^apps/api/tests/` 601 files, `^apps/web/harness/` 183 files, `^apps/web/src/.*\.test\.tsx?$` 201 files. With the allowlist ignored, the guard's own seven patterns find 16 hits inside those paths today: the five harness passwords, ten fixture-shaped strings in `apps/api/tests/`, and one in `apps/web/src/app/(app)/my-settings/page.render.test.tsx:43`.

The requirement.

1. An exemption names an exact value, or an exact file at an exact commit. A directory prefix is not an exemption: it is a standing permission for files that do not exist yet, and it cannot be reviewed because its contents are not in it.
2. If a directory exemption survives at all, its reason must be checkable by the scan itself, in the way `secret-allow.json` already requires a reason to exist.
3. The staleness rule fails when the reason is satisfied, not only when the file is gone. `^tools/dev/capture-seed\.sh` says "DECIDED 26 Dec: this entry is temporary ... and this line goes when it does". The rig now generates a per-run password and commits none (`tools/dev/capture-seed.sh:38-43`), so the reason is satisfied and the entry is still exempting a whole file. A rule that only notices a deleted file lets a permission outlive its justification indefinitely.
4. A zero is reported with the instrument: the pattern set, the paths covered, and the count of files excluded. The guard has seven patterns (PEM block, PLKEY1, AKIA, gh*, xox*, AIza, and a quoted password/secret/token assignment of 12+ characters); 8 of gitleaks' 19 sit in paths no exemption covers and are invisible to the guard by rule, not by exemption. Narrowing the exemption alone does not make the zero mean what it says.
5. The plant proves the exemption is gone, in every path that was exempted, not only the smallest: a known-bad value committed under `apps/api/tests/`, under `apps/web/harness/`, and in `tools/dev/capture-seed.sh` must each fail the scan, and removing them must return it to zero. A plant only in the harness path would have proved the 183-file exemption while the 601-file one stayed.

### Amendment 4, 1 January 2027: a script that documents an abstention needs a caller that consumes it

Two instances in one night, one shape.

`design-gates.yml:279-285` runs `node tools/design-rules/check-register-fresh.mjs` with no handling of its exit code. That reader documents four answers and four codes (0 PASS, 1 FAIL, 78 NOT MEASURED, and NOT RUN when the ref cannot be read), and the comment three lines above the step states the intent in terms: "it abstains (78) when there is no record for the tip yet". Actions fails a step on any non-zero exit, so the abstention is reported as a red. On run 53072036417 (`d4c1d58`) all four quarter jobs failed at that step - jobs 164346439729, 164346439764, 164346439775, 164346439784 - before pnpm install, so the run measured no row at all; the aggregate then failed at steps 7, 12 and 13 and published no record.

The second instance is `land.sh` step 6: it exits 78 on no database and the chain aborts before steps 7 to 12.

Why the abstention is the normal state here, not an edge. A record for the tip can only exist after the API gate finishes the sweep on that same sha, and that sweep takes about fifty minutes (ea70fed claimed 01:02:23Z, certified 01:52:11Z), while the design run starts within seconds of the push. The question "is the tip certified" is therefore unanswerable for most of the run's life, on every push, with nobody careless anywhere.

The requirement.

1. Any script under `tools/` that documents an abstention exit code either names the caller that consumes it, in the same file, or is not invoked from a bare `run:` step.
2. The consumption is checked, not habitual: for every script that documents an abstention, the gate proves its caller consumes it - the same shape as the gate that catches a gate nothing runs.
3. NOT MEASURED is reported as its own outcome in the run: not a failure, not a pass, and visible as neither.

One more note for the same file, since it is the same question asked of a different instrument: the reader's answer for `d4c1d58` at 02:17Z was, verbatim from a worktree at that commit against the live register-record ref, "NOT MEASURED register-record holds no register/d4c1d58835347c18ca96ad49acf8226a7dfdb6c3.json: the tip d4c1d5883534 (from --tip) has no register record yet." Exit 78. The same for 3e38721.
