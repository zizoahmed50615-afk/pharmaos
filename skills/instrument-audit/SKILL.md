---
name: instrument-audit
description: >-
  Use before trusting a green you did not watch go red, and when writing a gate, a record, a report row
  or a check. Ten questions that find an instrument whose answer is narrower than its question, then
  the repair: the sentence and the exit made one thing, the measured number in the record, a plant, and
  a line saying what the pass does not mean.
---

# Instrument audit

An instrument is anything whose answer someone acts on: a gate, a record, a report row, a check, a
summary sentence. The defect this exists for is one sentence long: its answer is narrower than its
question, and everyone downstream reads the answer.

## Why this exists

31 December 2026 produced seven instances of this class in one night, and the night's most expensive
greens were all of it. A formatter that agreed with itself. A self-test that printed "13/13 checks
passed" whatever ran. An aggregate that counted a row which ran and passed as could-not-be-measured. Two
evidence steps skipped forever by an `if:` naming a step id that does not exist. A record that stored a
row's first line and its duration but not the number it measured. A refusal that printed NOT MEASURED
and exited 78 correctly, fifteen lines above the final `process.exit(0)`. A row marked closed while its
own instrument was red on the tree that ships it. None of these was a lie. Each answered a narrower
question than the one it was trusted to answer.

## The questions

Ask them in this order. Each one is here because that night paid for it.

1. **What question does it answer, and is that the question?** `ruff format` checks ruff's standard; this
   repository's is black, and the two disagree on 153 files.
2. **Does its sentence match its exit?** A refusal that prints NOT MEASURED and then reaches
   `process.exit(0)` is a green to every reader that counts exits. `tools/design-rules/check-gate-manifest.mjs`
   exists for this shape and found it in `apps/web/scripts/check-register.mjs`.
3. **Does it record the number it measured, or only that it ran?** "code 0, 11.2s" with no count is a
   record nobody can audit later, and a count that lives only in an artifact that 401s anonymously and
   expires is not in the record at all.
4. **Does its answer survive a shared world?** `COUNT(*)` over a table other tests write, a `DELETE`
   from a table another suite references, a baseline taken against whatever the database happened to
   hold. Each of those measured the fixture, not the subject.
5. **Does the thing it guards actually stop the thing?** A job coloured red while the publish proceeds.
   A cleanup that runs only when the test passes. An evidence step whose `if:` names a step that does not
   exist, so it never runs. `if: always()` where the step has to survive a red.
6. **Does it have a population, and does an empty population pass?** No subject is exit 2, not a pass.
   `check-skills.mjs` refuses on zero SKILL.md files for this reason.
7. **Is its sentence derived or typed?** A hardcoded "13/13", a hand-written count in a guide against the
   tree's own number, an aggregate re-deriving a row's bucket from its code instead of reading the
   declaration. A derived sentence cannot disagree with what ran.
8. **Can a machine read the failure out of its output?** Red names indented so a recorder anchored at
   line start never wrote the verdict, and a one-red sweep that could never publish its own record. A
   setup error printed as `chunk exited 1 with no FAILED line`, which reads as a failing test.
9. **When it passes, what does the pass not mean?** `docs/BASELINE.md`'s "what a green job does not
   mean" is the model: six examples, written down in the file that makes the claim.
10. **Does its own record agree with its own notes?** A row closed while its instrument is red, a claim
    ("nothing invoked it") its own evidence contradicts, a summary sentence the notes deny.

## The repair

- Make the sentence and its exit one function, so a scanner cannot see one without the other.
- Put the measured number in the record, not the code and the duration alone.
- Make the population a fact on every run, and refuse at 2 when it is empty.
- Plant a violation inside the instrument's own subject, watch it go red for the right reason, revert,
  watch it go green. Add the plant to `tools/design-rules/plant-audit.json` and the row to
  `tools/design-rules/gates-can-fail.json`.
- Wire it where a lane will meet it: the register (`apps/web/scripts/gate.mjs`), `check:all`, and both
  pre-land buckets. A gate that runs nowhere is a document.
- Write down what the pass does not mean, in the same file, in the same commit.

## What this is not

`skills/claim-review/SKILL.md` verifies another lane's claim that a change works. This audits the
instrument that produced the answer. A true claim from a narrow instrument is the case only this skill
catches; a false claim from a sound instrument is the case only claim-review catches. Running one is not
running the other.

## Where the checks live

`tools/design-rules/check-gate-manifest.mjs` (a verdict printed without its exit, and a gate that runs
nowhere), `tools/design-rules/check-skills.mjs` (an instruction that points at a file which is not
there), `tools/design-rules/plant-audit.json` and `gates-can-fail.json` (which gates have been proved
able to fail), `apps/web/scripts/gate.mjs` (the register every gate is declared in).
