#!/usr/bin/env node
/**
 * V4-0-DATA-009: a dataset cannot ride into the installer without a checksum, a source, a licence and
 * rights that are established.
 *
 * WHY THIS EXISTS. docs/catalogue-provenance.md measured the tree and found the opposite of what the
 * roadmap assumed: the installer ships tzdata, the migrations and the RBAC seed, and NO catalogue. So
 * "the installer contains no unlicensed seed" was true by accident, not by rule - nothing in the build
 * would have stopped someone adding `catalog/` to installer/pharmaos-api.spec, and the two catalogue
 * files whose chain of title is unproven are the largest things in the repository. A fact nobody
 * enforces is a fact that lasts until the next commit.
 *
 * WHAT IT ASSERTS, in both directions:
 *   1. Every path the spec ships is declared in data/provenance.json. A file that ships undeclared is
 *      a dataset nobody measured.
 *   2. Every path declared as shipped is actually shipped. A declaration that drifts from the spec
 *      describes a bundle that no longer exists.
 *   3. Every declared path carries source, licence and rights, and rights is one of cleared,
 *      owner-authorized or unproven - so "no rights" cannot be spelled as an empty string.
 *   4. Nothing ships with rights unproven: not declared as shipping, and not sitting inside a shipped
 *      directory either, which is the case a per-file check would miss.
 *   5. Every dataset on disk matches its recorded sha256, so a dataset cannot be edited in place while
 *      the record still describes the old bytes.
 *
 * WHAT IT DOES NOT DO: establish any right. `unproven` records the hole; the rights route
 * (docs/egyptian-catalogue-sources.md section 4) is the owner's decision, not this gate's.
 *
 * It can always measure, so it never abstains: exit 0 or 1, never 78.
 */
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, '../..');
const CLEARED = new Set(['cleared', 'owner-authorized']);
const KNOWN = new Set(['cleared', 'owner-authorized', 'unproven']);

function shippedPaths(specText) {
  const block = specText.match(/datas=\[([\s\S]*?)\n\s*\],/);
  if (!block) return [];
  const paths = [];
  for (const m of block[1].matchAll(/collect_data_files\(\s*"([^"]+)"\s*\)/g)) paths.push(m[1]);
  for (const m of block[1].matchAll(/REPO_ROOT((?:\s*\/\s*"[^"]+")+)/g)) {
    paths.push([...m[1].matchAll(/"([^"]+)"/g)].map((s) => s[1]).join('/'));
  }
  return paths;
}

function sha256(path) {
  return createHash('sha256').update(readFileSync(path)).digest('hex');
}

function inside(path, dir) {
  return path === dir || path.startsWith(dir.endsWith('/') ? dir : `${dir}/`);
}

export function check({ root, specPath, provenancePath, injectShipped = [] }) {
  const problems = [];
  const provenance = JSON.parse(readFileSync(provenancePath, 'utf8'));
  const shipped = [...shippedPaths(readFileSync(specPath, 'utf8')), ...injectShipped];
  if (shipped.length === 0) {
    problems.push(
      'the spec ships nothing this gate can read - a packaging gate over an empty set is a pass over nothing',
    );
  }
  const ships = provenance.ships || {};
  for (const path of shipped) {
    if (!ships[path]) {
      problems.push(`${path}: shipped by installer/pharmaos-api.spec and not declared in data/provenance.json`);
    }
  }
  for (const [path, entry] of Object.entries(ships)) {
    if (!shipped.includes(path)) problems.push(`${path}: declared as shipped and the spec does not ship it`);
    for (const field of ['source', 'licence', 'rights']) {
      if (!entry[field]) problems.push(`${path}: ${field} is empty`);
    }
    if (entry.rights && !KNOWN.has(entry.rights)) {
      problems.push(`${path}: rights "${entry.rights}" is not one of cleared, owner-authorized, unproven`);
    }
    if (entry.rights === 'unproven') problems.push(`${path}: ships with its rights unproven`);
  }
  const datasets = provenance.datasets || [];
  for (const dataset of datasets) {
    const absolute = join(root, dataset.path);
    if (!existsSync(absolute)) {
      problems.push(`${dataset.path}: declared and not on disk`);
      continue;
    }
    const actual = sha256(absolute);
    if (dataset.sha256 !== actual) {
      problems.push(`${dataset.path}: sha256 is ${actual} and data/provenance.json says ${dataset.sha256}`);
    }
    for (const field of ['source', 'licence', 'rights']) {
      if (!dataset[field]) problems.push(`${dataset.path}: ${field} is empty`);
    }
    if (dataset.rights && !KNOWN.has(dataset.rights)) {
      problems.push(`${dataset.path}: rights "${dataset.rights}" is not one of cleared, owner-authorized, unproven`);
    }
    if (!CLEARED.has(dataset.rights)) {
      // THE REFUSAL NAMES THE ROUTE, not just the verdict. This gate is the blocker between the owner and
      // shipping the catalogue, and a line that says only "not cleared" sends the next reader back to the
      // memo to find out who can clear it. The route is the one field that answers that.
      const route = dataset.rights_route ? `route: ${dataset.rights_route}` : 'no rights_route recorded';
      if (dataset.ships_in_installer) {
        problems.push(`${dataset.path}: rights are ${dataset.rights} and ships_in_installer is true - ${route}`);
      }
      for (const path of shipped) {
        if (inside(dataset.path, path)) {
          problems.push(
            `${dataset.path}: rights are ${dataset.rights} and it sits inside the shipped path ${path} - ${route}`,
          );
        }
      }
    }
  }
  return { ok: problems.length === 0, problems, counts: { datasets: datasets.length, shipped: shipped.length } };
}

function report({ ok, problems, counts }) {
  for (const problem of problems) console.log(`  ${problem}`);
  const refused = problems.length;
  const verdict = ok ? 'OK' : 'FAIL';
  console.log(
    `${verdict}: ${counts.datasets} dataset(s) declared, ${counts.shipped} path(s) shipped, ${refused} refused`,
  );
  return ok ? 0 : 1;
}

function selfTest() {
  const dir = mkdtempSync(join(tmpdir(), 'packaging-'));
  const arms = [];
  const write = (rel, body) => {
    const absolute = join(dir, rel);
    mkdirSync(dirname(absolute), { recursive: true });
    writeFileSync(absolute, body);
  };
  const spec = (entries) =>
    `a = Analysis(\n    ["_pyinstaller-entry.py"],\n    datas=[\n${entries}\n    ],\n    hiddenimports=[],\n)\n`;
  const migrations = `        (\n            str(REPO_ROOT / "supabase" / "migrations"),\n            "pharmaos-data" / "migrations",\n        ),\n`;
  const catalog = `        (\n            str(REPO_ROOT / "catalog"),\n            "pharmaos-data" / "catalog",\n        ),\n`;
  const run = (name, entries, provenance, files) => {
    const root = mkdtempSync(join(dir, 'case-'));
    for (const [rel, body] of Object.entries(files)) {
      const absolute = join(root, rel);
      mkdirSync(dirname(absolute), { recursive: true });
      writeFileSync(absolute, body);
    }
    writeFileSync(join(root, 'spec.spec'), spec(entries));
    writeFileSync(join(root, 'provenance.json'), JSON.stringify(provenance));
    const result = check({
      root,
      specPath: join(root, 'spec.spec'),
      provenancePath: join(root, 'provenance.json'),
    });
    arms.push([name, result]);
  };
  const clearedShip = {
    ships: { 'supabase/migrations': { source: 'here', licence: 'project', rights: 'cleared' } },
    datasets: [],
  };

  run('a declared, cleared bundle passes', migrations, clearedShip, { 'supabase/migrations/a.sql': 'x' });
  run('a shipped path that is not declared fails', migrations, { ships: {}, datasets: [] }, {
    'supabase/migrations/a.sql': 'x',
  });
  run(
    'a declaration the spec does not ship fails',
    migrations,
    {
      ships: {
        ...clearedShip.ships,
        'packages/db/seeds': { source: 'here', licence: 'project', rights: 'cleared' },
      },
      datasets: [],
    },
    { 'supabase/migrations/a.sql': 'x' },
  );
  run(
    'a dataset whose bytes moved fails',
    migrations,
    {
      ...clearedShip,
      datasets: [
        { path: 'catalog/x.jsonl', sha256: 'deadbeef', source: 's', licence: 'l', rights: 'cleared' },
      ],
    },
    { 'supabase/migrations/a.sql': 'x', 'catalog/x.jsonl': 'hello' },
  );
  run(
    'an unproven dataset shipped by name fails',
    migrations,
    {
      ...clearedShip,
      datasets: [
        {
          path: 'catalog/x.jsonl',
          sha256: createHash('sha256').update('hello').digest('hex'),
          source: 's',
          licence: 'l',
          rights: 'unproven',
          ships_in_installer: true,
        },
      ],
    },
    { 'supabase/migrations/a.sql': 'x', 'catalog/x.jsonl': 'hello' },
  );
  run(
    'an unproven dataset inside a shipped directory fails',
    migrations + catalog,
    {
      ships: {
        ...clearedShip.ships,
        catalog: { source: 's', licence: 'l', rights: 'cleared' },
      },
      datasets: [
        {
          path: 'catalog/x.jsonl',
          sha256: createHash('sha256').update('hello').digest('hex'),
          source: 's',
          licence: 'l',
          rights: 'unproven',
        },
      ],
    },
    { 'supabase/migrations/a.sql': 'x', 'catalog/x.jsonl': 'hello' },
  );
  run(
    'an unproven dataset outside the bundle passes',
    migrations,
    {
      ...clearedShip,
      datasets: [
        {
          path: 'catalog/x.jsonl',
          sha256: createHash('sha256').update('hello').digest('hex'),
          source: 's',
          licence: 'l',
          rights: 'unproven',
        },
      ],
    },
    { 'supabase/migrations/a.sql': 'x', 'catalog/x.jsonl': 'hello' },
  );

  const expected = [true, false, false, false, false, false, true];
  const failures = arms
    .map(([name, result], index) => (result.ok === expected[index] ? null : `${name} (got ok=${result.ok})`))
    .filter(Boolean);
  rmSync(dir, { recursive: true, force: true });
  if (failures.length) {
    console.log(`SELF-TEST FAILED: ${failures.join('; ')}`);
    return 1;
  }
  console.log(`self-test OK - ${arms.length} arms, both directions`);
  return 0;
}

if (process.argv.includes('--self-test')) {
  process.exit(selfTest());
}
// --plant: ship the catalogue directory and require this gate to refuse it. The tree as it stands is
// clean, so the only way to know the rule is armed is to make the thing it forbids true and read the
// answer. The injection is in memory; nothing on disk moves.
if (process.argv.includes('--plant')) {
  process.exit(
    report(
      check({
        root: ROOT,
        specPath: join(ROOT, 'installer', 'pharmaos-api.spec'),
        provenancePath: join(ROOT, 'data', 'provenance.json'),
        injectShipped: ['catalog'],
      }),
    ),
  );
}
process.exit(
  report(
    check({
      root: ROOT,
      specPath: join(ROOT, 'installer', 'pharmaos-api.spec'),
      provenancePath: join(ROOT, 'data', 'provenance.json'),
    }),
  ),
);
