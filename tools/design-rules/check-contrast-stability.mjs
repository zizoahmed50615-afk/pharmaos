#!/usr/bin/env node
/**
 * IS THE CONTRAST ROW STABLE? THE REGISTER ASKS THE RECORD, IT DOES NOT MEASURE.
 *
 * The contrast sweep is a browser pass over 36 page-state-width rows and takes about two minutes. It
 * is not stable: five sequential runs on one bundle on 25 Dec 2026 produced five different failing
 * sets, and a --repeat 2 run had exchange/result failing at both widths in both runs while the single
 * run right after had it clean. A row that is red on one run and green on the next is an instrument
 * that cannot repeat itself, and a register that reports it as red teaches the reader to fix the wrong
 * screens.
 *
 * SO THE MEASUREMENT AND THE VERDICT ARE TWO THINGS, and they run in two places. The nightly job runs
 * `check-contrast-rendered.mjs --repeat 5 --record`, which compares the failing sets across its runs
 * and writes one of three verdicts. This row READS that record. The register must not run the repeat
 * itself: it takes 25 to 40 minutes on every push already, and making one row five times slower inside
 * it would cost more than the instability does - and a register people skip measures nothing at all.
 *
 * THE THREE STATES ARE NOT TWO. green (no failing row in any run), red (the same failing set in every
 * run), UNSTABLE (the runs disagreed). UNSTABLE has its own exit code, 75, so it can never be read as
 * either of the others, and the record carries the run count and every set so the sentence can name
 * them.
 */
import { readFileSync } from 'node:fs';
import { dirname, resolve, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, '..', '..');
const RECORD = process.env.CONTRAST_STABILITY_RECORD
  ? resolve(process.env.CONTRAST_STABILITY_RECORD)
  : join(REPO, 'apps', 'web', 'harness', 'contrast-stability.json');

let record;
try {
  record = JSON.parse(readFileSync(RECORD, 'utf8'));
} catch (error) {
  console.log(
    `NOT RUN  no contrast stability record at ${RECORD} (${error.code ?? error.message}); the nightly ` +
      'repeat is what produces it, and a row that has never been measured is not a passing row',
  );
  process.exit(78);
}

const {
  runs,
  verdict,
  sets = [],
  counts = {},
  sha = 'an unrecorded commit',
  taken_at = 'unknown',
} = record;
const where = `recorded ${taken_at} on ${sha} over ${runs} run(s)`;

if (verdict === 'green') {
  console.log(`PASS  every page-state-width row measured clean in all ${runs} run(s), ${where}`);
  process.exit(0);
}
if (verdict === 'red') {
  console.log(`FAIL  ${sets[0] || 'a failing row'} in every one of ${runs} run(s), ${where}`);
  process.exit(1);
}
if (verdict === 'unstable') {
  console.log(
    `UNSTABLE  ${sets.length} different failing set(s) over ${runs} run(s), ${where} - this row is not ` +
      'red and it is not green; the instrument cannot repeat itself:',
  );
  for (const set of sets)
    console.log(`  ${counts[set] ?? '?'} of ${runs}: ${set || '(no failing row)'}`);
  process.exit(75);
}

// A RECORD WITH A VERDICT NOBODY DEFINED IS NOT A VERDICT. Refuse rather than guess which of the three
// it was: a reader that treats an unknown word as green is the failure mode this file exists to stop.
console.log(
  `NOT RUN  the record at ${RECORD} says verdict "${verdict}", which is not green, red or unstable; ` +
    'a word this check does not know is not a verdict',
);
process.exit(78);
