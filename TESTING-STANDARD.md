# The testing standard

Four properties. A test that has all four is worth what it costs; a test that has three is a test
that will one day be green on a defect. Each property below names the mechanism that fails when it
is violated, and where there is no mechanism the line says so and is work rather than a preference.

Written 2026-12-24, from one night of measurements on this tree. Every number in it was produced by
a command, and the command is named.

## 1. A test can fail

**What it means.** The test has been seen red on the defect it exists for. A test nobody has watched
fail is a test whose assertions may be unreachable, inverted, or comparing a value with itself.

**Enforced by, for gates.** `tools/design-rules/plant-audit.json` and
`tools/design-rules/check-gate-manifest.mjs`: every gate row must name the command that plants a
defect and the exit code observed, and the manifest compares the register's command with the audit's.
A row with prose and no command fails.

**Enforced by, for the API suite: nothing.** There is no plant mechanism for a pytest test. 3,063
tests exist and none of them carries a recorded red-on-the-defect proof. This is the largest hole in
this document and it is work: the shape that fits this repository is the one the gates use - the test
names the defect it was written from, and a recorded command shows it failing before the fix.

**Measured.** `grep -c 'def test_\|async def test_'` over `apps/api/tests`: 3,063 tests in 473 files.

### 1.1 The plant convention, written down from what exists

This section is the shape the paragraph above asked for. It is not a proposal: every rule below is
taken from a plant that was run on this tree, and each example names the command's own output.

**A plant proves two things, not one.** It must print every violation it found, and it must leave the
compliant case clean in the same run. A gate that goes red on a planted defect has shown it can fail;
it has not shown that it can pass, and the arm that must *not* fire is the one that produces false
alarms. `check:probe-files` is the recorded template: with a file planted it exits 1 and names
`tools/probe-real-plant.txt` in "1 probe file(s) are tracked"; with that file removed the same command
prints "3121 tracked file(s) searched, no probe file among them" and exits 0. Both arms, in the
plant-audit entry, in one sentence.

**A `--plant` flag is the mechanism, and its output is the evidence.** A gate that can plant itself
takes `--plant`, fabricates the defect inside its own subject, and prints the same finding it would
print on a real one. That is what makes the proof reproducible by anyone with the repository rather
than by whoever edited a file that night. The rule for the output: the plant names the fabricated
subject and the finding, and the gate's ordinary run over the untouched tree stays clean.

The clearest both-arms example in the tree is `check:text-encoding`, and it is on
`origin/fix/text-encoding-guard` (commit d8b176c, 1 Jan 2027) rather than on main, because the sweep it belongs
to is a branch. Its `--plant` runs two fabricated sources and prints "plant: three violations found (3), the
compliant source is clean (0)", and the binary open is deliberately not one of the three: that is the arm that
must not fire, proved in the same run. A gate cited from a branch is cited with its branch, which is the rule this
document learned the hard way at 10:12 on 1 Jan 2027, when a report named this gate as if it were in the tree.

**Where a gate cannot plant itself, the proof is a deletion, and the deletion is shown.** Some gates
guard a line rather than a subject. For those the proof is: remove the line, run the gate, show the
failure naming what is now unguarded, restore the line, run it again. Two from this tree, both run on
1 Jan 2027:

- `apps/api/scripts/check-suite-population.py` asserts that `gate-api.sh` still compares the tree
  against its own plan. Replacing that comparison line in `gate-api.sh` produced "FAIL:
  apps/api/scripts/gate-api.sh no longer contains the comparison itself ('comm -23 ...')", exit 1;
  restoring the file returned the OK line. The plant is the deletion, and the restore is in the same
  message.
- The lint-debt drift gate prints both sides of its own difference rather than a verdict: with one
  file planted carrying two findings it exited 1 with "first difference at line 1: committed: ... 720
  findings in 96 files ... 407 findings in 20 files ... / measured: ... 722 findings in 97 files ...
  409 findings in 21 files ...". A reader sees the number that moved, not only that something did.

**A plant restores the tree, and the restore is shown.** Every plant above ends with the command that
puts the tree back and its output. A plant whose restore is assumed is a plant that leaves a defect
behind when it is interrupted, which is the failure the `probe-land.txt` incident in `check:probe-files`
is about: a probe run's own step committed its scratch file to main.

**The audit entry is a claim until it is run.** `tools/design-rules/plant-audit.json` counts an entry
as proven when its `plant` field is a non-empty string, whatever the string says, and
`check-gate-manifest.mjs` says so in its own header. That is the honest limit of the register: it
proves the entry exists and names a command, not that the command was run today.

**Where the gaps are, named rather than implied.** Measured on this tree on 1 Jan 2027:
`tools/design-rules/plant-audit.json` holds 142 entries, 139 of them gate rows with a plant string and
three metadata keys; of the 71 `check-*.mjs` scripts in `tools/design-rules`, **27** accept a
`--plant` flag and **44** carry only a prose recipe a person runs by hand. Those 44 are the gap this
section leaves open, and the next plant should convert one of them.

| what | has a mechanism | does not |
| --- | --- | --- |
| design-rule gates | 139 of 139 rows carry a plant string; 27 scripts plant themselves with `--plant` | 44 scripts carry a hand-run recipe only |
| the lint-debt document | `apps/api/scripts/lint_debt_report.py --check`, in the "Python lint ratchet" job, proven with a planted finding | nothing: the document is generated and compared |
| the suite population | `check-suite-population.py`, proven by deleting the comparison in `gate-api.sh` | it does not prove a machine runs the files; that is `gate-api.sh`'s own tree-vs-plan comparison, which it asserts |
| the API lint pass | `apps/api/scripts/lint-api.sh` step 3, proven by a planted file that black reformats: "lint-api: FAILED - 1 step(s): - 3/4 black --check src tests" | step 4 is scoped to the files a branch touches, so a whole-tree ruff-format drift is measured but not gated |
| pytest tests in `apps/api/tests` | nothing | 3,063 tests with no recorded red-on-the-defect proof |

## 2. It fails for one named reason

**What it means.** The failure message names the subject and the value, so a red run tells a reader
what broke without opening the test. "assert 0 >= 1" is not a reason; "test_oversell_variance_lines.py
5 > 4" is.

**Enforced by.** Nothing automatic. The examples that do this well in this tree - the response-key
audit, the route budget, the no-naive-today backlog - print the offending rows. The rest do not.

**Measured, 2026-12-24, by an AST walk over `apps/api/tests`:** 11,252 `assert` statements, 8,612 of
them with no message at all. 1,919 of those compare a count - `len(...)`, `.count`, or a number - and
cannot name the rows they counted. The heaviest: `test_catalog_io.py` 79, `test_alerts_m6.py` 45,
`test_license_gate_m2.py` 35, `test_notifications_m7.py` 29, `test_reports_m5.py` 26.

**Work.** A ratchet, in the shape the ruff and type gates already use: record the count per file, fail
when a file rises, and let it only fall. 1,919 is not a rewrite; it is a number that goes down one
commit at a time. The first slice is the tests that already print their rows - make them the pattern -
and the count assertion that names nothing is the one to rewrite first.

## 3. It does not skip

**What it means.** A test whose precondition is missing reports NOT RUN and is counted as such. A
skip that nobody counts is a green.

**Enforced by, for the suite.** `tools/test-local.ps1` prints `ran / passed / failed / not run`, and
exit code 78 from a step is its own outcome, never a pass. Added 2026-12-24 after a Windows run in
which six steps ran and the log could not say what never ran.

**Enforced by, inside pytest: nothing.** pytest's own skip machinery is a pass with a line in the
summary. `-ra` prints the skip reasons, and nothing counts them, compares them with a baseline, or
fails when one appears. Measured on this tree: 25 `pytest.skip` call sites across the suite, plus the
conditional skips that raise through fixtures.

**Work.** The suite's run should print a skip count next to its four counts, and a skip whose reason
is "the environment does not have X" belongs in the NOT RUN column, not in the passed one. A skip that
says "this interpreter parses PEP 695 syntax" is a legitimate exclusion and should be a named,
counted exclusion rather than an anonymous skip.

## 4. It does not depend on order, clock or machine

**What it means.** The test gives the same verdict on any host, at any hour, in any order.

**Clock: enforced.** `apps/api/tests/test_no_naive_today.py` fails when a test computes the host's
today instead of the pharmacy's day, against a recorded backlog. It found three files over their
number on 2026-12-24: `test_oversell_variance_lines.py` 5 against 4, `test_prescriptions_search.py`
1 against 0, `test_sale_attempt_api.py` 1 against 0.

**Order and population: partly enforced.** `apps/api/scripts/check-suite-population.py` holds the
manifest writer and the population guard to the same 455 test files, and `tests/suite-manifest.json`
is the membership a chunked run is measured against. Neither says anything about the order tests run
in: nothing randomises the suite, so an order dependence is invisible until it bites.

**Machine: enforced by measurement, not by a gate.** The first Windows run of the suite (2026-12-23,
`fa5be76d`) found the machine dependence that a Linux-only history could not: 7 `FileNotFoundError`
from POSIX paths, 6 codec failures from a default encoding, 2 mode-666 assertions that can only pass
on POSIX, and one guard that shelled out to `/usr/bin/env`. All are fixed in `b78b901f`. What is not
fixed is that nothing prevents the next one: there is no gate that runs the suite on a second
platform and compares verdicts, and the suite itself runs on one runner.

## What this document is for

A reviewer reads a new test against these four lines. The first is the one that matters: if nobody
has watched it fail, the other three describe a test that may be measuring nothing.
