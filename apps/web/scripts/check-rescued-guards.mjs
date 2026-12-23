#!/usr/bin/env node
/**
 * THE GUARDS THAT CAME FROM THE OTHER REPOSITORY, AS ONE GATE.
 *
 * Twenty-eight source-text guards arrived in the rescue patch from the closed
 * repository. Sixteen of them pass on this tree today. Twelve find real defects here, and a gate
 * that is red on arrival is not a gate: it is blindness, because the next defect lands behind a
 * number nobody can read.
 *
 * So each suite runs, its findings are counted against a baseline that may only fall, and the gate
 * refuses only what is NEW. The baseline is not an allowance to add a finding - it is the list of
 * findings that already existed on 22 Dec 2026, written down so they can be fixed one at a time
 * instead of being invisible. `--update` rewrites it, and it may only be run to REMOVE rows.
 *
 * WHY A RUNNER AND NOT TWENTY-EIGHT GATE ROWS. The gate manifest requires every `check:*` script to
 * be in the runner's GATES list or declared with a reason; twenty-eight new rows for checks that
 * answer one question between them ("does the tree still break the rules this repository never
 * measured?") would bury the ten that answer questions of their own. One row, one number, and each
 * script is still runnable on its own:
 *
 *   node apps/web/scripts/check-a11y.mjs
 *   node apps/web/scripts/check-rescued-guards.mjs --only a11y
 *
 * A GATE'S MESSAGE IS NOT ITS GUARD: the refusal is the exit code.
 */
import { spawnSync } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, '../../..');
const BASELINE = join(ROOT, 'tools/design-rules/rescued-guards.baseline.json');

// A GLOBAL REGEX KEEPS STATE BETWEEN .test() CALLS. `const r = /a/g; r.test('a'); r.test('a')` is
// true then false, because test() advances lastIndex and the second call starts past the match. This file
// was keying findings on message text instead of file:line for exactly that reason - a /g pattern tested
// inside a loop returned false for every second finding, so those fell through to a fallback key that could
// not tell two defects apart. If you add a regex here, test it with a NON-global copy (see FINDING_TEST) or
// reset lastIndex after every use. The same mistake in a validator accepts half of what it should refuse,
// and it looks correct forever because the one value a test happens to try passes.

const argv = process.argv.slice(2);
const update = argv.includes('--update');
const onlyAt = argv.indexOf('--only');
const only = onlyAt === -1 ? null : argv[onlyAt + 1];

/**
 * Each suite: the script, the directory it must run from, and the sentence a reader needs when it
 * goes red. `web` scripts resolve their own repository root from their own location, so the cwd
 * only decides where relative output paths are printed from.
 */
// THE SUITE LIST IS DATA, IN ONE PLACE, BECAUSE TWO READERS NEED IT. This wrapper runs the suites and
// check-gate-manifest.mjs has to know they are run, or twenty-two of them read as "a check invoked by
// nothing". Two copies of the list would drift the first time a suite is added; one declaration with two
// consumers cannot.
const SUITES = JSON.parse(
  readFileSync(new URL('../../../tools/design-rules/rescued-guards.json', import.meta.url), 'utf8'),
);

/** `apps/web/src/x.tsx:12`, `scripts/x.mjs:3`, `apps/api/.../y.py:99` and their friends. */
const FINDING = /((?:apps|packages|scripts|tools|supabase|installer)\/[\w./()[\]@+-]*\.(?:tsx?|mjs|cjs|jsx?|css|py|sql|json)):(\d+)/g;
// THE SAME PATTERN WITHOUT /g, FOR TESTING. `FINDING.test(...)` on a global regex advances
// lastIndex, so the next call starts mid-string and returns false for a line that plainly carries a
// path and a line number. That is how findings with a good file:line fell through to the `msg:`
// fallback, and a `msg:` key cannot tell two defects of one rule in one file apart - so the baseline
// read an old finding as new whenever a print window shifted. Measured 22 Dec 2026.
const FINDING_TEST = new RegExp(FINDING.source);
/** The same paths without a line number - `[Unpinned Version] apps/mobile/package.json ...`. */
const BARE = /((?:apps|packages|scripts|tools|supabase|installer)\/[\w./()[\]@+-]*\.(?:tsx?|mjs|cjs|jsx?|css|py|sql|json))\b/g;
/** Some suites print a count and no path ("... and 75 more"). */
const COUNT = /\b(\d+)\s+(?:issue|finding|problem|key)s?\b/i;
/** A finding line: `- [Rule] ...`, `✖ ...`, `× ...`. */
const FINDING_LINE = /^\s*[-•✖×]\s+(.+)$/;

/**
 * A finding's identity, in the most specific form the suite offers: the path and line when it gives
 * them, the path alone when it does not, and the message text when it names no file at all. Two runs
 * that report the same defect must produce the same key, or the baseline cannot tell new from old.
 */
function keysOf(text) {
  const keys = new Set();
  for (const match of text.matchAll(FINDING)) keys.add(`${match[1]}:${match[2]}`);
  for (const line of text.split('\n')) {
    const finding = line.match(FINDING_LINE);
    if (!finding) continue;
    const body = finding[1].trim();
    if (FINDING_TEST.test(body)) continue; // already counted with its line number
    const bare = [...body.matchAll(BARE)].map((match) => match[1]);
    // A message line that names files but no line: one key per file, plus the rule, so a second
    // defect of the same rule in the same file is one finding and not a silent duplicate.
    const rule = body.match(/^\[([^\]]+)\]/);
    if (bare.length > 0) {
      for (const file of bare) keys.add(`msg:${rule ? rule[1] : '-'}:${file}`);
      continue;
    }
    // No file at all: the normalized message IS the finding.
    keys.add(`msg:${body.replace(/\s+/g, ' ').slice(0, 180)}`);
  }
  // THE TRUNCATION LINE IS NOT A FINDING. This used to be recorded as a key, `more:<n>`, which made the
  // baseline move whenever the size of a suite's output shifted - a number with no defect behind it, and
  // it fired as a "new finding" on 22 Dec with nothing broken (unused-i18n printed "and 82 more" where the
  // baseline had recorded a different total). A display artefact must not be able to turn a gate red.
  // WHAT THIS COSTS, named rather than hidden: findings past a suite's print limit are not individually
  // keyed, so the baseline covers the printed ones and the count is the only trace of the rest. Fixing
  // that means every suite printing its full list or a machine-readable one, and it is not this commit.
  return keys;
}

const results = [];
for (const suite of SUITES) {
  if (only && suite.id !== only) continue;
  const cwd = suite.cwd === 'web' ? join(ROOT, 'apps/web') : ROOT;
  const run = spawnSync('node', [join(ROOT, suite.script)], {
    cwd,
    encoding: 'utf8',
    timeout: 180_000,
    env: { ...process.env, CI: '1' },
  });
  const text = `${run.stdout ?? ''}\n${run.stderr ?? ''}`;
  // A SUITE THAT DID NOT RUN IS NOT A SUITE WITH NO FINDINGS. This shells out to node with each suite's
  // script; if the script is missing, the package is not installed, or the process is killed by the
  // 180-second cap, spawnSync answers with an empty stdout and a null status - and everything below reads
  // that as "no findings", which is a pass. That is the same defect as a gate walking a missing
  // directory: the instrument could not look and reported success. So a suite that did not run is
  // recorded as NOT RUN, it is printed with its reason, and it fails the gate rather than passing it.
  const notRun =
    run.error !== undefined && run.error !== null
      ? `spawn failed: ${run.error.code ?? run.error.message}`
      : run.status === null
        ? `no exit status (killed by ${run.signal ?? 'a signal'}, or never started)`
        : null;
  const keys = notRun ? new Map() : keysOf(text);
  const countMatch = text.match(COUNT);
  const count = notRun ? 0 : countMatch ? Number(countMatch[1]) : keys.size;
  // SEEN AGAINST NAMED. `count` is what the suite says it found; `keys.size` is how many of those the
  // wrapper could actually name. When the suite truncates its own output the two disagree, and the
  // baseline then covers a smaller population than its name suggests. Reporting both is the condition
  // for trusting the number: 480 findings that mean 480 PRINTED findings is a different claim.
  results.push({ suite, status: run.status, keys, count, text, named: keys.size, notRun });

}

const baseline = existsSync(BASELINE)
  ? JSON.parse(readFileSync(BASELINE, 'utf8'))
  : { recorded_on: null, note: 'written by check-rescued-guards.mjs --update', suites: {} };

let newFindings = 0;
let knownFindings = 0;
let seenTotal = 0;
let namedTotal = 0;
const narrowSuites = [];
const lines = [];

const notRunSuites = [];
for (const { suite, status, keys, count, notRun } of results) {
  if (notRun) {
    notRunSuites.push(`${suite.id} (${notRun})`);
    lines.push(`  NOT RUN ${suite.id.padEnd(18)} ${notRun} - nothing in this run says anything about it`);
    continue;
  }
  const prior = baseline.suites[suite.id] ?? { keys: [], count: 0 };
  const known = new Set(prior.keys);
  const fresh = [...keys].filter((key) => !known.has(key));
  // A suite that prints no path: the COUNT is the finding, so a count above the baseline is new.
  const countFresh = keys.size === 0 && count > (prior.count ?? 0) ? count - (prior.count ?? 0) : 0;

  if (update) {
    baseline.suites[suite.id] = { keys: [...keys].sort(), count };
    continue;
  }

  seenTotal += count;
  namedTotal += keys.size;
  if (count > keys.size) narrowSuites.push(`${suite.id} (${keys.size} of ${count})`);
  const freshTotal = fresh.length + countFresh;
  knownFindings += known.size;
  if (freshTotal > 0) {
    newFindings += freshTotal;
    lines.push(`  NEW   ${suite.id.padEnd(20)} ${freshTotal} finding(s) not in the baseline`);
    for (const key of fresh.slice(0, 10)) lines.push(`          ${key}`);
    if (fresh.length > 10) lines.push(`          ... and ${fresh.length - 10} more`);
    if (countFresh > 0) lines.push(`          count ${count}, baseline ${prior.count ?? 0}`);
  } else if (status !== 0) {
    knownFindings += 0;
    lines.push(`  KNOWN ${suite.id.padEnd(20)} ${known.size} finding(s), 0 new`);
  } else {
    lines.push(`  PASS  ${suite.id.padEnd(20)} clean`);
  }
}

if (update) {
  baseline.recorded_on = new Date().toISOString().slice(0, 10);
  writeFileSync(BASELINE, `${JSON.stringify(baseline, null, 2)}\n`);
  const total = Object.values(baseline.suites).reduce((sum, entry) => sum + entry.keys.length, 0);
  console.log(`rescued guards: baseline written to tools/design-rules/rescued-guards.baseline.json`);
  console.log(`  ${Object.keys(baseline.suites).length} suite(s), ${total} finding(s) recorded`);
  process.exit(0);
}

console.log(lines.join('\n'));
console.log(
  `\nrescued guards: ${results.length} suite(s) run, ${knownFindings} known finding(s) in the baseline, ${newFindings} new`,
);
// THE POPULATION, SAID OUT LOUD. The baseline names 480 findings; a suite that truncates its own output
// leaves findings the wrapper never sees, so the honest claim is "480 named of N seen". Agreement between
// the two numbers is the condition for treating the baseline as the whole population - and where they
// disagree, the suites that disagree are named rather than left as a difference.
const agrees = seenTotal === namedTotal;
console.log(
  `population: ${namedTotal} named of ${seenTotal} seen - ${
    agrees ? 'the baseline is the whole population' : 'NARROWER THAN ITS NAME'
  }`,
);
if (!agrees) {
  console.log(`  truncated by: ${narrowSuites.join(', ')}`);
  console.log('  The baseline covers what was printed. Fix: the suites emit their full list or a machine-readable one.');
}
// NOT MEASURED IS ITS OWN VERDICT, and it is not a pass. A suite the wrapper could not run leaves the
// baseline covering a population smaller than its name, which is the same lie the truncation line exists
// to prevent - so it fails here, and it says which suites and why rather than printing a count of zero.
if (notRunSuites.length > 0) {
  console.error(
    `\nNOT RUN (${notRunSuites.length}): ${notRunSuites.join(', ')}`,
  );
  console.error(
    'A suite this wrapper could not run is not a suite with no findings. Fix the suite or the environment; do not run --update, which would record an empty population as clean.',
  );
  process.exit(1);
}
if (newFindings > 0) {
  console.error(
    '\nA finding not in tools/design-rules/rescued-guards.baseline.json is a rule broken for the first time.',
  );
  console.error('Fix it. The baseline may only fall - do not run --update to accept a new finding.');
  process.exit(1);
}
process.exit(0);
