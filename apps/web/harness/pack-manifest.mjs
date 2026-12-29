#!/usr/bin/env node
/**
 * THE MANIFEST GENERATOR, IN THE REPOSITORY.
 *
 * Every pack this programme produced before this file came from a generator that lived in one
 * sandbox and was never committed. That is why four pack-integrity defects of one night all lived
 * in fields a generator writes and nobody re-derives: a PACK.md whose "what changed" described an
 * earlier set, a manufacturer paragraph no chip counted, a state_matrix listing another set's
 * states, manifests carrying no tree. An artifact produced by something outside the version control
 * that describes it looks complete while being unable to answer its own question.
 *
 * SO EVERY FIELD HERE IS DERIVED FROM THE PACK DIRECTORY - the frames and sidecars that are actually
 * present - and nothing is passed in as prose. The rule that follows from it:
 *
 *   A FIELD THAT CANNOT BE DERIVED IS REFUSED, NEVER DEFAULTED.
 *
 * A generator that quietly writes set16's sentences into a set17 pack is worse than the gap it
 * fills: it is a defect factory that looks like infrastructure. So this exits non-zero and names
 * every offender at once rather than writing a manifest with a plausible sentence in it.
 *
 * usage: node harness/pack-manifest.mjs [pack-dir]     (defaults to the current directory)
 * writes: <pack-dir>/manifest.json
 * then:   node harness/verify-pack.mjs <pack-dir>      (must pass; this file does not judge content)
 *
 * Derived: commit, tree, build, capturedAt (range), arms, frames (name, sha256, bytes, state, arm,
 * viewport, theme, pointerRule), state_matrix, aggregate, note, build_note.
 * Refused: a frame with no sidecar, a sidecar that does not parse, a sidecar with no commit or no
 * tree, sidecars that disagree about commit or tree, a frame whose theme/viewport/pointer cannot be
 * read, and an empty pack.
 */
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

import { ARM_WIDTHS } from './pack-arms.mjs';

const dir = process.argv[2] ?? process.cwd();
const problems = [];
const refuse = (what, why) => problems.push(`${what}: ${why}`);

if (!existsSync(dir)) {
  console.error(`pack-manifest: no such directory: ${dir}`);
  process.exit(1);
}

const pngs = readdirSync(dir)
  .filter((f) => f.endsWith('.png'))
  .sort();
if (pngs.length === 0) {
  console.error(`pack-manifest: no frames in ${dir} - an empty pack has nothing to describe`);
  process.exit(1);
}

// THE ARM IS READ FROM THE FRAME'S OWN NAME and then held against the sidecar's width and pointer.
// The name carries it (`<state>-<page>-<arm>-<theme>.png`, the label every reader already parses) and
// the width alone cannot: 1440 is both `desktop` and `desktop-coarse`, and collapsing the two is how a
// pack ends up with two frames claiming one cell. A width is not a device class.
const armFromName = (name) => {
  const tokens = name.replace(/\.png$/, '').split('-');
  const body = tokens.slice(0, -1); // the theme is the last token; the arm is the longest suffix that names one
  for (let i = 0; i < body.length; i += 1) {
    const candidate = body.slice(i).join('-');
    if (candidate in ARM_WIDTHS) return candidate;
  }
  return null;
};
// WHICH POINTER AN ARM IS SHOT UNDER, the harness's own rule: a finger on the narrow, the small and
// the tablet, and the hybrid till's `desktop-coarse`; a pointer on `mid` and `desktop`.
const FINGER_ARMS = new Set(['small', 'narrow', 'tablet', 'desktop-coarse']);
const pointerForArm = (arm) => (FINGER_ARMS.has(arm) ? 'coarse' : 'fine');

const frames = [];
for (const png of pngs) {
  const side = png.replace(/\.png$/, '.pack.json');
  const sidePath = join(dir, side);
  if (!existsSync(sidePath)) {
    refuse(png, `no sidecar ${side} - a frame without its measurement is a picture, not evidence`);
    continue;
  }
  let s;
  try {
    s = JSON.parse(readFileSync(sidePath, 'utf8'));
  } catch (e) {
    refuse(side, `does not parse (${e.message})`);
    continue;
  }
  const prov = s.provenance ?? {};
  const commit = s.commit ?? prov.commit ?? null;
  const tree = s.tree ?? prov.tree ?? null;
  if (!commit) refuse(side, 'records no commit');
  if (!tree) refuse(side, 'records no tree');
  const theme = s.theme ?? null;
  const viewport = s.viewport ?? null;
  if (!theme) refuse(side, 'records no theme');
  if (!viewport || !viewport.width) refuse(side, 'records no viewport');
  const pointerRule = s.pointerRule ?? null;
  if (!pointerRule) refuse(side, 'records no pointerRule');
  if (problems.length) continue;
  const arm = armFromName(png);
  if (!arm) {
    refuse(
      png,
      `names no arm the harness declares (${Object.entries(ARM_WIDTHS)
        .map(([a, w]) => `${a}=${w}`)
        .join(', ')})`,
    );
    continue;
  }
  if (Number(ARM_WIDTHS[arm]) !== Number(viewport.width)) {
    refuse(png, `is named ${arm} (${ARM_WIDTHS[arm]}) but was shot at ${viewport.width}`);
    continue;
  }
  if (pointerForArm(arm) !== pointerRule) {
    refuse(
      png,
      `is the ${arm} arm, which is shot under a ${pointerForArm(arm)} pointer, but its sidecar records ${pointerRule}`,
    );
    continue;
  }
  // THE STATE IS THE FRAME'S OWN NAME, first token, because the sidecar does not always carry one
  // and a state invented from a list would be exactly the defaulting this file refuses.
  const state = s.state ?? png.split('-')[0];
  const bytes = s.files?.frame?.bytes ?? null;
  const sha256 = s.files?.frame?.sha256 ?? null;
  if (!bytes || !sha256) refuse(side, 'records no frame bytes/sha256');
  frames.push({
    frame: png,
    sha256,
    bytes,
    state,
    arm,
    // THE VIEWPORT'S NAME IS THE ARM, because verify-pack keys a cell on it: two arms share a size
    // (1440 mouse and 1440 touch) and a key of size+theme calls them one cell.
    viewport: { name: arm, width: viewport.width, height: viewport.height },
    theme,
    pointerRule,
    capturedAt: s.capturedAt ?? null,
    commit,
    tree,
    build: prov.buildMode ?? null,
  });
}

if (problems.length) {
  console.error(`pack-manifest: REFUSING to write a manifest for ${dir}`);
  for (const p of problems) console.error(`  ${p}`);
  console.error('A field that cannot be derived is refused, not defaulted.');
  process.exit(1);
}

// ONE PACK IS ONE TREE AND ONE COMMIT. Two of either means the frames were shot from different
// sources and the manifest would have to pick one - which is the lie this file exists to prevent.
const uniq = (xs) => [...new Set(xs)];
const commits = uniq(frames.map((f) => f.commit));
const trees = uniq(frames.map((f) => f.tree));
if (commits.length > 1) {
  console.error(
    `pack-manifest: REFUSING - the frames were shot from ${commits.length} commits: ${commits.join(', ')}`,
  );
  process.exit(1);
}
if (trees.length > 1) {
  console.error(
    `pack-manifest: REFUSING - the frames were shot from ${trees.length} trees: ${trees.join(', ')}`,
  );
  process.exit(1);
}

const arms = uniq(frames.map((f) => f.arm)).sort();
const captured = frames
  .map((f) => f.capturedAt)
  .filter(Boolean)
  .sort();
const state_matrix = {};
for (const f of frames) {
  state_matrix[f.state] ??= {};
  state_matrix[f.state][f.arm] ??= {};
  state_matrix[f.state][f.arm][f.theme] = (state_matrix[f.state][f.arm][f.theme] ?? 0) + 1;
}

// THE AGGREGATE IS THE ONE verify-pack.mjs recomputes: "<name> <sha>" in name order, sliced to 8.
const aggregate = createHash('sha256')
  .update(frames.map((f) => `${f.frame} ${f.sha256}`).join('\n'))
  .digest('hex')
  .slice(0, 8);

const manifest = {
  commit: commits[0],
  tree: trees[0],
  build: uniq(frames.map((f) => f.build).filter(Boolean)).join(',') || null,
  capturedAt: captured.length ? { first: captured[0], last: captured[captured.length - 1] } : null,
  arms,
  frames: frames.map(
    ({ commit: _commit, tree: _tree, build: _build, capturedAt: _capturedAt, ...rest }) => rest,
  ),
  state_matrix,
  aggregate,
  // NOTE AND BUILD NOTE ARE COMPOSED FROM THE NUMBERS ABOVE, not written by hand. There is no free
  // prose field in this manifest on purpose: a sentence nobody re-derives is how "what changed" ends
  // up describing the previous set.
  note:
    `${frames.length} frame(s) from commit ${commits[0]} tree ${trees[0]}, ` +
    `${Object.keys(state_matrix).length} state(s) across arms ${arms.join('/')}, ` +
    `themes ${uniq(frames.map((f) => f.theme))
      .sort()
      .join('/')}, ` +
    `pointers ${uniq(frames.map((f) => f.pointerRule))
      .sort()
      .join('/')}.`,
  build_note: captured.length
    ? `captured ${captured[0]} .. ${captured[captured.length - 1]}`
    : 'captured times not recorded by the sidecars',
  generated_by: 'node harness/pack-manifest.mjs',
};

writeFileSync(join(dir, 'manifest.json'), `${JSON.stringify(manifest, null, 2)}\n`);

// PACK.md IS A RENDERING, NOT A DOCUMENT. The stale "what changed" paragraph and the manufacturer
// sentence no chip counted were both prose a human kept beside numbers a script derived, and the
// prose drifted because nothing compared it. There is no hand-written section here at all: every
// line is a field of manifest.json, so a reader can check the page against the manifest and a lane
// with something to say that is not in the numbers says it in docs/design-rounds/, which carries its
// own date and its own tree and cannot be mistaken for the pack's account of itself.
const md = [];
md.push('# Pack', '');
md.push(
  'Rendered from `manifest.json` by `harness/pack-manifest.mjs`. Do not edit: regenerate.',
  '',
);
md.push('| | |', '| --- | --- |');
md.push(`| commit | \`${manifest.commit}\` |`);
md.push(`| tree | \`${manifest.tree}\` |`);
md.push(`| build | ${manifest.build ?? 'not recorded by the sidecars'} |`);
md.push(
  `| captured | ${manifest.capturedAt ? `${manifest.capturedAt.first} .. ${manifest.capturedAt.last}` : 'not recorded'} |`,
);
md.push(`| frames | ${manifest.frames.length} |`);
md.push(`| arms | ${manifest.arms.join(', ')} |`);
md.push(
  `| themes | ${uniq(manifest.frames.map((f) => f.theme))
    .sort()
    .join(', ')} |`,
);
md.push(
  `| pointers | ${uniq(manifest.frames.map((f) => f.pointerRule))
    .sort()
    .join(', ')} |`,
);
md.push(`| aggregate | \`${manifest.aggregate}\` |`);
md.push('');
md.push('## States', '');
md.push('| state | ' + manifest.arms.join(' | ') + ' |');
md.push('| --- |' + manifest.arms.map(() => ' --- |').join(''));
for (const [state, byArm] of Object.entries(manifest.state_matrix)) {
  const cells = manifest.arms.map((arm) => {
    const themes = byArm[arm];
    return themes
      ? Object.entries(themes)
          .sort()
          .map(([theme, n]) => `${theme}${n > 1 ? ` x${n}` : ''}`)
          .join(', ')
      : '';
  });
  md.push(`| ${state} | ${cells.join(' | ')} |`);
}
md.push('');
md.push('## Frames', '');
md.push('| frame | arm | viewport | theme | pointer | bytes | sha256 |');
md.push('| --- | --- | --- | --- | --- | --- | --- |');
for (const f of manifest.frames) {
  md.push(
    `| ${f.frame} | ${f.arm} | ${f.viewport.width}x${f.viewport.height} | ${f.theme} | ${f.pointerRule} | ${f.bytes} | \`${String(f.sha256).slice(0, 12)}\` |`,
  );
}
md.push('');
writeFileSync(join(dir, 'PACK.md'), `${md.join('\n')}\n`);
console.log(`pack-manifest: wrote ${join(dir, 'manifest.json')}`);
console.log(`  ${manifest.note}`);
console.log(`  PACK.md rendered from the same fields`);
console.log(`  aggregate ${aggregate}; verify with: node harness/verify-pack.mjs ${dir}`);
