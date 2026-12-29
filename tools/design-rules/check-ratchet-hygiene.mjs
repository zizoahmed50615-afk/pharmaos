#!/usr/bin/env node
/**
 * A ratchet entry is an allowance, and an allowance for something that no longer exists is a budget
 * nobody can spend down.
 *
 * THE DEFECT THIS EXISTS FOR: `pos/page.tsx` kept a ratchet of 5 formatting hits after the hits were
 * paid, and on another branch it kept the entry after the file's hits were gone entirely. A gate that
 * names a file rather than a branch is the class; this is its mechanical half, which is checkable
 * without running every gate:
 *   - every ratchet file is declared here with the gate that owns it (an unowned ratchet is an
 *     allowance nobody re-measures);
 *   - the owning gate is in the runner's list (an allowance measured by nothing is a comment);
 *   - a path-shaped key names a file that exists (an allowance for a deleted or renamed file).
 *
 * WHAT IT CANNOT SEE: whether an entry still has hits. Only the owning gate knows what a hit is, so
 * that half lives there - `zeroHitCheck` in the manifest records which gates do it, so the gap is
 * visible rather than implied.
 *
 * PLANT: --plant adds a synthetic entry naming a file that does not exist; the gate must exit 1.
 *
 * Usage: node tools/design-rules/check-ratchet-hygiene.mjs [--plant]
 */
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const DIR = join(REPO, 'tools/design-rules');
const MANIFEST = join(DIR, 'ratchets.json');
const GATE_LIST = join(REPO, 'apps/web/scripts/gate.mjs');
const argv = process.argv.slice(2);

// THE MANIFEST IS GENERATED, so the first thing this gate does is refuse a stale one: a hand-written
// sentence about which gates check zero-hit entries is a claim, and claims drift. generate-ratchets-
// manifest.mjs derives it from the tree and --check compares.
let drift = '';
try {
  drift = execFileSync(process.execPath, [join(DIR, 'generate-ratchets-manifest.mjs')], {
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe'],
  });
} catch (error) {
  drift = String(error.stdout ?? '') + String(error.stderr ?? '');
  console.error(drift.trim());
  console.error(
    '\nFAIL: the ratchets manifest has drifted from the tree - run generate-ratchets-manifest.mjs --write in this commit.',
  );
  process.exit(1);
}
const manifest = JSON.parse(readFileSync(MANIFEST, 'utf8'));
const runnerSource = readFileSync(GATE_LIST, 'utf8');
const files = readdirSync(DIR).filter((f) => f.endsWith('.ratchet.json'));

const problems = [];
let entries = 0;
let pathEntries = 0;

for (const file of files) {
  const declared = manifest[file];
  if (!declared) {
    problems.push(
      `${file} is not declared in ratchets.json - an unowned ratchet is an allowance nobody re-measures`,
    );
    continue;
  }
  if (!runnerSource.includes(`'${declared.gate}'`)) {
    problems.push(`${file}: its owner ${declared.gate} is not in the runner's gate list`);
  }
  const ratchet = JSON.parse(readFileSync(join(DIR, file), 'utf8'));
  for (const key of Object.keys(ratchet)) {
    entries += 1;
    if (declared.shape === 'opaque') continue;
    const path = declared.shape === 'path-with-rule' ? key.slice(key.indexOf(':') + 1) : key;
    pathEntries += 1;
    if (!existsSync(join(REPO, path))) {
      problems.push(
        `${file}: "${key}" names a file that does not exist - an allowance for something gone`,
      );
    }
  }
}

if (argv.includes('--plant')) {
  entries += 1;
  problems.push(
    'planted.ratchet.json: "apps/web/src/does-not-exist.tsx" names a file that does not exist - PLANT',
  );
}

const zeroHitGates = Object.entries(manifest)
  .filter(([, v]) => v.zeroHitCheck)
  .map(([k]) => k);
const unit = `${files.length} ratchet file(s), ${entries} entries, ${pathEntries} of them naming a path`;
console.log(`  zero-hit check present in: ${zeroHitGates.join(', ') || 'none'}`);
for (const p of problems) console.error(`  ${p}`);

if (files.length === 0 || entries === 0) {
  console.error(`FAIL check:ratchet-hygiene: NOT RUN - nothing was measured (${unit})`);
  process.exit(2);
}
if (problems.length) {
  console.error(`\nFAIL: ${problems.length} ratchet hygiene problem(s). ${unit}.`);
  process.exit(1);
}
console.log(`ratchet-hygiene: OK - ${unit}.`);
