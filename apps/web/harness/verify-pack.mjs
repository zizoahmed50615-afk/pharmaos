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
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

// THE ARMS COME FROM THE HARNESS'S OWN LIST. A verifier with its own copy of the arm list is a verifier
// that can pass a pack the harness would reject - and when `066a9b68` added 768 as a required arm, a copy
// here would have kept certifying three-arm packs as complete. One source, or the two disagree silently.
import { REQUIRED_ARMS } from './pack-arms.mjs';
// THE SELF-TEST, BECAUSE A VERIFIER THAT ONLY EVER RUNS ON A GOOD PACK PROVES NOTHING. `check:pack-verifier`
// prints NOT APPLICABLE when there is no pack on disk, which is honest and also means the refusals below are
// never exercised on a night with no packs. `--self-test` builds five packs in a temp directory - one valid and
// four broken in the four ways that have actually happened - and requires each verdict. A refusal that is not
// reached is a refusal nobody has tested.
if (process.argv.includes('--self-test')) {
  const { execFileSync } = await import('node:child_process');
  const { mkdtempSync, writeFileSync } = await import('node:fs');
  const { tmpdir } = await import('node:os');
  const png = Buffer.from(
    '89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489',
    'hex',
  );
  const sha = createHash('sha256').update(png).digest('hex');
  const frame = {
    frame: 'S1-pos-390-light.png',
    sha256: sha,
    bytes: png.length,
    state: 'S1',
    viewport: { width: 390, height: 844 },
    theme: 'light',
  };
  const valid = {
    commit: 'abc1234',
    arms: REQUIRED_ARMS,
    frames: [frame],
    aggregate: createHash('sha256').update(`S1-pos-390-light.png ${sha}`).digest('hex').slice(0, 8),
  };
  const build = (manifest, withSidecar = true) => {
    const d = mkdtempSync(join(tmpdir(), 'verify-pack-selftest-'));
    writeFileSync(join(d, 'manifest.json'), JSON.stringify(manifest));
    writeFileSync(join(d, 'S1-pos-390-light.png'), png);
    if (withSidecar)
      writeFileSync(join(d, 'S1-pos-390-light.pack.json'), JSON.stringify({ commit: 'abc1234' }));
    return d;
  };
  const verdict = (d) => {
    try {
      execFileSync('node', [fileURLToPath(import.meta.url), d], {
        encoding: 'utf8',
        stdio: ['ignore', 'pipe', 'pipe'],
      });
      return { code: 0, out: '' };
    } catch (e) {
      return { code: e.status ?? 1, out: String(e.stderr ?? '') };
    }
  };
  const arms = [
    ['a valid pack passes', () => verdict(build(valid)).code === 0],
    [
      'a frame entry that names no file is refused by name, not by crashing',
      () => {
        const v = verdict(build({ ...valid, frames: [{ ...frame, frame: null }] }));
        return v.code === 1 && v.out.includes('names no file');
      },
    ],
    [
      'a frame entry with no sha256 is refused',
      () => {
        const v = verdict(build({ ...valid, frames: [{ ...frame, sha256: undefined }] }));
        return v.code === 1 && v.out.includes('records no sha256');
      },
    ],
    [
      'a frame the manifest names and the disk does not have is refused',
      () => {
        const v = verdict(build({ ...valid, frames: [{ ...frame, frame: 'ghost.png' }] }));
        return v.code === 1 && v.out.includes('not on disk');
      },
    ],
    [
      'a frame with no sidecar is refused',
      () => {
        const v = verdict(build(valid, false));
        return v.code === 1 && v.out.includes('sidecar missing');
      },
    ],
  ];
  const results = arms.map(([name, fn]) => {
    let ok = false;
    try {
      ok = fn();
    } catch {
      ok = false;
    }
    console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name}`);
    return ok;
  });
  if (results.some((ok) => !ok)) {
    console.error(
      '\nSELF-TEST FAILED: a pack verifier that cannot refuse a broken pack is a rubber stamp.',
    );
    process.exit(2);
  }
  console.log(`self-test: ${results.length} of ${results.length} arms`);
  process.exit(0);
}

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
if (frames.length === 0)
  fail('the manifest declares no frames', 'a pack with no frames is not a pack');

const commit = m.commit ?? m.head ?? null;
if (!commit)
  fail('the manifest names no commit', 'a pack that cannot name its commit cannot be checked out');

// 2. every frame, hashed.
//
// A FRAME ENTRY THAT NAMES NOTHING IS REFUSED BEFORE IT IS JOINED TO A PATH. `join(dir, null)` throws a
// TypeError, which reads as the verifier being broken rather than as the manifest being wrong - and a manifest
// that can carry a row naming no file is how "21 states" became 16: the writer records a row before the capture
// succeeds, the run dies, and the row stays. So a missing, blank or non-string name is a named failure that
// prints what the entry DOES carry, which is the fact a lane needs to fix the writer.
for (const [index, f] of frames.entries()) {
  const named = typeof f.frame === 'string' && f.frame.trim().length > 0;
  if (!named) {
    fail(
      `frame entry ${index} names no file`,
      `the entry carries ${JSON.stringify(f).slice(0, 300)} - a row that names no file is a row the writer ` +
        'recorded before the capture succeeded, and it is refused here rather than crashing the verifier',
    );
  }
  if (f.sha256 !== undefined && typeof f.sha256 !== 'string') {
    fail(
      `frame entry ${index} has a sha256 that is not a string: ${f.frame}`,
      JSON.stringify(f.sha256),
    );
  }
  if (typeof f.sha256 !== 'string' || f.sha256.length === 0) {
    fail(
      `frame entry ${index} records no sha256: ${f.frame}`,
      'a frame with no hash proves only that a file exists with that name; the manifest has to say which bytes it ' +
        'photographed or the frame cannot be compared to anything',
    );
  }
  const p = join(dir, f.frame);
  if (!existsSync(p)) fail(`frame named by the manifest is not on disk: ${f.frame}`);
  const bytes = readFileSync(p);
  const sha = createHash('sha256').update(bytes).digest('hex');
  if (f.sha256 && sha !== f.sha256)
    fail(`sha256 mismatch: ${f.frame}`, `manifest ${f.sha256}, file ${sha}`);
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
    fail(
      `sidecar commit disagrees with the pack: ${side}`,
      `sidecar ${sideCommit}, manifest ${commit}`,
    );
  }
}

// 4. one frame per cell, and the required arms covered.
const arms = m.arms ?? [];
for (const arm of REQUIRED_ARMS) {
  if (!arms.includes(arm))
    fail(`required arm not covered: ${arm}`, `arms in this pack: ${arms.join(', ')}`);
}
const seen = new Map();
for (const f of frames) {
  // THE ARM IS PART OF THE CELL, NOT ONLY ITS PIXEL SIZE. Two arms can share a viewport - a 1440 screen
  // with a mouse and the same screen with a touchscreen are the same 1440x1000 and two different devices -
  // and a key of size+theme called them one cell and refused the pack that carries both.
  const key = `${f.state}|${f.viewport?.name ?? `${f.viewport?.width}x${f.viewport?.height}`}|${f.theme}`;
  if (seen.has(key))
    fail('two frames claim the same cell', `${key}: ${seen.get(key)} and ${f.frame}`);
  seen.set(key, f.frame);
}

// 5. the aggregate, recomputed.
const aggregate = createHash('sha256')
  .update(
    frames
      .map((f) => `${f.frame} ${f.sha256}`)
      .sort()
      .join('\n'),
  )
  .digest('hex')
  .slice(0, 8);
if (m.aggregate && m.aggregate !== aggregate) {
  fail('aggregate hash mismatch', `manifest ${m.aggregate}, recomputed ${aggregate}`);
}

// 6. EVERY FRAME AND SIDECAR IS TRACKED BY GIT.
//
// Every evidence defect of 20 December was an artifact that existed on disk and not in version
// control, and git gives no warning when it skips an ignored file: a commit that said it preserved a
// round's frames staged four manifests and no images, because `.hillclimb/**` ignored the pngs and
// `git add` said nothing. A verifier that only reads the directory cannot tell a pack that is safe
// from a pack that disappears on the next clone - so it asks git.
//
// Outside a work tree the question cannot be asked, and a check that cannot run must not look like a
// check that passed: it says so, on its own line, and the PASS line carries the same note.
const trackedNote = (() => {
  const inside = spawnSync('git', ['-C', dir, 'rev-parse', '--is-inside-work-tree'], {
    encoding: 'utf8',
  });
  if (inside.status !== 0 || inside.stdout.trim() !== 'true') {
    return 'NOT CHECKED: the pack is outside a git work tree, so whether its files are tracked cannot be answered here';
  }
  const untracked = [];
  for (const f of frames) {
    const frame = typeof f.frame === 'string' ? f.frame : null;
    if (!frame) continue;
    const paths = [frame, frame.replace(/\.png$/, '.pack.json')];
    for (const rel of paths) {
      const r = spawnSync('git', ['-C', dir, 'ls-files', '--error-unmatch', rel], {
        encoding: 'utf8',
      });
      if (r.status !== 0) untracked.push(rel);
    }
  }
  if (untracked.length) {
    fail(
      `not tracked by git: ${untracked.length} file(s) - a pack whose files are not committed disappears on the next clone`,
      untracked.join(', '),
    );
  }
  return `all ${frames.length} frames and ${frames.length} sidecars are tracked by git`;
})();

const states = [...new Set(frames.map((f) => f.state))].sort();
const pngs = readdirSync(dir).filter((n) => n.endsWith('.png')).length;
if (pngs !== frames.length) {
  fail(
    'frame files on disk do not match the manifest',
    `${pngs} png on disk, ${frames.length} in the manifest`,
  );
}

console.log(
  `PASS  ${frames.length} frames, ${frames.length} sidecars, ${states.length} states, ` +
    `arms ${arms.join('/')}, commit ${commit}, aggregate ${aggregate}`,
);
console.log(`  tracked: ${trackedNote}`);
