#!/usr/bin/env node
// THE LOCAL SET IS THE CI SET, AND NOTHING COMPARED THEM.
//
// `tools/preflight/ci-local.sh` exists so a red is found before a push rather than after a sweep. It is a
// hand-maintained list, and on 2 Jan 2027 it was missing six of the Python lint job's guards: three pushes
// went out red in one hour - two long lines and one changed docstring - each caught by a step the script did
// not run. A person running a subset from memory picks the wrong subset eventually; a script nobody compares
// to the workflow drifts the same way, only slower and more politely.
//
// TWO PROPERTIES, CHECKED SEPARATELY, because they fail differently:
//
//   1. COVERAGE. Every `npm run check:<name>` gate in a job the script claims to reproduce appears in the
//      script. A missing one is named with its job, because "the local set is short by one" is not
//      actionable and "check:string-constants is in the lint job and not in ci-local.sh" is.
//
//   2. NO SILENT JOB. Every job key in ci.yml is either reproduced or named in a `note` line with its
//      reason. A new job added to CI then forces a decision here instead of being quietly unmeasured.
//
// The script may run MORE than CI does - the cheap extras that catch things earlier - so extras are
// printed and allowed. It may not run less.
//
// Usage: node tools/preflight/check-ci-local-covers-ci.mjs [--json] [--plant coverage|job]
// Exit 0 covered, 1 a gap, 78 the workflow or the script could not be read.

import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, '../..');
const WORKFLOW = join(ROOT, '.github/workflows/ci.yml');
const SCRIPT = join(ROOT, 'tools/preflight/ci-local.sh');

if (!existsSync(WORKFLOW) || !existsSync(SCRIPT)) {
  console.log('check-ci-local-covers-ci: 78 - the workflow or the script is not there to read');
  process.exit(78);
}

const workflow = readFileSync(WORKFLOW, 'utf8');
const script = readFileSync(SCRIPT, 'utf8');

// `npm run` and not `pnpm run`: the browser gates are `pnpm run check:labels`, and a bare /npm run/
// matches inside `pnpm run`, which put two browser gates in the wrong job on the first run of this file.
const GATE = /(?<![a-z])npm run (?:-s )?(check:[\w:-]+)/g;
// AND THE GATES THAT ARE NOT NPM SCRIPTS. check:secrets is `python3 tools/guards/secret-scan.py` in the
// workflow, so a comparison that reads only `npm run` calls it covered when nothing runs it locally -
// the same blind spot this file exists to catch, one level up. Found while answering the env/secrets
// question on 2 Jan 2027: the guard reported a clean local set while the secret scan was absent from it.
// The interpreter may be named `python3` or the script's own `$PY`/`"$PY"`, which is the venv
// interpreter on purpose; both spellings mean the same gate.
const PY_GATE = /(?:(?:python3?|\$PY|"\$PY") )((?:\.\.\/)*tools\/guards\/[\w.-]+\.py)/g;
const gatesIn = (text) => {
  const found = new Set([...text.matchAll(GATE)].map((m) => m[1]));
  for (const match of text.matchAll(PY_GATE)) found.add(match[1].replace(/^(\.\.\/)+/, ''));
  return found;
};

// THE JOBS, SPLIT BY KEY. A job's segment runs to the next top-level key under `jobs:`, sliced by index
// rather than by a lookahead: the first version used `\Z` for end-of-input, which JavaScript reads as a
// literal Z, so the block ended at the first Z in the file and the whole workflow collapsed to one job.
const jobsAt = workflow.search(/^jobs:\n/m);
const jobsBlock = jobsAt === -1 ? '' : workflow.slice(jobsAt + 6);
const keyAt = [...jobsBlock.matchAll(/^ {2}([A-Za-z0-9_-]+):[ \t]*$/gm)];
const jobs = keyAt.map((match, index) => {
  const start = match.index + match[0].length;
  const end = index + 1 < keyAt.length ? keyAt[index + 1].index : jobsBlock.length;
  return { key: match[1], body: jobsBlock.slice(start, end) };
});

// WHICH JOBS THE SCRIPT CLAIMS TO REPRODUCE, declared in the script rather than guessed here.
const declared = (script.match(/^# COVERS-JOBS:(.*)$/m) || [])[1] || '';
const covered = new Set(declared.trim().split(/\s+/).filter(Boolean));

const localGates = gatesIn(script);
const plant = (process.argv.find((a) => a.startsWith('--plant=')) || '').split('=')[1] || '';

const problems = [];

// 1. coverage, per covered job
for (const job of jobs) {
  if (!covered.has(job.key)) continue;
  for (const gate of gatesIn(job.body)) {
    const missing =
      plant === 'coverage' && gate === [...gatesIn(job.body)][0] ? true : !localGates.has(gate);
    if (missing) problems.push(`missing locally: ${gate} (ci.yml job "${job.key}")`);
  }
}

// 2. no job left unmentioned
const notes = [...script.matchAll(/^note "(.*)"$/gm)].map((m) => m[1]).join('\n');
// A PLANTED JOB, for the arm that proves this half works: a job key nothing in the script mentions. It is
// added here rather than to the workflow so the arm tests the comparison and not a string I typed twice.
const audited = plant === 'job' ? [...jobs, { key: 'planted-unaccounted-job', body: '' }] : jobs;
for (const job of audited) {
  if (covered.has(job.key)) continue;
  const named = new RegExp(`(^|[\\s"(])${job.key}([\\s"—,.)]|$)`, 'm').test(notes);
  if (!named)
    problems.push(
      `unaccounted job: ci.yml job "${job.key}" is neither reproduced nor named in a note`,
    );
}

const extras = [...localGates].filter((g) => !jobs.some((j) => gatesIn(j.body).has(g))).sort();

if (plant) {
  console.log(`plant ${plant}: ${problems.length > 0 ? 'CAUGHT' : 'NOT CAUGHT'}`);
  for (const p of problems) console.log(`  ${p}`);
  process.exit(problems.length > 0 ? 0 : 1);
}

console.log(
  `check-ci-local-covers-ci: ${jobs.length} job(s) in ci.yml, ${covered.size} reproduced here (${[...covered].join(', ')}), ${localGates.size} named gate(s) run locally`,
);
for (const gate of extras) console.log(`  local only (allowed, it catches earlier): ${gate}`);

if (problems.length > 0) {
  console.log(`FAIL  ${problems.length} gap(s) between the workflow and the local set:`);
  for (const p of problems) console.log(`  ${p}`);
  process.exit(1);
}
console.log(
  'OK - every gate of every reproduced job runs locally, and every other job is named with its reason',
);
process.exit(0);
