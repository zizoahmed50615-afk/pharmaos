#!/usr/bin/env node
/**
 * THE PACK'S README, GENERATED FROM THE PACK'S OWN MANIFEST.
 *
 * A pack that describes itself in numbers typed by hand is a pack whose description can disagree with what it
 * ships. Three lanes proved it in one night: a README saying "13 keys on all 30 frames, 18 setup frames" over a
 * pack of 40 and 24; a README pointing at a run directory from a commit that appears zero times in the
 * manifest; a README carrying aggregate hash 41a7c2f1 while the manifest and the verifier both said 04de6af2.
 * The fix is not a careful editor, it is a generator: every count, path, commit and gate file below is read out
 * of `manifest.json`, and a sentence that cannot be derived from the manifest does not go in.
 *
 * THE ONE SECTION IT WILL NOT WRITE is what each set of frames shows. That is a judgement about the pictures and
 * it is not in the manifest, so the generator emits the heading and a line saying it was written by hand - the
 * difference between derived and written is visible in the file instead of being inferred by a reader who
 * trusts everything above it.
 *
 * THE SCHEMA IT READS, because a lane whose manifest predates it gets a refusal that reads as a bug:
 *   frames[].state    string   the state's name, as the harness declares it
 *   frames[].theme    string   'light' | 'dark'
 *   frames[].viewport { width: number, height: number }   NOT a name string - a name cannot be a cell
 *   frames[].source   string   the path the frame was written to; its directory is the run directory
 * SIDECARS: `state` may be a plain string or `{ name }` - both are read, because the lanes' sidecars carry
 * the string and a tidy-up that required the object would blank every row. The state is NEVER parsed out of a
 * file name: a query-variant name is `<state>-<page>-<query>-<shape>-<theme>`, so a parser guesses wrong on
 * exactly the states that have a query.
 *
 * A frame without a numeric viewport.width or viewport.height is refused BY NAME, before the cell check,
 * because the cell check would report the schema mismatch as "duplicate cells" and cost a lane a round.
 *
 * Usage: node harness/pack-readme.mjs <pack-dir>     (reads <pack-dir>/manifest.json, writes README.md)
 */
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const args = process.argv.slice(2);
const flagValue = (name) => {
  const at = args.indexOf(name);
  return at === -1 ? null : (args[at + 1] ?? null);
};
const dir = args.find((a, i) => !a.startsWith('--') && args[i - 1] !== '--packs');
if (!dir) {
  console.error('usage: node harness/pack-readme.mjs <pack-dir> [--packs <glob>]');
  process.exit(2);
}
// A PACK IS OFTEN SPLIT. The purchases pack is 108 frames from 18 run directories, and its sidecars are not
// beside the frames at all - they are written per state into a pack directory, `packs/*.pack.json` against
// `frames/*.png`, and the manifest's `pack` field is the only link between a picture and the sidecar that
// measured it. A generator that requires the sidecar beside the frame finds none of them and prints zero
// measured counts over 108 frames, which reads as a clean pack.
const packsPattern = flagValue('--packs');
const expandGlob = (pattern) => {
  if (!pattern) return [];
  if (!pattern.includes('*')) return [pattern];
  const slash = pattern.lastIndexOf('/');
  const base = slash === -1 ? '.' : pattern.slice(0, slash);
  const tail = pattern.slice(slash + 1);
  const re = new RegExp(
    `^${tail
      .split('*')
      .map((part) => part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
      .join('.*')}$`,
  );
  try {
    return readdirSync(base)
      .filter((name) => re.test(name))
      .map((name) => join(base, name))
      .sort();
  } catch {
    return [];
  }
};
const manifestPath = join(dir, 'manifest.json');
if (!existsSync(manifestPath)) {
  console.error(`no manifest at ${manifestPath}`);
  process.exit(2);
}
const m = JSON.parse(readFileSync(manifestPath, 'utf8'));
const frames = m.frames ?? [];
if (!frames.length) {
  console.error(
    `${manifestPath} declares no frames - a README generated from nothing would describe nothing`,
  );
  process.exit(2);
}

// THE SCHEMA FIRST. A manifest carrying `viewport: 'desktop'` produced cell keys of
// `roles/undefinedxundefined/dark` and the duplicate-cell refusal fired with "12 cell(s) carry more than one
// frame" - correct, and read by the lane as a generator bug. A refusal that misdiagnoses costs a round.
const badViewport = frames.filter(
  (f) =>
    !f.viewport || typeof f.viewport.width !== 'number' || typeof f.viewport.height !== 'number',
);
if (badViewport.length) {
  console.error(
    `REFUSING: ${badViewport.length} frame(s) do not carry a viewport of { width, height } numbers - the manifest ` +
      `schema is frames[].viewport = { width: number, height: number }. Example: ${JSON.stringify(badViewport[0]?.viewport ?? null)}. ` +
      'A viewport NAME cannot be a cell: two frames under one name would collide in the cell check and read as duplicates.',
  );
  process.exit(2);
}

const states = [...new Set(frames.map((f) => f.state))].filter(Boolean).sort();
const themes = [...new Set(frames.map((f) => f.theme))].filter(Boolean).sort();
// GROUPED BY VIEWPORT WIDTH, WITH THE HEIGHTS NOTED. A pack shot at 1440x1000 and 1440x2600 is one viewport
// and one tall state, and a flat list of eight sizes reads as eight widths.
const byWidth = new Map();
for (const f of frames) {
  const w = f.viewport.width;
  if (!byWidth.has(w)) byWidth.set(w, new Set());
  byWidth.get(w).add(f.viewport.height);
}
const viewportLine = [...byWidth]
  .sort((a, b) => a[0] - b[0])
  .map(([w, heights]) => {
    const list = [...heights].sort((a, b) => a - b);
    return list.length === 1 ? `${w}x${list[0]}` : `${w} (heights ${list.join(', ')})`;
  })
  .join(', ');
const byState = states.map((s) => `${frames.filter((f) => f.state === s).length} ${s}`);
const runDirs = [
  ...new Set(
    frames
      .map((f) =>
        String(f.source ?? '')
          .split('/')
          .slice(0, -1)
          .join('/'),
      )
      .filter(Boolean),
  ),
].sort();
const gatesDir = join(dir, 'gates');
const gateFiles = existsSync(gatesDir) ? readdirSync(gatesDir).sort() : [];
const keys = m.provenance?.keys_every_frame ?? [];
const someKeys = m.provenance?.keys_some_frames ?? {};

// TWO FRAMES IN ONE CELL IS A MATRIX THAT DOES NOT ADD UP, and a README should refuse to describe it rather
// than print a frame count over a set that double-counts.
const cells = new Map();
for (const f of frames) {
  const key = `${f.state}/${f.viewport?.width}x${f.viewport?.height}/${f.theme}`;
  cells.set(key, (cells.get(key) ?? 0) + 1);
}
const duplicated = [...cells].filter(([, n]) => n > 1);
if (duplicated.length) {
  console.error(
    `REFUSING: ${duplicated.length} cell(s) carry more than one frame (${duplicated
      .slice(0, 5)
      .map(([cell, n]) => `${cell} x${n}`)
      .join(', ')}) - two frames in one cell is a matrix that does not add up`,
  );
  process.exit(1);
}

const lines = [];
lines.push(
  `<!-- generated by harness/pack-readme.mjs from manifest.json at ${m.commit ?? '(no commit)'} - do not edit the derived sections by hand -->`,
);
lines.push('');
lines.push(`# Pack: ${m.section ?? m.title ?? dir.split('/').filter(Boolean).pop()}`);
lines.push('');
lines.push(
  `Commit \`${m.commit ?? '(none)'}\`${m.tree ? `, tree \`${m.tree}\`` : ''}${m.branch ? `, branch \`${m.branch}\`` : ''}.`,
);
lines.push('');
lines.push('## What this pack contains, read out of its own manifest');
lines.push('');
lines.push(`- **${frames.length} frames**: ${byState.join(', ') || 'no states named'}.`);
lines.push(
  `- **Viewports**: ${viewportLine || 'none recorded'}; themes ${themes.join(', ') || 'none recorded'}.`,
);
lines.push('- **One file per state, width and theme**: yes, no cell carries two frames.');
lines.push(`- **Run directories** (${runDirs.length}):`);
for (const r of runDirs) lines.push(`  - \`${r}\``);
if (keys.length || Object.keys(someKeys).length) {
  lines.push(
    `- **tEXt in the files**: ${keys.length} keys on every frame${keys.length ? ` (${keys.join(', ')})` : ''}` +
      (Object.keys(someKeys).length
        ? `, plus ${Object.entries(someKeys)
            // A COUNT AND A DESCRIPTION ARE DIFFERENT THINGS. A manifest that describes a key instead of
            // counting it produced "plus Query on names which setup state the frame is (…) frame(s)".
            .map(([k, v]) =>
              typeof v === 'number' ? `\`${k}\` on ${v} frame(s)` : `\`${k}\` (${String(v)})`,
            )
            .join(', ')}.`
        : '.'),
  );
}
lines.push(
  `- **Gates shipped**: ${gateFiles.length ? gateFiles.map((g) => `\`gates/${g}\``).join(', ') : 'none'}.`,
);
// THE SIDECARS MEASURE WHAT THE MANIFEST ONLY LISTS. A manifest names frames; a sidecar beside each frame
// carries what the pack's own instruments read on it - hit areas under the floor, the accessible-name source of
// every control, the declared exceptions and whether any matched nothing. Those are the numbers a reader
// otherwise has to open 108 JSON files to find, and they are derived, so they belong above the hand-written
// line like everything else.
const sidecarDir = join(dir, 'frames');
const besideFrames = existsSync(sidecarDir)
  ? readdirSync(sidecarDir)
      .filter((name) => name.endsWith('.json'))
      .map((name) => join(sidecarDir, name))
  : [];
const sidecarPaths = [...besideFrames, ...expandGlob(packsPattern)].filter(
  (path, index, all) => all.indexOf(path) === index,
);
const sidecarByName = new Map();
for (const path of sidecarPaths) {
  try {
    sidecarByName.set(path.split('/').pop(), JSON.parse(readFileSync(path, 'utf8')));
  } catch {
    // A sidecar that does not parse is the verifier's finding, not this generator's.
  }
}
// THE LINK IS THE MANIFEST'S OWN `pack` FIELD, then the frame's own name. A frame that names a sidecar the
// glob did not find is COUNTED and printed - a generator that silently measures 0 of 108 frames would report a
// clean pack over a set it never opened.
const sidecars = [];
const unmeasured = [];
// THE STATE COMES FROM THE AUTHORED SIDE, NEVER FROM THE FILE NAME. A query-variant state's name carries an
// extra segment - `<state>-<page>-<query>-<shape>-<theme>` - so a parser splitting on '-' finds the state and
// the page and then guesses, and it guesses wrong exactly on the states that have a query. So the state is
// read from the sidecar, then from the manifest's frame, and the name is never parsed.
const stateBySidecar = new Map();
for (const frame of frames) {
  const named = frame.pack ?? null;
  const guess = `${String(frame.file ?? '')
    .split('/')
    .pop()
    .replace(/\.(png|jpg)$/i, '')}.pack.json`;
  const record = (named && sidecarByName.get(named)) ?? sidecarByName.get(guess) ?? null;
  if (record) {
    sidecars.push(record);
    stateBySidecar.set(record, frame.state ?? null);
  } else {
    unmeasured.push(frame.file ?? named ?? '(unnamed frame)');
  }
}
if (sidecars.length) {
  const withHitAreas = sidecars.filter((sidecar) => sidecar?.hitAreas);
  const underFloor = withHitAreas.reduce(
    (total, sidecar) => total + (Number(sidecar.hitAreas.underFloor) || 0),
    0,
  );
  const accepted = withHitAreas.reduce(
    (total, sidecar) => total + (Number(sidecar.hitAreas.accepted) || 0),
    0,
  );
  const declared = withHitAreas.reduce(
    (total, sidecar) => total + (Number(sidecar.hitAreas.declared) || 0),
    0,
  );
  const nameSources = new Map();
  for (const sidecar of withHitAreas) {
    for (const control of sidecar.hitAreas.controls ?? []) {
      const source = control?.nameSource ?? 'unrecorded';
      nameSources.set(source, (nameSources.get(source) ?? 0) + 1);
    }
  }
  const unmatched = withHitAreas.flatMap((sidecar) => sidecar.hitAreas.unmatchedExceptions ?? []);
  // THE TOTAL ANSWERS "IS THIS PACK CLEAN"; THE TABLE ANSWERS "WHICH FRAME DO I OPEN", which is what a lane
  // actually does with it. One row per frame that measured a control under the floor, with the file name.
  const underFloorRows = withHitAreas
    .map((sidecar) => ({
      // THE FALLBACK IS LOAD-BEARING, NOT DEFENSIVE. Every purchases sidecar carries `state` as a plain
      // STRING (`jq '.state'` returns "POledger"), so a tidy-up that required the object shape would send all
      // 108 rows to '(unnamed state)'. The order is sidecar -> manifest frame -> unnamed; the file name is
      // never read, because a query-variant name cannot be parsed for its state.
      state:
        sidecar?.state?.name ?? sidecar?.state ?? stateBySidecar.get(sidecar) ?? '(unnamed state)',
      frame:
        String(sidecar?.capture ?? sidecar?.file ?? '')
          .split('/')
          .pop() || '(no capture recorded)',
      under: Number(sidecar.hitAreas.underFloor) || 0,
      accepted: Number(sidecar.hitAreas.accepted) || 0,
    }))
    .filter((row) => row.under > 0)
    .sort((a, b) => b.under - a.under);
  // THE FIELDS THE PURCHASES LANE'S GENERATOR READ AND MINE DID NOT, folded in after reading its 149 lines:
  // clipped text (its own count, not its length), bidi violations, horizontal overflow of the document, and
  // whether every sidecar records the same commit and tree. A manifest names frames; only the sidecars measure
  // them, which is why this section is worth more than the list above it.
  const clipped = sidecars.reduce((total, sidecar) => {
    const value = sidecar?.clippedText;
    if (value && typeof value === 'object') return total + (Number(value.count) || 0);
    return total + (Array.isArray(value) ? value.length : 0);
  }, 0);
  const bidi = sidecars.reduce(
    (total, sidecar) => total + (sidecar?.bidi?.violations ?? []).length,
    0,
  );
  const overflowing = sidecars.filter((sidecar) => {
    const doc = sidecar?.document ?? {};
    return Number(doc.scrollWidth ?? 0) > Number(doc.clientWidth ?? 0);
  }).length;
  const assertionsOk = sidecars.filter(
    (sidecar) => sidecar?.assertion?.measured?.ok === true,
  ).length;
  const sidecarCommits = [...new Set(sidecars.map((sidecar) => sidecar?.commit).filter(Boolean))];
  const sidecarTrees = [
    ...new Set(sidecars.map((sidecar) => sidecar?.provenance?.bundle?.sourceTree).filter(Boolean)),
  ];
  const dirty = [
    ...new Set(sidecars.map((sidecar) => sidecar?.dirty).filter((value) => value !== undefined)),
  ];
  lines.push('');
  lines.push('## Measured, from the sidecars this pack ships');
  lines.push('');
  lines.push(`- **Sidecars**: ${sidecars.length} of ${frames.length} frame(s) carry one.`);
  if (withHitAreas.length) {
    lines.push(
      `- **Hit areas**: ${underFloor} control(s) under the floor across ${withHitAreas.length} frame(s)` +
        (declared
          ? `, ${accepted} of them carrying a declared exception (${declared} declared)`
          : '') +
        '.',
    );
    lines.push(
      `- **Clipped text**: ${clipped} occurrence(s) across ${sidecars.length} sidecar(s).`,
    );
    // A NUMBER NOBODY CAN ACT ON IS DECORATION. The purchases lane refused to sum a per-frame exclusion count
    // and named the rule instead; the rule is kept here so the refusal survives the generator that made it.
    lines.push(
      '- **Excluded as screen-reader text**: not summed - a per-frame exclusion count is a property of the frame, and a sum of it is a number nobody can act on. The rule: a box of 1px or less in both directions is screen-reader text, clipped on purpose.',
    );
    lines.push(`- **Bidi violations**: ${bidi}.`);
    lines.push(
      `- **Frames whose document scrolls horizontally**: ${overflowing} of ${sidecars.length}.`,
    );
    lines.push(`- **Assertions measured ok**: ${assertionsOk} of ${sidecars.length}.`);
    if (sidecarCommits.length || sidecarTrees.length) {
      lines.push(
        `- **Sidecar provenance**: commit(s) ${sidecarCommits.join(', ') || 'none recorded'}; tree(s) ${
          sidecarTrees.map((tree) => String(tree).slice(0, 8)).join(', ') || 'none recorded'
        }; dirty ${dirty.length ? dirty.join(', ') : 'not recorded'}.`,
      );
    }
    lines.push(
      `- **Accessible names**: ${[...nameSources]
        .sort((a, b) => b[1] - a[1])
        .map(([source, n]) => `${n} from ${source}`)
        .join(', ')}.`,
    );
  }
  if (underFloorRows.length) {
    lines.push('');
    lines.push('| state | frame | under 44px | declared |');
    lines.push('| --- | --- | --- | --- |');
    for (const row of underFloorRows) {
      lines.push(`| ${row.state} | ${row.frame} | ${row.under} | ${row.accepted} |`);
    }
  }
  if (unmeasured.length) {
    lines.push(
      `- **Frames with no sidecar found**: ${unmeasured.length} of ${frames.length} (${unmeasured.slice(0, 5).join(', ')}) - their measured counts are absent, not zero.`,
    );
  }
  if (unmatched.length) {
    lines.push(
      `- **Unmatched exceptions**: ${unmatched.length} declared exception(s) matched no control (${unmatched.slice(0, 5).join(', ')}) - the declaration and the screen have drifted apart.`,
    );
  }
}
lines.push('');
lines.push('## What each set answers');
lines.push('');
// A PACK'S STORY IS USEFUL AND IT MUST BE MARKED. Why a state exists, what the fixture is, what a reader
// should not conclude from a frame - none of that is in the manifest, and all of it helps. What is not allowed
// is prose that reads as derived. So the hand-written part is a file the pack ships, `prose.md`, included
// verbatim between markers that say what it is; the derived numbers above it still come from the manifest, and
// a reader knows which sentences are measurements and which are someone's account of them.
const prosePath = join(dir, 'prose.md');
if (existsSync(prosePath)) {
  lines.push(
    '<!-- BEGIN prose.md - WRITTEN BY HAND, NOT DERIVED. Every number above this line is read out of',
  );
  lines.push(
    '     manifest.json; nothing below it is. The verifier still compares numbers found here to the',
  );
  lines.push(
    '     pack, so a count typed in prose that the pack does not contain is a finding. -->',
  );
  lines.push('');
  lines.push(readFileSync(prosePath, 'utf8').trimEnd());
  lines.push('');
  lines.push('<!-- END prose.md -->');
} else {
  lines.push(
    '<!-- WRITTEN BY HAND, NOT DERIVED. Nothing below this line is checked against the manifest; the',
  );
  lines.push(
    '     verifier compares every number in this file to the pack, so a count typed here that the pack',
  );
  lines.push(
    '     does not contain is a finding. A pack that has a story to tell ships it as prose.md and it is',
  );
  lines.push('     included here verbatim, between the same markers. -->');
}
lines.push('');

const out = join(dir, 'README.md');
writeFileSync(out, `${lines.join('\n')}\n`);
console.log(
  `pack-readme: ${frames.length} frame(s), ${states.length} state(s), ${runDirs.length} run director${runDirs.length === 1 ? 'y' : 'ies'}, ${gateFiles.length} gate file(s) -> ${out}`,
);
