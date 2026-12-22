#!/usr/bin/env node
/**
 * A DECLARATION AND AN EMISSION ARE TWO DIFFERENT FACTS.
 *
 * gate.mjs lists 93 gates in GATES, holds a POPULATION regex for the ones that must say how much they
 * measured, and fails a row whose sentence never appears. What nothing checked was that the sentence
 * appears AT ALL: `check:x-scroll` was wired with a regex for
 * 'population: N of M declared state(s) swept' while that line only printed when `--state` was passed,
 * so the row would have failed with NO POPULATION SENTENCE the first time anyone ran it - and nobody
 * had. Three times on 2026-12-20 a declared measurement was never emitted, and the first two were in
 * packs. The register had only ever been checked for the declaration.
 *
 * So this runs the gates. For each row that declares a population sentence it executes the gate's own
 * command from apps/web/package.json, reads the combined output, and requires the regex to match it.
 * A row whose regex matches nothing is MISSING and fails, whatever its exit code was.
 *
 * WHAT IS EXEMPT, AND WHY: a gate that exits 69 (NOT APPLICABLE - no pack on this machine, no database)
 * or 78 (COULD NOT RUN - a precondition is absent) measured nothing by definition and its own sentence
 * says why. Those are counted and named, not passed. Everything else must speak.
 *
 * IT IS NOT A ROW IN THE RUNNER, because it runs every row: a gate that runs the runner would run
 * itself. `check:manifest --populations` is the arm that invokes it, and check-gate-manifest declares
 * the reason in NOT_IN_RUNNER so the absence is written down rather than inferred.
 *
 * Usage: node scripts/check-populations.mjs [--only a,b] [--timeout <seconds>] [--self-test]
 */
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join, resolve } from 'node:path';

const HERE = dirname(fileURLToPath(import.meta.url));
const WEB_DIR = resolve(HERE, '..');
const GATE = join(WEB_DIR, 'scripts/gate.mjs');
const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = argv.indexOf(flag);
  return at === -1 ? fallback : argv[at + 1];
};

const source = readFileSync(GATE, 'utf8');
const gateBlock = source.match(/const GATES = \[([\s\S]*?)\n\];/);
const popBlock = source.match(/const POPULATION = \{([\s\S]*?)\n\};/);
if (!gateBlock) {
  console.error('check-populations: cannot find the GATES list in scripts/gate.mjs');
  process.exit(2);
}
if (!popBlock) {
  console.error('check-populations: cannot find the POPULATION map in scripts/gate.mjs');
  process.exit(2);
}
const gated = [...gateBlock[1].matchAll(/^\s*'([^']+)',/gm)].map((m) => m[1]);
const patterns = new Map();
for (const line of popBlock[1].split('\n')) {
  const m = line.match(/^\s*'([^']+)':\s*\/(.+)\/,\s*$/);
  if (m) patterns.set(m[1], new RegExp(m[2]));
}
if (patterns.size === 0) {
  console.error(
    'check-populations: parsed no POPULATION entry - a map that reads as empty would pass every row',
  );
  process.exit(2);
}
// A SENTENCE DECLARED FOR A ROW THAT DOES NOT EXIST PROTECTS NOTHING. On 2026-12-20 the map carried
// `check:null-on-error` and `check:compliance-adapters`: no script of either name in package.json, no row in
// GATES, and no file printing either sentence. Two declarations that had never measured anything, sitting in
// the map that is supposed to say which gates speak. They are removed, and this refuses the next one.
const orphans = [...patterns.keys()].filter((gate) => !gated.includes(gate));
if (orphans.length) {
  console.error(
    `FAIL: ${orphans.join(', ')} declare a population sentence and are not in GATES - a regex for a row that does not exist measures nothing and reads as coverage`,
  );
  process.exit(1);
}

if (argv.includes('--self-test')) {
  // BOTH DIRECTIONS, ON THE MATCHER ITSELF. A matcher that reports every row present is the defect this
  // file exists for; a matcher that reports every row missing is a file nobody can use.
  const hit = patterns.get('check:x-scroll');
  const cases = [
    [
      'a page sweep sentence is a population',
      'population: 22 page(s) swept, 0 of 169 declared state(s) rendered',
      true,
    ],
    [
      'a state sweep sentence is a population',
      'population: 4 of 169 declared state(s) swept, 165 never rendered by this run',
      true,
    ],
    ['silence is not a population', 'all good', false],
    ['a count with no sentence is not a population', '22', false],
  ];
  let bad = 0;
  for (const [name, text, want] of cases) {
    const got = hit ? hit.test(text) : false;
    if (got !== want) bad += 1;
    console.log(`  ${got === want ? 'ok  ' : 'FAIL'}  ${name} -> ${got}`);
  }
  console.log(`self-test ${bad === 0 ? 'PASS' : 'FAIL'}: ${cases.length} cases, ${bad} failed`);
  process.exit(bad === 0 ? 0 : 1);
}

const only = value('--only', null);
const onlyList = only
  ? only
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
  : null;
if (onlyList) {
  const unknown = onlyList.filter((g) => !gated.includes(g));
  if (unknown.length) {
    console.error(`REFUSING: --only named ${unknown.join(', ')}, which is not in GATES`);
    process.exit(2);
  }
}
const perGateMs = Number(value('--timeout', '300')) * 1000;

const rows = [];
for (const gate of gated) {
  const pattern = patterns.get(gate);
  if (!pattern) continue;
  if (onlyList && !onlyList.includes(gate)) continue;
  const command = JSON.parse(readFileSync(join(WEB_DIR, 'package.json'), 'utf8')).scripts?.[gate];
  if (!command) {
    rows.push({ gate, kind: 'no-script', matched: false });
    continue;
  }
  const started = Date.now();
  const result = spawnSync('npm', ['run', gate, '--silent'], {
    cwd: WEB_DIR,
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe'],
    timeout: perGateMs,
  });
  const seconds = ((Date.now() - started) / 1000).toFixed(1);
  const output = `${result.stdout ?? ''}\n${result.stderr ?? ''}`;
  const matched = pattern.exec(output);
  const kind =
    result.status === 69
      ? 'not-applicable'
      : result.status === 78
        ? 'could-not-run'
        : result.signal || result.status === null
          ? 'timed-out'
          : 'ran';
  rows.push({
    gate,
    kind,
    status: result.status,
    matched: Boolean(matched),
    sentence: matched ? matched[0].trim() : null,
    seconds,
    tail: (output.trim().split('\n').filter(Boolean).pop() ?? '').slice(0, 90),
    body: output.slice(0, 4000),
  });
}

// THREE WAYS A GATE FAILS TO SAY WHAT IT MEASURED, AND THEY ARE NOT ONE THING. On 22 Dec three rows
// were "MISSING" and each was a different bug: check:rawkeys threw at import, so its output was a stack
// and Node's version banner; check:painted and check:x-scroll ran clean over a page that had never been
// built. Collapsing them into one word sends the reader to the wrong file, so the exit code decides the
// column: a crash signature with a non-zero status is CRASHED, any other non-zero status is
// EXITED-NONZERO, and a zero status with no sentence is SAID-NOTHING. All three fail; none is exempt.
const crashSignature = /(^|\n)\s+at .*node:internal|MODULE_NOT_FOUND|Node\.js v\d+\.\d+\.\d+/m;
const missing = rows.filter((r) => !r.matched && r.kind === 'ran');
const crashed = missing.filter((r) => crashSignature.test(r.tail + '\n' + (r.body ?? '')));
const nonzero = missing.filter((r) => !crashed.includes(r) && r.status !== 0);
const saidNothing = missing.filter((r) => !crashed.includes(r) && r.status === 0);
const exempt = rows.filter((r) => !r.matched && r.kind !== 'ran');
const emitted = rows.filter((r) => r.matched);
for (const row of rows) {
  const label = row.matched ? 'EMITTED' : row.kind === 'ran' ? 'MISSING' : row.kind.toUpperCase();
  console.log(
    `  ${label.padEnd(14)} ${row.gate.padEnd(24)} ${row.matched ? `«${row.sentence}»` : row.tail || '(no output)'}`,
  );
}
console.log(
  `populations: ${emitted.length} of ${rows.length} gate(s) emitted their declared sentence; not emitted: ` +
    `${crashed.length} crashed, ${nonzero.length} exited non-zero without a sentence, ` +
    `${saidNothing.length} printed nothing and exited zero, ${exempt.length} exempt (not applicable or could not run)`,
);
if (missing.length) {
  const name = (list, why) =>
    list.map((r) => `${r.gate} (${why}, exit ${r.status})`).join(', ');
  const parts = [
    crashed.length ? `CRASHED: ${name(crashed, 'a stack or a Node banner')}` : '',
    nonzero.length ? `EXITED NON-ZERO WITHOUT A SENTENCE: ${name(nonzero, 'a status and no count')}` : '',
    saidNothing.length ? `PRINTED NOTHING AND EXITED ZERO: ${name(saidNothing, 'a clean exit over no population')}` : '',
  ].filter(Boolean);
  console.log(
    `\nFAIL: ${parts.join('; ')}. Each declares a population sentence in gate.mjs and never printed it, and ` +
      'the three are different failures: a crash is a broken gate, a non-zero exit is a gate that decided ' +
      'nothing, and a clean exit with no sentence is a gate that measured an empty set and called it a day.',
  );
  process.exit(1);
}
process.exit(0);
