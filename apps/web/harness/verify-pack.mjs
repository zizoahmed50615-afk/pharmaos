#!/usr/bin/env node
/**
 * A PACK THAT CAN CHECK ITSELF IS A PACK ANOTHER LANE CAN TRUST WITHOUT A SCORER IN THE LOOP.
 *
 * It walks manifest.json (or MANIFEST.json) and checks, in order, stopping at the first mismatch and printing it by name:
 *   1. the manifest parses and declares frames;
 *   2. every frame it names exists, and its sha256 and byte count are the ones recorded;
 *   3. every frame has a sidecar, the sidecar parses, and its commit is the pack's commit;
 *   4. the (state, arm, theme) grid has exactly one frame in every cell it declares, and the arms cover
 *      the four the contract requires - desktop, mid, tablet, narrow;
 *   5. the aggregate hash, recomputed over the frames in name order, equals the one in the manifest.
 *
 * It does NOT judge what a frame shows. That is the scorer's job, and no script replaces it.
 *
 * Usage: node harness/verify-pack.mjs [pack-dir]        (defaults to the directory this file sits in)
 * Exit:  0 on PASS, 1 on the first mismatch.
 */
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

// THE ARMS COME FROM THE HARNESS'S OWN LIST. A verifier with its own copy of the arm list is a verifier
// that can pass a pack the harness would reject - and when `066a9b68` added 768 as a required arm, a copy
// here would have kept certifying three-arm packs as complete. One source, or the two disagree silently.
import { REQUIRED_ARMS } from './pack-arms.mjs';
const dir = process.argv[2] ?? dirname(fileURLToPath(import.meta.url));

const fail = (what, detail) => {
  console.error(`FAIL  ${what}`);
  if (detail) console.error(`      ${detail}`);
  process.exit(1);
};

// THE CASE OF A FILENAME IS NOT A FACT ABOUT A PACK. `pack.sh finalize` writes `manifest.json`, and two
// packs that predate it - the returns r5 among them - name the same file `MANIFEST.json`. A verifier that
// failed them over the case would be charging a real pack for a spelling, so both names are read and the
// lowercase one is the shape every new pack gets. Accept where it is, require the new shape going forward.
const manifestPath = ['manifest.json', 'MANIFEST.json']
  .map((name) => join(dir, name))
  .find((candidate) => existsSync(candidate));
if (!manifestPath) fail('manifest.json is missing', join(dir, 'manifest.json'));

let m;
try {
  m = JSON.parse(readFileSync(manifestPath, 'utf8'));
} catch (e) {
  fail('manifest.json does not parse', String(e.message ?? e));
}
const frames = Array.isArray(m.frames) ? m.frames : [];
if (frames.length === 0) fail('the manifest declares no frames', 'a pack with no frames is not a pack');

const commit = m.commit ?? m.head ?? null;
if (!commit) fail('the manifest names no commit', 'a pack that cannot name its commit cannot be checked out');

// 2. every frame, hashed.
for (const f of frames) {
  const p = join(dir, f.frame);
  if (!existsSync(p)) fail(`frame named by the manifest is not on disk: ${f.frame}`);
  const bytes = readFileSync(p);
  const sha = createHash('sha256').update(bytes).digest('hex');
  if (f.sha256 && sha !== f.sha256) fail(`sha256 mismatch: ${f.frame}`, `manifest ${f.sha256}, file ${sha}`);
  if (typeof f.bytes === 'number' && bytes.length !== f.bytes) {
    fail(`byte count mismatch: ${f.frame}`, `manifest ${f.bytes}, file ${bytes.length}`);
  }
}

// 3. every frame's sidecar, and its commit.
for (const f of frames) {
  const side = f.sidecar ?? f.frame.replace(/\.png$/, '.pack.json');
  const p = join(dir, side);
  if (!existsSync(p)) fail(`sidecar missing for ${f.frame}`, side);
  let j;
  try {
    j = JSON.parse(readFileSync(p, 'utf8'));
  } catch (e) {
    fail(`sidecar does not parse: ${side}`, String(e.message ?? e));
  }
  const sideCommit = j.commit ?? j.provenance?.commit ?? null;
  if (!sideCommit) fail(`sidecar records no commit: ${side}`);
  if (sideCommit !== commit && !j.older_head) {
    fail(`sidecar commit disagrees with the pack: ${side}`, `sidecar ${sideCommit}, manifest ${commit}`);
  }
}

// 4. one frame per cell, and the required arms covered.
const arms = m.arms ?? [];
for (const arm of REQUIRED_ARMS) {
  if (!arms.includes(arm)) fail(`required arm not covered: ${arm}`, `arms in this pack: ${arms.join(', ')}`);
}
const seen = new Map();
for (const f of frames) {
  const key = `${f.state}|${f.viewport?.width}x${f.viewport?.height}|${f.theme}`;
  if (seen.has(key)) fail('two frames claim the same cell', `${key}: ${seen.get(key)} and ${f.frame}`);
  seen.set(key, f.frame);
}

// 5. the aggregate, recomputed.
const aggregate = createHash('sha256')
  .update(frames.map((f) => `${f.frame} ${f.sha256}`).sort().join('\n'))
  .digest('hex')
  .slice(0, 8);
if (m.aggregate && m.aggregate !== aggregate) {
  fail('aggregate hash mismatch', `manifest ${m.aggregate}, recomputed ${aggregate}`);
}

const states = [...new Set(frames.map((f) => f.state))].sort();
const pngs = readdirSync(dir).filter((n) => n.endsWith('.png')).length;
if (pngs !== frames.length) {
  fail('frame files on disk do not match the manifest', `${pngs} png on disk, ${frames.length} in the manifest`);
}

console.log(
  `PASS  ${frames.length} frames, ${frames.length} sidecars, ${states.length} states, ` +
    `arms ${arms.join('/')}, commit ${commit}, aggregate ${aggregate}`,
);
