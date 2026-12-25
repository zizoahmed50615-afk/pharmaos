#!/usr/bin/env node
/**
 * IS THIS TREE GATED? THE REGISTER'S QUESTION, AND IT IS STRICTER THAN THE SUITE'S.
 *
 * The API gate is a 34-minute container run. On 25 Dec 2026 its last completed verdict named a commit
 * from two days earlier while two real defects sat in the tree, and the register counted the gate as
 * running. A tree whose last completed verdict is on another commit is not a gated tree.
 *
 * The certificate is produced by a run that happens AFTER the commit exists, so "the certified sha is
 * HEAD" is false by construction at land time on every commit. That is why this claim lives here and
 * not in a test that would have to skip: the register is where "this tree is gated" is asserted, and a
 * row that is red for 34 minutes after a push is red and true. The suite asserts the other question -
 * a verdict within 24 hours on an ancestor - and that one can fail for the reason that actually
 * happened this week.
 *
 * The verdict comes from apps/api/scripts/gate_last_green.py: one implementation, two readers.
 */
import { spawnSync } from 'node:child_process';
import { dirname, resolve, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, '..', '..');

const run = spawnSync(
  process.env.PYTHON || 'python3',
  [join(REPO, 'apps', 'api', 'scripts', 'gate_last_green.py')],
  { cwd: REPO, encoding: 'utf8', timeout: 60000 },
);

if (run.error || run.status === null) {
  console.log(
    `FAIL  the API gate's verdict could not be read (${run.error?.message || 'the check did not run'}); a gate nobody can ask is not a passing gate`,
  );
  process.exit(1);
}

const said = (run.stdout || '').trim();

// NOT RUN IS A STATE, NOT A PASS. The verdict comes from a child process, and a child that prints
// nothing is either a missing package, a path that moved, or a script that returned without saying
// anything - and all three would otherwise read as `PASS` with an empty sentence beside it, which is
// the exact shape of a check that certifies nothing. The register's gate-subjects rule asks for this
// branch by name; this is it.
if (said === '') {
  console.log(
    "NOT RUN  the API gate's verdict script printed nothing (exit " +
      `${run.status}); an empty report is not a verdict, and this tree's gate state is unknown`,
  );
  process.exit(1);
}

console.log(
  `${run.status === 0 ? 'PASS' : 'FAIL'}  ${said.replace(/^(GREEN|RED|CARRIED)\s+/, '')}`,
);
process.exit(run.status === 0 ? 0 : 1);
