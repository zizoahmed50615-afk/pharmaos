#!/usr/bin/env node
/**
 * TWO FRAMES WITH A DECLARED RELATION, CHECKED BY BYTES.
 *
 * THE DEFECT THIS WAS WRITTEN FROM, 2026-12-19: the POS lane changed one class to move one row and the frame came
 * back byte-identical - 147,593 bytes before and after. The class was `lg:h-[calc(100%-var(--pos-bar-reserve))]`,
 * CSS dropped the declaration, and every instrument that reads source agreed the change was there. A byte
 * comparison of two frames is the only instrument that answers "did this change anything on screen".
 *
 * AND THE OTHER DIRECTION, which nothing tested: two frames that must look the SAME. A change meant for one screen
 * that leaks into another is invisible unless something compares a control. 'identical' also covers the harness:
 * the same state shot twice must be byte-identical, or a difference between two states means nothing at all.
 *
 * Usage:
 *   node harness/check-frame-pairs.mjs                read the frames in a run directory
 *   node harness/check-frame-pairs.mjs --shoot        shoot each state first, then compare
 *   node harness/check-frame-pairs.mjs --dir DIR      where the frames are (default /downloads/runs/latest)
 *   node harness/check-frame-pairs.mjs --dir-a A --dir-b B
 *                                                     resolve each pair's two sides in two run directories: the
 *                                                     determinism pair is "the same state shot in A and in B", which
 *                                                     is the only way that pair measures anything
 *   node harness/check-frame-pairs.mjs --page pos --width 390 --theme light
 *   node harness/check-frame-pairs.mjs --self-test    prove both relations on synthetic bytes
 *
 * Exit 0 PASS, 1 FAIL, 2 NOT RUN (frames exist but a declared pair's frame is missing - an incomplete pack),
 * 69 NOT APPLICABLE (no frame on disk at all, so this machine is not where the check runs).
 *
 * A PAIR WHOSE TWO SIDES RESOLVE TO THE SAME FILE IS VACUOUS, and is counted as such rather than as a pair that
 * held. The determinism pair ("" vs "") asks the same directory for the same frame twice, so it compared one
 * file with itself and reported PASS - a green that measured nothing, which is the defect every other gate in
 * this programme was written from. It needs two run directories to mean anything; until it has them the line
 * says VACUOUS and the summary counts it out of the evidence.
 */
import { createHash } from 'node:crypto';
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const DECLARED = JSON.parse(readFileSync(join(HERE, 'frame-pairs.json'), 'utf8')).pairs;
const arg = (name, fallback) => {
  const i = process.argv.indexOf(`--${name}`);
  return i === -1 ? fallback : process.argv[i + 1];
};
const PAGE = arg('page', 'pos');
const WIDTH = arg('width', '390');
const THEME = arg('theme', 'light');
const DIR = arg('dir', '/downloads/runs/latest');
// TWO DIRECTORIES MAKE THE DETERMINISM PAIR REAL. `"" vs ""` resolves both sides through one directory, so it
// compared a file with itself and printed PASS; the pair only means something when side A comes from one run and
// side B from another. Without both flags the pair stays VACUOUS, which is the honest reading of one directory.
const DIR_A = arg('dir-a', null);
const DIR_B = arg('dir-b', null);
const TWO_DIRS = Boolean(DIR_A && DIR_B);
const dirFor = (side) => (TWO_DIRS ? (side === 'a' ? DIR_A : DIR_B) : DIR);
const dirs = TWO_DIRS ? `${DIR_A} vs ${DIR_B}` : DIR;
// THE FRAME NAMES A BAND, NOT A NUMBER: 390 is written `narrow` and 1440 `desktop`. Filtering on the pixel count
// matched nothing, and the pair check reported NOT RUN for frames that had been shot.
const BAND =
  { 320: 'small', 390: 'narrow', 768: 'tablet', 1024: 'mid', 1440: 'desktop' }[WIDTH] ?? WIDTH;

const sha = (path) => createHash('sha256').update(readFileSync(path)).digest('hex');

/** The frame a state writes: `<state>-<page>-<width>-<theme>.png`, and the state-less default is `<page>-...`. */
function frameFor(dir, state) {
  if (!existsSync(dir)) return null;
  const entries = readdirSync(dir).filter((f) => f.endsWith('.png'));
  const exact = `${state || 'default'}-${PAGE}-${BAND}-${THEME}.png`;
  const hit = entries.includes(exact)
    ? exact
    : entries.find(
        (f) =>
          f.startsWith(`${state ? `${state}-` : ''}${PAGE}-`) &&
          f.includes(`-${BAND}-`) &&
          f.includes(THEME) &&
          !f.includes('-end'),
      );
  return hit ? join(dir, hit) : null;
}

if (process.argv.includes('--self-test')) {
  const cases = [
    ['identical bytes satisfy an identical pair', 'abc', 'abc', 'identical', true],
    ['different bytes break an identical pair', 'abc', 'abd', 'identical', false],
    ['different bytes satisfy a differ pair', 'abc', 'abd', 'differ', true],
    ['identical bytes break a differ pair', 'abc', 'abc', 'differ', false],
  ];
  let bad = 0;
  for (const [name, a, b, relation, want] of cases) {
    const holds = relation === 'identical' ? a === b : a !== b;
    const ok = holds === want;
    if (!ok) bad++;
    console.log(`  ${ok ? 'ok  ' : 'FAIL'} ${name}`);
  }
  console.log(
    bad === 0
      ? `self-test PASS  ${cases.length} cases, both relations`
      : `self-test FAIL  ${bad} of ${cases.length}`,
  );
  process.exit(bad === 0 ? 0 : 1);
}

if (process.argv.includes('--shoot')) {
  for (const state of new Set(DECLARED.flatMap((p) => [p.a, p.b]))) {
    const r = spawnSync(
      'node',
      ['harness/render.mjs', PAGE, '--widths', WIDTH, '--themes', THEME],
      {
        cwd: resolve(HERE, '..'),
        // THE PAGE IS AN ENVIRONMENT VARIABLE, NOT AN ARGUMENT: `node harness/render.mjs pos` shot `home` three
        // times before this line existed, and the pair check reported NOT RUN for a frame nobody had asked for.
        env: { ...process.env, HARNESS_PAGE: PAGE, HARNESS_STATE: state },
        encoding: 'utf8',
      },
    );
    const out = `${r.stdout ?? ''}${r.stderr ?? ''}`;
    if (r.status !== 0) {
      console.error(
        `NOT RUN  shooting state "${state || '(default)'}" failed: ${out.trim().split('\n').slice(-2).join(' ')}`,
      );
      process.exit(2);
    }
    // EACH RENDER WRITES TO ITS OWN RUN DIRECTORY, so the two frames a pair compares have to be brought together
    // before they can be compared. The name carries the state, which is what the pair addresses.
    const shots = out
      .split('\n')
      .map((line) => line.trim())
      .filter(
        (line) =>
          line.endsWith('.png') &&
          line.includes(`-${BAND}-`) &&
          line.includes(THEME) &&
          !line.includes('-end'),
      );
    if (!shots.length) {
      // THE TWO NOT RUNS ARE DIFFERENT FACTS AND NEED DIFFERENT ACTIONS: nobody has shot this state yet, or a shot
      // ran and landed on another page. The second is the dangerous one - the frame count goes up, the file exists,
      // and nobody notices it is the wrong page. So this names what WAS printed instead of only what was not.
      const printed = out
        .split('\n')
        .map((line) => line.trim())
        .filter((line) => line.endsWith('.png'))
        .map((line) => line.split('/').pop() ?? '');
      const pages = [...new Set(printed.map((f) => f.replace(/^.*?-(?=[a-z])/, '').split('-')[0]))];
      console.error(
        `NOT RUN  shooting "${state || '(default)'}" produced no ${PAGE} frame at ${WIDTH} ${THEME}` +
          (printed.length
            ? `; it printed ${printed.length} frame(s) for ${pages.join(', ')} instead - the shot landed on another page`
            : '; the render printed no frame at all'),
      );
      process.exit(2);
    }
    mkdirSync(DIR, { recursive: true });
    copyFileSync(
      shots[shots.length - 1],
      join(DIR, `${state || 'default'}-${PAGE}-${BAND}-${THEME}.png`),
    );
  }
}

// THE WALK IS NAMED AT THE TOP LEVEL, ONCE, AND GUARDED BY NAME. `check:gate-subjects` looks for a walk whose
// result is tested for emptiness; a guard buried in a helper it cannot follow is a guard it reports as absent,
// and it was right to - before this the empty case fell through to a per-pair NOT RUN that exited 2, which is a
// red about a pack nobody had shot rather than a statement about the machine.
/** The run directory's entries, or nothing when it does not exist. Named so the walk is one call the empty
 * guard can be written against, and so `check:gate-subjects` can follow it: a guard on an expression it cannot
 * see is a guard it reports as missing. */
function listRunDirectory(dir) {
  return existsSync(dir) ? readdirSync(dir) : [];
}

// THE GUARD READS THE DIRECTORIES THE RUN ACTUALLY USES. With `--dir-a`/`--dir-b` the comparison reads two
// directories and the default one is not read at all, so guarding only the default would refuse a run that had
// every frame it needed - the guard naming a population the run does not have, which is the defect this whole
// programme has been chasing in the other direction.
const walkA = listRunDirectory(DIR_A ?? DIR);
const walkB = TWO_DIRS ? listRunDirectory(DIR_B) : [];
const files = [...walkA, ...walkB];
const PNGs = files.filter((f) => f.endsWith('.png'));
if (walkA.length === 0 && walkB.length === 0) {
  // NOT APPLICABLE, NOT A RED AND NOT A PASS. A machine with no run to compare has no subject for this check;
  // the condition travels in the sentence so nobody has to know it from memory, and the runner reports the row
  // as N/A instead of deleting it or making it exit 0.
  console.log(
    `NOT APPLICABLE  no frame on disk in ${dirs} - this machine has no run to compare; call it where frames exist, or pass --shoot`,
  );
  // THE POPULATION SENTENCE IS EMITTED EVEN WHEN THERE IS NOTHING TO JUDGE. check:populations judges
  // whether a gate can say what it looked at, and a gate that goes quiet on the N/A path is
  // indistinguishable from a gate that never printed - which is the defect the sentence exists to
  // catch. Zero pairs here is a measurement: zero frames on this machine, not zero problems.
  console.log(
    `population: 0 pair(s) evaluated, 0 frame(s) on disk in ${dirs} - NOT APPLICABLE here`,
  );
  process.exit(69);
}
if (PNGs.length === 0) {
  console.log(
    `NOT RUN  ${files.length} file(s) in ${dirs} and not one of them is a .png - the pack is incomplete, which is a finding about the pack and not an absent precondition`,
  );
  process.exit(2);
}
if (DECLARED.length === 0) {
  console.log(
    'FAIL  frame-pairs.json declares no pair, so this check walks frames and compares nothing',
  );
  process.exit(1);
}

let pass = 0;
let fail = 0;
let notRun = 0;
let vacuous = 0;
for (const pair of DECLARED) {
  const a = frameFor(dirFor('a'), pair.a);
  const b = frameFor(dirFor('b'), pair.b);
  if (resolve(a) === resolve(b)) {
    vacuous++;
    console.log(
      `  VACUOUS ${pair.relation}: "${pair.a || '(default)'}" vs "${pair.b || '(default)'}" - both sides resolved ` +
        `to ${a}, so this pair compared a file with itself (${pair.why})`,
    );
    continue;
  }
  if (!a || !b) {
    notRun++;
    const missing = !a ? pair.a : pair.b;
    console.log(
      `  ${pair.relation}: "${pair.a || '(default)'}" vs "${pair.b || '(default)'}" - NOT RUN ` +
        `(no frame on disk for "${missing || '(default)'}" in ${dirs} - nothing has shot it, or it was shot ` +
        `somewhere else; run --shoot)`,
    );
    continue;
  }
  const holds = pair.relation === 'identical' ? sha(a) === sha(b) : sha(a) !== sha(b);
  if (holds) pass++;
  else fail++;
  console.log(
    `  ${holds ? 'PASS' : 'FAIL'} ${pair.relation}: "${pair.a || '(default)'}" vs "${pair.b || '(default)'}" - ` +
      `${sha(a).slice(0, 12)} / ${sha(b).slice(0, 12)} (${pair.why})`,
  );
}
const overall = fail > 0 ? 'FAIL' : pass === 0 ? 'NOT RUN' : 'PASS';
console.log(
  `${overall}  ${pass} pair(s) hold, ${fail} do not, ${vacuous} vacuous (both sides the same file), ` +
    `${notRun} not run of ${DECLARED.length} declared, ${PAGE} at ${WIDTH} ${THEME} from ${dirs}`,
);
console.log(`population: ${pass + fail} pair(s) evaluated of ${DECLARED.length} declared`);
process.exit(overall === 'PASS' ? 0 : overall === 'FAIL' ? 1 : 2);
