#!/usr/bin/env node
/**
 * A route with no test naming its path is a route nobody has proved answers.
 *
 * THE DEFECT THIS EXISTS FOR: 57 of 292 routes had no test naming their path. Round 2 registered five
 * routes and all five answered 500 over HTTP, because the services called session.commit() themselves
 * and every test called the service directly, where commit is allowed. A service test proves the
 * service; only a route test proves the route.
 *
 * THE RATCHET IS THE POINT. The scan matches a route's path as a pattern in the test tree, so a route
 * whose URL is assembled from parts counts as uncovered while being covered: the count is a floor on
 * coverage. A gate demanding zero would fail forever on day one and be switched off, which is how a
 * real gate dies. So the count is recorded, a NEW uncovered route fails the build, and the number may
 * only fall - the commit that covers a route lowers it in the same commit.
 *
 * PLANT: --plant adds a synthetic uncovered route; the gate must exit 1 on it.
 *
 * Usage: node tools/design-rules/check-route-coverage.mjs [--plant] [--write-ratchet]
 */
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const SCAN = join(REPO, 'tools/design-rules/route_coverage_scan.py');
const RATCHET = join(REPO, 'tools/design-rules/route-coverage.ratchet.json');
const argv = process.argv.slice(2);

let raw;
try {
  raw = execFileSync(process.env.PHARMAOS_API_PYTHON ?? 'python3', [SCAN], {
    cwd: REPO,
    encoding: 'utf8',
  });
} catch (error) {
  console.error(
    `FAIL check:route-coverage: NOT RUN - the scanner failed: ${String(error.stderr ?? error.message).trim()}`,
  );
  process.exit(2);
}
const { routes, covered, uncovered } = JSON.parse(raw);
if (argv.includes('--plant'))
  uncovered.push({ file: 'planted.py', method: 'GET', path: '/api/v1/planted' });

const record = existsSync(RATCHET) ? JSON.parse(readFileSync(RATCHET, 'utf8')) : { uncovered: 0 };
if (argv.includes('--write-ratchet')) {
  // The list is written with the count, because a count on its own cannot say who arrived.
  writeFileSync(
    RATCHET,
    `${JSON.stringify(
      {
        uncovered: uncovered.length,
        routes: uncovered.map((r) => `${r.method} ${r.path}`).sort(),
      },
      null,
      2,
    )}\n`,
  );
  console.log(
    `route-coverage: ratchet written at ${uncovered.length} uncovered of ${routes} route(s)`,
  );
  process.exit(0);
}

const unit = `${routes} route(s), ${covered} with a test naming their path, ${uncovered.length} without (ratchet ${record.uncovered})`;
for (const r of uncovered.slice(0, 15)) console.error(`  ${r.method} ${r.path}  (${r.file})`);
if (uncovered.length > 15) console.error(`  ... and ${uncovered.length - 15} more`);

if (routes === 0) {
  console.error(
    `FAIL check:route-coverage: NOT RUN - no route was found, so nothing was measured (${unit})`,
  );
  process.exit(2);
}
if (uncovered.length > record.uncovered) {
  // A COUNT TELLS YOU A NUMBER MOVED; IT DOES NOT TELL YOU WHO ARRIVED. On 2026-12-19 this gate read
  // "69 against 67" and naming the pair meant running the scanner on the commit that set the ratchet and
  // diffing the sets - a diff nobody would do twice. The ratchet now records the routes it counted, so a
  // breach names the newcomers and the person to ask, and a ratchet written before the list existed is
  // reported as unable to name them rather than pretending the count is enough.
  const known = new Set(record.routes ?? []);
  const newcomers = uncovered
    .map((r) => `${r.method} ${r.path}  (${r.file})`)
    .filter((line) => !known.has(line.split('  (')[0]));
  console.error(
    `\nFAIL: ${uncovered.length} uncovered route(s) against a ratchet of ${record.uncovered} - a new route arrived without a test naming its path.\n` +
      (record.routes
        ? newcomers.length
          ? `  new since the ratchet: ${newcomers.length}\n` +
            newcomers.map((line) => `    ${line}`).join('\n') +
            '\n'
          : '  no newcomer can be named: the count rose but every route was already in the ratchet, so the ratchet is stale\n'
        : '  the ratchet records a count and no list, so this run cannot name the newcomers; re-cut it with --write-ratchet\n') +
      'A service test proves the service; only a route test proves the route.',
  );
  process.exit(1);
}
if (uncovered.length < record.uncovered) {
  console.error(
    `\nFAIL: ${uncovered.length} uncovered route(s), ratchet ${record.uncovered} - lower it to ${uncovered.length} with --write-ratchet in this commit.\n` +
      'The ratchet may only fall; an entry nobody lowers becomes a permanent allowance.',
  );
  process.exit(1);
}
console.log(`route-coverage: OK - ${unit}.`);
