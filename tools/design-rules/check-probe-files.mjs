// A probe file is scratch input for a run that happened once. Nothing reads it, no change needs it, and it is
// not evidence of anything except that a run was made - but it is tracked, so it ships.
//
// WHY IT IS A GATE AND NOT A ONE-OFF DELETION: tools/probe-land.txt reached main on #49. The land chain's own
// step 12 committed it, because a probe ran with its checkout on a lane branch instead of a scratch branch, and
// nothing in the tree objected. That is the shape worth a gate: a run wrote to the repository it was measuring,
// and every check the run then performed was performed on a tree containing its own scratch. A three-word file
// today is a fifty-line log tomorrow, and the failure is silent in both directions - the file passes every
// gate, and the gate that would have caught it does not exist.
//
// THE POPULATION IS THE TRACKED TREE, NOT THE WORKING TREE: an untracked probe file is not shipped, so it is not
// this gate's business; it becomes its business the moment `git add` runs.
//
// Usage: node tools/design-rules/check-probe-files.mjs [--plant]
import { execFileSync } from 'node:child_process';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const plant = process.argv.includes('--plant');

// Probe files are named by the runs that make them: probe-* at any depth, and the probe directories a run may
// leave behind. Kept as one list so a reader can see the whole vocabulary of what this refuses.
// Scratch data, not scripts: tools/probe-initdb.py is a tool that probes a database and is not this gate's
// business. The vocabulary is the extension a run writes its output in.
const PATTERNS = [/(^|\/)probe-[^/]*\.(txt|log|md|csv)$/];

const git = (args) => {
  try {
    return {
      ok: true,
      out: execFileSync('git', args, {
        cwd: REPO_ROOT,
        encoding: 'utf8',
        stdio: ['ignore', 'pipe', 'pipe'],
      }),
    };
  } catch (error) {
    return { ok: false, out: `${String(error.stdout ?? '')}${String(error.stderr ?? '')}` };
  }
};

const listed = git(['ls-files']);
if (!listed.ok) {
  console.log(
    `NOT RUN: git ls-files failed in ${REPO_ROOT}, so this gate has no population to search - ${listed.out.trim()}`,
  );
  process.exit(2);
}

const tracked = listed.out.split('\n').filter(Boolean);
if (tracked.length === 0) {
  console.log(
    'NOT RUN: git ls-files returned 0 tracked files, so this gate searched nothing and its green would cover nothing',
  );
  process.exit(2);
}

const offenders = plant
  ? ['tools/probe-plant.txt', 'apps/api/probe-plant.log']
  : tracked.filter((file) => PATTERNS.some((pattern) => pattern.test(file)));

if (offenders.length > 0) {
  console.log(
    `FAIL check-probe-files: ${offenders.length} probe file(s) are tracked - a run wrote into the repository it was measuring:`,
  );
  for (const file of offenders) console.log(`  - ${file}`);
  console.log('  A probe file is scratch input, nothing reads it, and it ships. Delete it, and keep the run on a scratch branch.');
  process.exit(1);
}

console.log(
  `check-probe-files: ${tracked.length} tracked file(s) searched, no probe file among them${plant ? ' (PLANT)' : ''}`,
);
