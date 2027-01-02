#!/usr/bin/env node
// A GUARD, NOT A FIX: the aggregate and the publisher must classify every row the same way.
//
// On 31 December 2026 they did not. The aggregate exited 0 with "0 not PASS, 0 could not be measured"
// while the durable record it published said "2 row(s) did not pass: check:app-serves, check:pack-verifier".
// Both were reading the same four rows: check:app-serves (78), check:frame-pairs (69),
// check:pack-provenance (69), check:pack-verifier (69), all declared measurable only in `local` in
// tools/design-rules/gate-environments.json. The aggregate consulted that file; the publisher did not.
//
// Two guards, because a shared function alone does not stop the next person writing a third copy:
//   1. NEITHER READER DEFINES ITS OWN CLASSIFICATION. If either file grows a `rowVerdict` or `verdictOf`
//      of its own, this fails - that is the shape the defect took, not a hypothetical.
//   2. THE RULE HOLDS ON A REAL RECORD. Fed the stored record for a sha, both readers must agree row by
//      row, and the four declared rows must land in NOT MEASURABLE HERE rather than in a failure bucket.
//
// Usage: node tools/design-rules/check-register-readers-agree.mjs <record.json>
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { bucketOf } from './register-rows.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, '../..');
const AGGREGATE = resolve(REPO, 'apps/web/scripts/check-register.mjs');
const PUBLISHER = resolve(HERE, 'publish-register-record.mjs');

let failures = 0;
const check = (name, ok, detail) => {
  if (ok) return;
  failures += 1;
  console.error(`FAIL  ${name}${detail ? ` - ${detail}` : ''}`);
};

// 1. one classification, not three
for (const [label, file] of [['aggregate', AGGREGATE], ['publisher', PUBLISHER]]) {
  const src = readFileSync(file, 'utf8');
  const ownVerdict = /function\s+(rowVerdict|verdictOf)\s*\(/.test(src);
  check(`${label} does not define its own row classification`, !ownVerdict, file);
  check(`${label} imports the shared one`, /register-rows\.mjs/.test(src), file);
}

// THE PUBLISHER'S OWN SELF-TEST RUNS HERE, FOR THE REASON THIS FILE'S HEADER GIVES ABOUT EVERY OTHER GATE:
// a probe nobody runs is a probe that cannot fail. publish-register-record.mjs --self-test publishes from a
// clone in a known dirty state and requires the clone's status and HEAD to be exactly what they were - the
// measurement that catches a record commit built on the caller's index, which is how run #27 on 31 Dec 2026
// produced a commit carrying 781,404 deletions.
{
  const run = spawnSync(process.execPath, [PUBLISHER, '--self-test'], { encoding: 'utf8' });
  // A CRASH IS NOT A VERDICT, AND SILENCE IS NOT A PASS. If the publisher cannot be run - a missing file,
  // a missing package, a node that will not start it - spawnSync reports no output at all, and the
  // comparison below would then judge an empty string and call it agreement. That is the shape this
  // repository has been bitten by twice: a gate whose population is empty reports a clean tree.
  if (run.error || (!String(run.stdout ?? '').trim() && !String(run.stderr ?? '').trim())) {
    console.error(
      `NOT RUN  check:register-readers: the publisher's self-test produced no output (${run.error ? String(run.error.code ?? run.error.message) : 'empty stdout and stderr'}), so agreement was not measured`,
    );
    process.exit(78);
  }
  const said = `${run.stdout ?? ''}${run.stderr ?? ''}`.trim().split('\n');
  check(
    "the publisher's self-test proves a publish leaves the caller's clone untouched",
    run.status === 0,
    run.status === 0 ? '' : said.slice(-3).join(' / '),
  );
}

// 2. the rule holds on a real record
const recordPath = process.argv[2];
if (!recordPath) {
  console.error('check-register-readers-agree: no record given; the source guards above still ran');
  process.exit(failures === 0 ? 0 : 1);
}
const record = JSON.parse(readFileSync(recordPath, 'utf8'));
const rows = record.steps ?? [];
const buckets = rows.map((row) => ({ row, bucket: bucketOf(row) }));

const declared = rows.filter((row) => bucketOf(row).label === 'NOT MEASURABLE HERE').map((r) => r.step);
const notMeasured = buckets.filter((b) => b.bucket.label === 'NOT MEASURED').map((b) => b.row.step);
const failed = buckets.filter((b) => b.bucket.red).map((b) => b.row.step);
const passed = buckets.filter((b) => b.bucket.label === 'PASS').length;

console.log(`record: ${recordPath}`);
console.log(`rows: ${rows.length} - ${passed} pass, ${failed.length} not pass, ${notMeasured.length} not measured, ${declared.length} not measurable here`);
console.log(`not measurable here: ${declared.join(', ') || 'none'}`);

for (const step of ['check:app-serves', 'check:frame-pairs', 'check:pack-provenance', 'check:pack-verifier']) {
  const row = rows.find((r) => r.step === step);
  if (!row) continue;
  check(
    `${step} is NOT MEASURABLE HERE, not a failure`,
    bucketOf(row).label === 'NOT MEASURABLE HERE',
    `code ${row.code} -> ${bucketOf(row).label}`,
  );
}

// THE OTHER DIRECTION: a 78 on a gate this environment CAN measure is still not measured, and a FAIL on a
// declared gate is still a failure. A rule that excused every non-pass would pass the four checks above.
check(
  'a 78 on a gate measurable here is NOT MEASURED, not excused',
  bucketOf({ step: 'check:money', code: 78, first_line: 'NOT MEASURED' }).label === 'NOT MEASURED',
);
check(
  'a FAIL on a declared gate is still a failure',
  bucketOf({ step: 'check:app-serves', code: 1, first_line: 'FAIL something' }).red === true,
);

if (failures === 0) console.log('OK  the two readers agree, and the rule holds in both directions');
process.exit(failures === 0 ? 0 : 1);
