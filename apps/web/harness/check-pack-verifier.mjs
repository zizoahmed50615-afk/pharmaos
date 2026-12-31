#!/usr/bin/env node
/**
 * A PACK IS EVIDENCE, AND EVIDENCE HAS TO BE CHECKABLE BY SOMEONE WHO WAS NOT THERE.
 *
 * Four lanes tonight checked the same four things by hand, in four different ways, and one of them said in
 * those words that this is the kind of check that stops being done: does the pack have a manifest, does
 * every declared state have every arm, does every frame have the file the manifest names, and are two
 * frames secretly the same picture. A pack that fails any of them costs the reviewer more than it cost the
 * lane - and a reviewer who has to verify the evidence cannot judge it.
 *
 * WHAT IT ASSERTS, per pack:
 *   1. `manifest.json` exists, parses, and declares at least one frame.
 *   2. Every frame the manifest names exists on disk, and its sha256 is the one the manifest records.
 *   3. No two frames are byte-identical. Two names, one picture, is a state that was declared and never
 *      shot - and the manifest then describes a screen that was not photographed.
 *   4. No two frames claim the same (state, theme, viewport): a duplicate key means one of them is a
 *      relabelled copy, and the arm it was supposed to show has no frame at all.
 *   5. If the pack carries sidecars (`<frame>.json`), each one's commit is the manifest's commit, or the
 *      sidecar says in its own record that it was shot at an older head (`older_head: true`). A frame whose
 *      provenance disagrees with the pack's is a frame of a tree nobody can check out.
 *   6. The harness parses - `check:harness-parses` runs as a step inside this gate, because a harness module
 *      that does not parse writes no frame and the failure looks like absence.
 *
 * WHAT IT DOES NOT CHECK: whether the frames show what the manifest says they show (that is the scorer's
 * job), whether the build the frames came from still exists, or whether a state's arms are the RIGHT arms -
 * only that the pack contains exactly one frame for each key it declares.
 *
 * USAGE
 *   node harness/check-pack-verifier.mjs                       every pack under /downloads/runs
 *   node harness/check-pack-verifier.mjs --pack <dir>          one pack (repeatable)
 *   node harness/check-pack-verifier.mjs --plant               prove it fails on a duplicated frame
 */

import { execFileSync } from 'node:child_process';
// A DIRECTORY THAT COULD NOT BE MADE IS NOT A PASS. `execFileSync('mkdir', ...)` throws when the tool is
// missing, and a throw here would surface as a stack trace rather than as "this gate did not run" - which is
// the one thing the register reads a gate by. So the shell-out has one NOT RUN branch and it names the tool.
const makeDir = (dir) => {
  try {
    execFileSync('mkdir', ['-p', dir]);
  } catch (error) {
    console.error(
      `pack verifier: NOT RUN - cannot create ${dir} (mkdir: ${String(error.message).split('\n')[0]}), so the fixtures this gate needs do not exist`,
    );
    process.exit(78);
  }
};
import { missingSidecarFields } from './pack-schema.mjs';
import { createHash } from 'node:crypto';
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const WEB = resolve(HERE, '..');
const argv = process.argv.slice(2);
const flag = (name) => argv.includes(name);
function sha256(path) {
  return createHash('sha256').update(readFileSync(path)).digest('hex');
}

function packs() {
  const named = [];
  for (let i = 0; i < argv.length; i += 1) if (argv[i] === '--pack') named.push(argv[i + 1]);
  if (named.length) return named.filter(Boolean);
  const runs = '/downloads/runs';
  if (!existsSync(runs)) return [];
  return readdirSync(runs)
    .map((name) => join(runs, name))
    .filter((dir) => existsSync(join(dir, 'manifest.json')));
}

function checkPack(dir) {
  const findings = [];
  const manifestPath = join(dir, 'manifest.json');
  let manifest;
  try {
    manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
  } catch (error) {
    return {
      dir,
      frames: 0,
      keys: 0,
      findings: [`manifest.json does not parse: ${String(error.message).split('\n')[0]}`],
    };
  }
  const frames = Array.isArray(manifest.frames) ? manifest.frames : [];
  if (!frames.length) findings.push('manifest declares no frames');

  // A PACK THAT CARRIES SIDECARS FOR SOME FRAMES AND NOT OTHERS IS A PACK WITH TWO KINDS OF EVIDENCE.
  // The about pack shipped 48 frames and six sidecars, all six for one state: the six are the provenance
  // claim and the other 42 have none, which a reader cannot tell from the manifest.
  const anySidecar = frames.some((frame) => {
    const file = frame.file ?? frame.path;
    return file && existsSync(join(dir, file.replace(/\.png$/i, '.json')));
  });
  // A STATE WHOSE OWN MEASUREMENT IS NULL DID NOT HAPPEN. The home r27 pack shipped four
  // drawer-open-unread-over-99 frames that show the resting screen - no drawer, no scrim - with
  // drawer_unread and drawer_rows_44 null on all four. The generator measured the drawer, got nothing, and
  // shipped the frames; they are not byte-identical to each other, so no other arm sees it.
  //
  // THE PACK HAS TO SAY WHICH FIELDS MAKE A STATE, because a drawer measurement is legitimately null on
  // every frame that is not a drawer. So the manifest may carry `state_fields`: state -> the keys that
  // state exists to measure. A null or absent key there is a finding. Without `state_fields` the pack is
  // not checked for nulls at all and the run says so, because a rule that guessed would have flagged 53
  // legitimate nulls in the first pack I pointed it at.
  const stateFields =
    manifest.state_fields && typeof manifest.state_fields === 'object'
      ? manifest.state_fields
      : null;
  const statesDeclared = stateFields ? Object.keys(stateFields).length : 0;

  // A STATE THAT VANISHES BETWEEN CHUNKS IS A FINDING UNLESS THE PACK SAYS WHY. The manifest names the states
  // it intends to cover and the ones it dropped with a reason; a state in neither list was lost by a run that
  // died, and a pack that silently shrinks is a pack whose coverage claim cannot be checked.
  const expectedStates = Array.isArray(manifest.expected_states) ? manifest.expected_states : null;
  const droppedStates = new Map(
    (Array.isArray(manifest.dropped) ? manifest.dropped : []).map((entry) => [
      entry.state,
      entry.because,
    ]),
  );
  if (expectedStates) {
    const present = new Set(frames.map((frame) => frame.state));
    for (const state of expectedStates) {
      if (present.has(state) || droppedStates.has(state)) continue;
      findings.push(
        `state ${state} is declared expected and appears in no frame and in no dropped entry - a state that disappears is not a state nobody asked for`,
      );
    }
    for (const [state, because] of droppedStates) {
      if (!because) findings.push(`state ${state} is dropped with no reason`);
    }
  }

  const seenHash = new Map();
  const seenKey = new Map();
  let missing = 0;
  let sidecars = 0;
  const sidecarRecords = [];
  let older = 0;

  for (const frame of frames) {
    const file = frame.file ?? frame.path;
    if (!file) {
      findings.push('a frame entry names no file');
      continue;
    }
    const full = join(dir, file);
    if (!existsSync(full)) {
      missing += 1;
      findings.push(`${file}: named by the manifest and not on disk`);
      continue;
    }
    const digest = sha256(full);
    if (frame.sha256 && frame.sha256 !== digest) {
      findings.push(
        `${file}: sha256 ${digest.slice(0, 12)} on disk, ${String(frame.sha256).slice(0, 12)} in the manifest`,
      );
    }
    if (seenHash.has(digest)) {
      findings.push(
        `${file} and ${seenHash.get(digest)} are byte-identical - two names, one picture`,
      );
    } else {
      seenHash.set(digest, file);
    }
    for (const key of stateFields?.[frame.state] ?? []) {
      if (frame[key] === null || frame[key] === undefined) {
        findings.push(
          `${file}: ${frame.state} exists to measure ${key}, and it is null - the state was not measured, so the frame is not evidence of it`,
        );
      }
    }
    const vp = frame.viewport ?? {};
    const key = `${frame.state ?? '?'}|${frame.theme ?? '?'}|${vp.width ?? '?'}x${vp.height ?? '?'}`;
    if (seenKey.has(key)) findings.push(`${file} and ${seenKey.get(key)} both claim ${key}`);
    else seenKey.set(key, file);

    const sidecar = full.replace(/\.png$/i, '.json');
    if (!existsSync(sidecar) && anySidecar) {
      findings.push(`${file}: no sidecar beside it, and this pack ships sidecars for other frames`);
    }
    if (existsSync(sidecar)) {
      sidecars += 1;
      try {
        const record = JSON.parse(readFileSync(sidecar, 'utf8'));
        sidecarRecords.push({ file, record });
        // THE SHAPE IS A CONTRACT: a sidecar that carries none of the measurement keys is a finding, not a
        // zero. The admin pack at 9082d696 shipped 72 sidecars with `state` and no `hitAreas.controls`, so
        // every reader downstream measured nothing and the screen could not be scored at all.
        const missing = missingSidecarFields(record);
        if (missing.length)
          findings.push(
            `${file}: sidecar is missing the field(s) every reader uses: ${missing.join(', ')} - a measurement that is absent is not a measurement of zero`,
          );
        const commit = record.commit ?? record.head ?? null;
        if (!commit) findings.push(`${file}: sidecar names no commit`);
        // A SHORT SHA AND ITS OWN FULL FORM ARE THE SAME COMMIT. The sidecars carry the 8-character form and
        // the manifest carries the 40, so a pack whose provenance agreed with itself perfectly reported one
        // finding per frame - the same "two names for one thing" defect this verifier exists to catch, inside
        // the verifier. Compared by prefix, either direction, because either side may be the short one.
        else if (
          manifest.commit &&
          !String(manifest.commit).startsWith(String(commit)) &&
          !String(commit).startsWith(String(manifest.commit)) &&
          record.older_head !== true &&
          frame.olderHead !== true
        ) {
          findings.push(
            `${file}: sidecar commit ${String(commit).slice(0, 8)} is not the pack's ${String(manifest.commit).slice(0, 8)} and is not labelled older_head`,
          );
        } else if (record.older_head === true) older += 1;
      } catch (error) {
        findings.push(`${file}: sidecar does not parse: ${String(error.message).split('\n')[0]}`);
      }
    }
  }

  // A GATE RESULT THAT EXISTS ONLY IN A MESSAGE IS NOT A RESULT. A pack's claims rest on gates - tsc,
  // check:states, check:i18n - and the run that produced them has to be in the pack, or the reviewer can
  // only take the lane's word for which file the gate named. Four files, by the names the packs already
  // use where they carry them.
  const gateFiles = [
    'gates/tsc.txt',
    'gates/states.txt',
    'gates/i18n.txt',
    'gates/harness-parses.txt',
  ];
  const missingGates = gateFiles.filter((name) => !existsSync(join(dir, name)));
  if (missingGates.length) {
    findings.push(
      `gate output not shipped: ${missingGates.join(', ')} - a claim about a gate cannot be re-checked from a message`,
    );
  }

  // A NUMBER IN PROSE MUST BE A NUMBER IN A SIDECAR. The about pack quoted four figures "read from the
  // sidecars" and each was exactly 56 less than the sidecar's field - 56 is the header height, so something
  // subtracted it and reported the result as a reading. A constant offset and a fabrication look identical
  // to a reader. Years are excluded because they are not measurements.
  const prosePath = join(dir, 'PACK.md');
  if (existsSync(prosePath)) {
    const sidecarText = frames
      .map((frame) => {
        const file = frame.file ?? frame.path;
        if (!file) return '';
        const sidecar = join(dir, file.replace(/\.png$/i, '.json'));
        return existsSync(sidecar) ? readFileSync(sidecar, 'utf8') : '';
      })
      .join('\n');
    const prose = readFileSync(prosePath, 'utf8');
    const numbers = new Set(
      (prose.match(/\b\d{2,}(?:\.\d+)?\b/g) ?? []).filter((n) => !/^(19|20)\d{2}$/.test(n)),
    );
    for (const n of numbers) {
      if (!sidecarText.includes(n)) {
        findings.push(
          `PACK.md quotes ${n} and no sidecar contains it - a prose number nobody can check`,
        );
      }
    }
  }

  if (!stateFields) {
    findings.push(
      'manifest declares no state_fields, so a frame whose own measurement is null cannot be told from one that measured a zero',
    );
  }

  // AN EXCEPTION THAT MATCHES NO CONTROL IS A DECLARATION THAT EXCUSES NOTHING. A state may declare
  // `exceptions: [{ selector, reason }]`; the pack copies the reason onto the matching control and lists the
  // ones that matched nothing. A non-empty list means the declaration and the screen have drifted apart, and
  // the exception now reads as an accepted control while excusing none.
  for (const { file, record } of sidecarRecords) {
    const overmatched = record?.hitAreas?.overmatchedExceptions ?? [];
    if (Array.isArray(overmatched) && overmatched.length) {
      findings.push(
        `${file}: a declared exception matched more than one control (${overmatched
          .map((entry) => `${entry.selector} caught ${entry.matched.length}`)
          .join(
            ', ',
          )}) - an exception that absorbs a control the lane did not mean turns measured into accepted`,
      );
    }
    const unmatched = record?.hitAreas?.unmatchedExceptions ?? record?.unmatchedExceptions ?? [];
    if (Array.isArray(unmatched) && unmatched.length) {
      findings.push(
        `${file}: ${unmatched.length} declared exception(s) matched no control (${unmatched.slice(0, 3).join(', ')}) - an exception with nothing to apply to reads as an accepted control`,
      );
    }
  }

  // EVERY AGGREGATE IN A MANIFEST IS A DERIVED VALUE, AND A DERIVED VALUE THAT IS NOT RECOMPUTED FROM ITS
  // SOURCE IS A CLAIM. The returns r6 pack declared `targets_under44: 0` on all 96 frames while its own
  // sidecars carried `underFloor: 2` on EX3 and EX4 - the per-frame instrument found a 111x32 select and a
  // 12x22 delete link and marked them, and the summary a reader sees first reported none. verify.mjs could
  // not catch it: it hashes frames, sidecars and the manifest and never compares a summary to its source.
  // So each aggregate the manifest declares is recomputed here from the sidecars it ships.
  if (sidecarRecords.length) {
    const sumOver = (key) =>
      sidecarRecords.reduce((total, { record }) => {
        const value = Number(record?.[key]);
        return total + (Number.isFinite(value) ? value : 0);
      }, 0);
    const RECOMPUTED = {
      // the count of targets under the floor is the sum of what each frame's own instrument measured
      targets_under44: () => sumOver('underFloor'),
      frames: () => frames.length,
    };
    for (const [key, value] of Object.entries(manifest)) {
      if (typeof value !== 'number') continue;
      const recompute = RECOMPUTED[key];
      const expected = recompute
        ? recompute()
        : sidecarRecords.some(({ record }) => Number.isFinite(Number(record?.[key])))
          ? sumOver(key)
          : null;
      if (expected === null) continue;
      if (Number(value) !== expected) {
        findings.push(
          `${key} in the manifest is ${value} and the sidecars it ships add up to ${expected} - a summary that disagrees with the per-frame data is the number most readers will see`,
        );
      }
    }
  }

  prose(dir, manifest, frames, findings);

  return {
    dir,
    frames: frames.length,
    statesDeclared,
    keys: seenKey.size,
    sidecars,
    older,
    missing,
    findings,
  };
}

/**
 * THE PROSE IS THE DOCUMENT THE LANES WORK FROM, AND NOTHING CHECKED IT.
 *
 * Two packs in one hour shipped prose from the previous round. purchases d0d7f858 pointed at a run
 * directory from a commit that appears zero times in its manifest; admin cf40a458 claimed "13 keys on all
 * 30" and "18 setup frames" against a measured 40 and 24, and listed six run directories under commits that
 * were not its own. Both were scored from the bytes, so the evidence was intact both times - and both times
 * the prose was what a lane read.
 *
 * These are comparisons, not judgements:
 *   A. every commit id in pack.md is the manifest's commit, or a sidecar's commit, or is labelled as another
 *      tree's in the same paragraph - a commit the pack does not carry is a claim with no artefact
 *   B. a sentence that attributes a number to another tree or another moment ("detached worktree", "at the
 *      same moment", "another tree", "the union tip measures") must name a file in the pack, or say it is
 *      not shipped
 *   C. a claimed frame count larger than the frames the manifest carries is a finding: "108 of 108" over 40
 *      frames is a claim the pack cannot support
 */
function prose(dir, manifest, frames, findings) {
  // WHICHEVER PROSE FILE THE PACK SHIPS. The returns r6 README carries aggregate hash 41a7c2f1 while its
  // manifest and the verifier both say 04de6af2, and the arms only read pack.md - so a pack that names its
  // prose README.md was exempt from the check by filename. Every markdown file at the pack root is read.
  const proseFiles = readdirSync(dir)
    .filter((name) => name.endsWith('.md'))
    .sort();
  if (!proseFiles.length) return;
  const text = proseFiles.map((name) => readFileSync(join(dir, name), 'utf8')).join('\n\n');
  // A README IS GENERATED OR IT IS A CLAIM. Three lanes shipped a README from a previous round in one night.
  // harness/pack-readme.mjs writes every derived number from the manifest and marks the file; a README without
  // that marker was typed by hand, and the prose arms below can only compare the numbers it happens to contain.
  // The fix is one command - `node harness/pack-readme.mjs <pack-dir>` - so this is a finding rather than a
  // warning.
  const generated = proseFiles.some((name) =>
    readFileSync(join(dir, name), 'utf8').includes('generated by harness/pack-readme.mjs'),
  );
  // A PACK THAT SHIPS ITS STORY MUST SHIP IT IN THE README. prose.md is the hand-written half, and a README
  // generated before it existed silently drops it - the pack would then carry prose nobody reads.
  const proseFile = join(dir, 'prose.md');
  if (existsSync(proseFile) && !text.includes('BEGIN prose.md')) {
    findings.push(
      'the pack ships prose.md and its README does not include it - regenerate with `node harness/pack-readme.mjs <pack-dir>`',
    );
  }
  if (!generated) {
    findings.push(
      'no README carries the harness/pack-readme.mjs marker: the prose was typed by hand, and a hand-typed count is a number without its commit - regenerate with `node harness/pack-readme.mjs <pack-dir>`',
    );
  }
  const paragraphs = text.split(/\n\s*\n/);
  const known = new Set(
    [manifest.commit, ...(manifest.history ?? []), ...(manifest.commits ?? [])]
      .filter(Boolean)
      .map((value) => String(value).slice(0, 12)),
  );
  const sidecarCommits = new Set();
  const sidecarDir = join(dir, 'frames');
  if (existsSync(sidecarDir)) {
    for (const name of readdirSync(sidecarDir)) {
      if (!name.endsWith('.json')) continue;
      try {
        const record = JSON.parse(readFileSync(join(sidecarDir, name), 'utf8'));
        if (record.commit) sidecarCommits.add(String(record.commit).slice(0, 12));
      } catch {
        // A sidecar that does not parse is the manifest arm's finding, not this one's.
      }
    }
  }
  const OTHER_TREE =
    /(detached worktree|another tree|other tree|at the same moment|union tip measures|on the union tip)/i;
  for (const paragraph of paragraphs) {
    const commits = [...new Set(paragraph.match(/\b[0-9a-f]{7,40}\b/g) ?? [])];
    for (const commit of commits) {
      const short = commit.slice(0, 12);
      const carried = [...known, ...sidecarCommits].some(
        (value) =>
          value.startsWith(commit.slice(0, 7)) || short.startsWith(String(value).slice(0, 7)),
      );
      if (!carried && !OTHER_TREE.test(paragraph)) {
        findings.push(
          `pack.md names commit ${commit} and the pack carries neither it nor a sentence saying it is another tree's`,
        );
      }
    }
    if (OTHER_TREE.test(paragraph)) {
      const namesFile = /\.(?:txt|json|log|png|md)\b/.test(paragraph) || /gates\//.test(paragraph);
      if (!namesFile) {
        findings.push(
          `pack.md attributes a measurement to another tree with no artefact in the pack: ${paragraph.replace(/\s+/g, ' ').trim().slice(0, 120)}`,
        );
      }
    }
    for (const match of paragraph.matchAll(/(\d+)\s+(?:of\s+\d+\s+)?frames?\b/gi)) {
      const claimed = Number(match[1]);
      if (Number.isFinite(claimed) && claimed > frames.length) {
        findings.push(
          `pack.md claims ${claimed} frame(s) and the manifest carries ${frames.length}: a count the pack cannot support`,
        );
        break;
      }
    }
  }
}

function plant() {
  // A REAL PACK, in a temp directory: a manifest, two frames with the SAME bytes under different names.
  // That is the defect this gate exists for, and a fixture that skipped the hash comparison would pass.
  const dir = mkdtempSync(join(tmpdir(), 'pack-verifier-'));
  try {
    const frames = join(dir, 'frames');
    makeDir(frames);
    const png = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 1, 2, 3, 4]);
    writeFileSync(join(frames, 'a.png'), png);
    writeFileSync(join(frames, 'b.png'), png);
    makeDir(join(dir, 'gates'));
    for (const name of ['tsc', 'states', 'i18n', 'harness-parses']) {
      writeFileSync(join(dir, 'gates', `${name}.txt`), 'planted: exit 0\n');
    }
    writeFileSync(
      join(dir, 'manifest.json'),
      JSON.stringify({
        commit: 'planted',
        state_fields: { s: ['x'], t: ['x'] },
        frames: [
          {
            file: 'frames/a.png',
            state: 's',
            theme: 'light',
            viewport: { width: 390, height: 844 },
            sha256: sha256(join(frames, 'a.png')),
          },
          {
            file: 'frames/b.png',
            state: 't',
            theme: 'light',
            viewport: { width: 390, height: 844 },
            sha256: sha256(join(frames, 'b.png')),
          },
        ],
      }),
    );
    // A SECOND PACK, for the null arm: two frames of different states, one carrying a measurement the
    // other leaves null. Same bytes would trip the other arm, so these differ by one byte.
    const nullDir = mkdtempSync(join(tmpdir(), 'pack-verifier-null-'));
    try {
      const nf = join(nullDir, 'frames');
      makeDir(nf);
      makeDir(join(nullDir, 'gates'));
      for (const name of ['tsc', 'states', 'i18n', 'harness-parses']) {
        writeFileSync(join(nullDir, 'gates', `${name}.txt`), 'planted: exit 0\n');
      }
      writeFileSync(join(nf, 'a.png'), Buffer.from([0x89, 0x50, 0x4e, 0x47, 9, 9, 9, 9]));
      writeFileSync(join(nf, 'b.png'), Buffer.from([0x89, 0x50, 0x4e, 0x47, 8, 8, 8, 8]));
      writeFileSync(
        join(nullDir, 'manifest.json'),
        JSON.stringify({
          commit: 'planted',
          state_fields: { 'drawer-open': ['drawer_unread'], 'drawer-open-dark': ['drawer_unread'] },
          frames: [
            {
              file: 'frames/a.png',
              state: 'drawer-open',
              theme: 'light',
              viewport: { width: 390, height: 844 },
              drawer_unread: 3,
              sha256: sha256(join(nf, 'a.png')),
            },
            {
              file: 'frames/b.png',
              state: 'drawer-open-dark',
              theme: 'dark',
              viewport: { width: 390, height: 844 },
              drawer_unread: null,
              sha256: sha256(join(nf, 'b.png')),
            },
          ],
        }),
      );
      const nullResult = checkPack(nullDir);
      const nullCaught = nullResult.findings.some((f) =>
        f.includes('exists to measure drawer_unread'),
      );
      console.log(
        `${nullCaught ? 'SELF-TEST PASS' : 'SELF-TEST FAIL'}  a frame whose own measurement is null: ` +
          (nullCaught
            ? 'caught'
            : 'NOT caught - the state would ship as evidence it did not produce'),
      );
      if (!nullCaught) return 1;
    } finally {
      rmSync(nullDir, { recursive: true, force: true });
    }

    // THE PROSE ARMS, on a real pack directory: a pack.md naming a commit the manifest does not carry and
    // claiming more frames than the manifest holds. Both are comparisons against what the pack ships.
    writeFileSync(
      join(dir, 'pack.md'),
      '# planted\n\nScored on 0123456789abcdef with 108 of 108 frames.\n',
    );
    const proseResult = checkPack(dir);
    const caughtForeignCommit = proseResult.findings.some((f) =>
      f.includes('names commit 0123456789abcdef'),
    );
    const caughtFrameCount = proseResult.findings.some((f) => f.includes('claims 108 frame(s)'));
    console.log(
      `${caughtForeignCommit && caughtFrameCount ? 'SELF-TEST PASS' : 'SELF-TEST FAIL'}  pack.md prose: ` +
        `foreign commit ${caughtForeignCommit ? 'caught' : 'NOT caught'}, unsupported frame count ${caughtFrameCount ? 'caught' : 'NOT caught'}`,
    );
    rmSync(join(dir, 'pack.md'), { force: true });
    if (!caughtForeignCommit || !caughtFrameCount) return 1;

    // THE AGGREGATE ARM, on its own pack: a manifest whose headline says zero targets under the floor while
    // the sidecar it ships says two. That is the returns r6 defect exactly, and it is the one a reader sees
    // first.
    const aggDir = mkdtempSync(join(tmpdir(), 'pack-verifier-agg-'));
    try {
      const af = join(aggDir, 'frames');
      execFileSync('mkdir', ['-p', af]);
      writeFileSync(join(af, 'a.png'), Buffer.from([0x89, 0x50, 0x4e, 0x47, 7, 7, 7, 7]));
      writeFileSync(
        join(af, 'a.json'),
        JSON.stringify({ commit: 'planted', underFloor: 2, targets: 24 }),
      );
      writeFileSync(
        join(aggDir, 'manifest.json'),
        JSON.stringify({
          commit: 'planted',
          targets_under44: 0,
          frames: [
            {
              file: 'frames/a.png',
              state: 's',
              theme: 'light',
              viewport: { width: 390, height: 844 },
              sha256: sha256(join(af, 'a.png')),
            },
          ],
        }),
      );
      const aggResult = checkPack(aggDir);
      const aggCaught = aggResult.findings.some((f) =>
        f.includes('targets_under44 in the manifest is 0'),
      );
      console.log(
        `${aggCaught ? 'SELF-TEST PASS' : 'SELF-TEST FAIL'}  a summary that disagrees with its sidecars: ` +
          (aggCaught
            ? 'caught'
            : 'NOT caught - the headline would ship as the only number a reader sees'),
      );
      if (!aggCaught) return 1;
    } finally {
      rmSync(aggDir, { recursive: true, force: true });
    }

    // THE EXCEPTION ARM: a sidecar whose state declared an exception that matched no control.
    const excDir = mkdtempSync(join(tmpdir(), 'pack-verifier-exc-'));
    try {
      const ef = join(excDir, 'frames');
      execFileSync('mkdir', ['-p', ef]);
      writeFileSync(join(ef, 'a.png'), Buffer.from([0x89, 0x50, 0x4e, 0x47, 6, 6, 6, 6]));
      writeFileSync(
        join(ef, 'a.json'),
        JSON.stringify({
          commit: 'planted',
          hitAreas: {
            floor: 44,
            count: 1,
            underFloor: 0,
            declared: 1,
            unmatchedExceptions: ['button.missing'],
          },
        }),
      );
      writeFileSync(
        join(excDir, 'manifest.json'),
        JSON.stringify({
          commit: 'planted',
          frames: [
            {
              file: 'frames/a.png',
              state: 's',
              theme: 'light',
              viewport: { width: 390, height: 844 },
              sha256: sha256(join(ef, 'a.png')),
            },
          ],
        }),
      );
      const excResult = checkPack(excDir);
      const excCaught = excResult.findings.some((f) => f.includes('matched no control'));
      console.log(
        `${excCaught ? 'SELF-TEST PASS' : 'SELF-TEST FAIL'}  a declared exception with no matching control: ` +
          (excCaught
            ? 'caught'
            : 'NOT caught - the declaration would excuse nothing while reading as accepted'),
      );
      if (!excCaught) return 1;
    } finally {
      rmSync(excDir, { recursive: true, force: true });
    }

    // THE OVER-MATCH ARM: a declaration that caught two controls where the lane meant one.
    const overDir = mkdtempSync(join(tmpdir(), 'pack-verifier-over-'));
    try {
      const of2 = join(overDir, 'frames');
      execFileSync('mkdir', ['-p', of2]);
      writeFileSync(join(of2, 'a.png'), Buffer.from([0x89, 0x50, 0x4e, 0x47, 5, 5, 5, 5]));
      writeFileSync(
        join(of2, 'a.json'),
        JSON.stringify({
          commit: 'planted',
          hitAreas: {
            floor: 44,
            count: 2,
            underFloor: 2,
            accepted: 2,
            declared: 1,
            overmatchedExceptions: [{ selector: 'input[type=checkbox]', matched: ['a', 'b'] }],
          },
        }),
      );
      writeFileSync(
        join(overDir, 'manifest.json'),
        JSON.stringify({
          commit: 'planted',
          frames: [
            {
              file: 'frames/a.png',
              state: 's',
              theme: 'light',
              viewport: { width: 390, height: 844 },
              sha256: sha256(join(of2, 'a.png')),
            },
          ],
        }),
      );
      const overResult = checkPack(overDir);
      const overCaught = overResult.findings.some((f) =>
        f.includes('matched more than one control'),
      );
      console.log(
        `${overCaught ? 'SELF-TEST PASS' : 'SELF-TEST FAIL'}  an exception that absorbs a control it did not mean: ` +
          (overCaught ? 'caught' : 'NOT caught - a broad selector would read as accepted'),
      );
      if (!overCaught) return 1;
    } finally {
      rmSync(overDir, { recursive: true, force: true });
    }

    const result = checkPack(dir);
    const caught = result.findings.some((f) => f.includes('byte-identical'));
    console.log(
      `${caught ? 'SELF-TEST PASS' : 'SELF-TEST FAIL'}  two frames with the same bytes under different names: ` +
        (caught
          ? `caught (${result.findings.find((f) => f.includes('byte-identical'))})`
          : 'NOT caught'),
    );
    return caught ? 0 : 1;
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

function main() {
  if (flag('--plant')) return plant();

  const dirs = packs();
  if (!dirs.length) {
    // STDOUT, AND FIRST, BECAUSE THIS IS THE ROW'S FIRST LINE IN THE REGISTER. It was console.error, so a
    // reader that takes the first line of stdout saw the self-test's "PASS a valid pack passes" under an
    // exit code of 69 - a sentence and a code that disagree, in the evidence, about the same row.
    console.log(
      'NOT APPLICABLE  no pack found: no manifest.json under /downloads/runs and no --pack named, so "every pack is checkable" would mean nothing.',
    );
    // THE POPULATION SENTENCE ON THE N/A PATH: zero packs verified is what this machine measured, and
    // check:populations cannot tell "no packs" from "never printed" without it.
    console.error('packs: 0 pack(s), 0 frame(s) - NOT APPLICABLE here, no pack on disk');
    // NOT APPLICABLE IS NOT A PASS, AND THE VERIFIER'S REFUSALS STILL HAVE TO BE PROVEN. With no pack on disk
    // this gate would otherwise exercise nothing at all, so the verifier's own --self-test runs here: five packs
    // built in a temp directory, one valid and four broken in the ways that have actually happened. It exits 2 if
    // any refusal is not reached, and this gate turns that into its own red.
    const selftest = execFileSync('node', [`${HERE}/verify-pack.mjs`, '--self-test'], {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    process.stdout.write(selftest);
    return 69;
  }

  // A HARNESS THAT DOES NOT PARSE WRITES NO FRAME, and the failure looks like absence. It runs inside this
  // gate so that a pack cannot be verified by a harness that would not have produced it.
  try {
    execFileSync('npm', ['run', '-s', 'check:harness-parses'], { cwd: WEB, stdio: 'pipe' });
  } catch (error) {
    const detail = String(error.stdout ?? '')
      .trim()
      .split('\n')
      .slice(-3)
      .join(' | ');
    console.error(
      `FAIL  the harness does not parse, so no frame in any pack could be trusted: ${detail}`,
    );
    return 1;
  }

  let findings = 0;
  let frames = 0;
  let keys = 0;
  let sidecars = 0;
  for (const dir of dirs) {
    const result = checkPack(dir);
    frames += result.frames;
    keys += result.keys ?? 0;
    sidecars += result.sidecars ?? 0;
    const name = dir.split('/').filter(Boolean).slice(-1)[0];
    if (result.findings.length) {
      findings += result.findings.length;
      console.error(
        `✖ ${name}: ${result.findings.length} finding(s) over ${result.frames} frame(s)`,
      );
      for (const f of result.findings.slice(0, 8)) console.error(`    ${f}`);
      if (result.findings.length > 8)
        console.error(`    ... and ${result.findings.length - 8} more`);
    } else {
      console.log(
        `  ${name}: ${result.frames} frame(s), ${result.keys} declared key(s), ${result.sidecars ?? 0} sidecar(s), ${result.statesDeclared ?? 0} state(s) with declared fields`,
      );
    }
  }

  console.log(
    `packs: ${dirs.length} pack(s), ${frames} frame(s), ${keys} declared key(s), ${sidecars} sidecar(s) checked`,
  );
  if (findings) {
    console.error(`FAIL  ${findings} finding(s) across ${dirs.length} pack(s)`);
    return 1;
  }
  console.log(
    `PASS  every pack is checkable: manifest, files, hashes, unique keys and provenance all agree`,
  );
  return 0;
}

process.exit(main());
