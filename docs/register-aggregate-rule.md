# The register's aggregate: what it must fail on, and the plant that proves it does

Written 31 December 2026 by the lane that found the defect. This is a **requirement** for the write
lane, not a description of what the code does today. Where it describes today's code, it names the
line it read.

## The defect it exists to close

On `c3a1108b` (run [52873697336](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52873697336)):

| job | conclusion |
| --- | --- |
| The register, quarter b | success |
| The register, quarter c | **failure** (step 14, `check:register, quarter c, with its progress file`) |
| The register, quarter d | **failure** (step 14, same step, quarter d) |
| The register's aggregates, do the four quarters union to the declared list | **success** |

A job whose name reads as the register's verdict concluded success while two of the four quarters it
aggregates had failed. The run itself is red, so the *run* is not lying; the *job* is answering a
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

**P1. A synthetic record, in the repository, not in a test's head.** A fixture under
`apps/web/scripts/__fixtures__/register/` with four slices (a, b, c, d) that union cleanly and whose
rows are: 3 PASS, 1 FAIL, 1 NOT RUN, 1 HUNG, 1 ABSTAINED. The union proof must accept it (membership is
clean), and the verdict step must reject it.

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

**P5. The plant's own failure mode is named.** If the fixture files are missing, the plant exits 78
"not measured" and the aggregate inherits that 78. A plant that silently passes when its fixture is
gone is the same defect one level down.

## What this rule is not

- It is not a demand that the aggregate re-run the gates. The quarter jobs measure; the aggregate
  judges what they wrote.
- It is not a claim that the run-level verdict was wrong at `c3a1108b`. The run was red. The defect is
  the gap between a green job and the question its name asks.
- It does not change any quarter's behaviour, and it does not touch the union proof's membership rules,
  which are correct and were tested on 30 December.
