// Run each frame separately: one assertion or pack failure must not stop the rest.
// Usage: node harness/shoot-pos-recovery.mjs /path/to/new/pack [public-state ...]
import { spawnSync } from 'node:child_process';
import {
  copyFileSync,
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  statSync,
  writeFileSync,
} from 'node:fs';
import { basename, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { STATES } from './states.mjs';

const keys = {
  'post-removal': 'S10',
  parked: 'S11',
  'parked-delete-confirm': 'parked-delete-confirm',
  rx: 'S8',
  'invalid-qty': 'invalid-qty',
  // THE LIST THAT FOLLOWS THE BRANCH. Two frames, same driver, same term: the list on b1, then the
  // same term after a switch to b2 whose fixture answers a different shelf.
  'search-branch-a': 'pos-search-branch-a',
  'search-branch-b': 'pos-search-branch-b',
  // THE REST OF THE DECLARED POS STATES. A pack of the resting screen and two searches is not the screen.
  'ddi-alert': 'ddi-alert',
  'ddi-clean': 'ddi-clean',
  'ddi-inflight': 'ddi-inflight',
  'ddi-heavy': 'ddi-inflight-heavy',
  'ddi-blocked': 'ddi-blocked',
  'discount-approval': 'pos-discount-approval',
  'discount-panel': 'pos-discount-panel',
  // THE STATE THE SHOOTER NEVER NAMED. `S5-bottom` is declared in harness/states/pos.mjs and was in no key map,
  // so it was absent from every pack and from the drops - a state nobody asked for, as far as the artefact could
  // tell. The expectation list is read from the states file next; this is the missing name.
  's5-bottom': 'S5-bottom',
  payable: 'S-payable',
  oversell: 'S-oversell',
  'parked-badge-shut': 'S-parked-badge-shut',
  'parked-count': 'S-parked-count',
  'narrow-shell': 'S-narrow-shell',
  'cart-line': 'S-cart-line',
};
const destination = process.argv[2];
const selected = process.argv.slice(3);
if (!destination || selected.some((state) => !Object.hasOwn(keys, state))) {
  throw new Error(
    `Pass a new destination directory followed by any of: ${Object.keys(keys).join(', ')}`,
  );
}
const dir = resolve(destination);
// RECURSIVE, BECAUSE A SECOND CHUNK LANDS IN THE SAME DIRECTORY. A plain mkdir threw EEXIST and killed the
// run before a single frame: the accumulation this file exists for could never happen.
mkdirSync(dir, { recursive: true });
const packDir = join(dir, 'measured');
const logs = join(dir, 'logs');
mkdirSync(packDir, { recursive: true });
mkdirSync(logs, { recursive: true });
const render = fileURLToPath(new URL('./render.mjs', import.meta.url));
const env = Object.fromEntries(
  Object.entries(process.env).filter(([key]) => !key.startsWith('HARNESS_')),
);
// FOUR ARMS, PER pack-arms.mjs. 390 and 768 are the finger widths; 1024 and 768-portrait are the
// tablet and the back-office screen. A pack of two arms is unmeasured for targets whatever it shows.
const ARM_LABELS = ['narrow', 'tablet', 'mid', 'desktop'];
const widths = [
  [390, 844],
  [768, 1024],
  [1024, 768],
  [1440, 1000],
];
const themes = ['light', 'dark'];
const run = (overrides) =>
  spawnSync(process.execPath, [render], {
    encoding: 'utf8',
    maxBuffer: 16 * 1024 * 1024,
    env: {
      ...env,
      HARNESS_PAGE: 'pos',
      HARNESS_OUT: join(dir, 'bundle'),
      HARNESS_RUN_DIR: dir,
      HARNESS_PACK: packDir,
      ...overrides,
    },
  });
const build = run({ HARNESS_BUILD_ONLY: '1' });
writeFileSync(join(logs, 'build.log'), `${build.stdout ?? ''}${build.stderr ?? ''}`);
if (build.status !== 0) throw new Error('Bundle build failed; see logs/build.log');

// THE GATES TRAVEL WITH THE PACK. A claim about `tsc` or `i18n` in a README cannot be re-checked from a
// message, so each gate's own output is written into the pack before a frame is shot - and a gate that fails
// writes its failure rather than being skipped.
{
  const gates = join(dir, 'gates');
  mkdirSync(gates, { recursive: true });
  const app = fileURLToPath(new URL('..', import.meta.url));
  const runs = [
    ['tsc.txt', join(app, 'node_modules/.bin/tsc'), ['--noEmit'], app],
    ['states.txt', 'npm', ['run', '--silent', 'check:states-queue'], app],
    ['i18n.txt', 'npm', ['run', '--silent', 'check:i18n'], app],
    ['harness-parses.txt', 'npm', ['run', '--silent', 'check:harness-parses'], app],
  ];
  for (const [file, command, args, cwd] of runs) {
    const out = spawnSync(command, args, { cwd, encoding: 'utf8', maxBuffer: 32 * 1024 * 1024 });
    writeFileSync(
      join(gates, file),
      `${out.stdout ?? ''}${out.stderr ?? ''}\nexit ${out.status}\n`,
    );
  }
}

// THE MANIFEST ACCUMULATES. Rebuilding it per invocation meant a chunk that outlived the execution window
// lost the states it had already written - a pipeline that punishes a lane for running longer than the
// window, which is a property of the machine and not of the work. The existing manifest is read, the states
// this run shoots replace their own entries, and everything else is kept. A verifier that finds an entry
// naming no file is the right place to notice a half-written chunk; the shooter forgetting it existed is not.
const previous = existsSync(join(dir, 'manifest.json'))
  ? JSON.parse(readFileSync(join(dir, 'manifest.json'), 'utf8'))
  : null;
const keepStates = new Set();
const manifest = {
  source:
    'Self-contained HTML capture of the real POS route with fixture endpoints; not an installed product or live API.',
  frames: [],
  // A CAPTURE THAT DID NOT HAPPEN IS NOT A FRAME. The writer used to push an entry first and fill its
  // file in afterwards, so a render-failed run left a row in the manifest naming a picture that was
  // never taken - eight of them in one night, pruned by hand. Failures are recorded here, beside the
  // frames rather than among them, and an entry reaches `frames` only once its file is on disk.
  failures: [],
  // THE PACK'S OWN COMMIT, BESIDE THE SIDECARS' OWN. A README that says "Commit (none)" over sidecars that
  // each name one is a document whose population is narrower than its claim.
  commit: null,
  // THE STATES THIS PACK INTENDS TO COVER, AND ANY IT DOES NOT. A state that disappears between chunks is
  // otherwise indistinguishable from one nobody ever asked for: the previous manifest had it, this one does
  // not, and nothing in the artefact says whether it was dropped on purpose or lost by a run that died.
  expected_states: Object.keys(keys),
  dropped: [],
  // THE KEYS EACH STATE EXISTS TO MEASURE. A null or absent one is a finding rather than a gap, which is
  // what stops a frame whose own measurement came back empty from reading as a measured zero.
  state_fields: {
    rx: ['hitAreas', 'payButton', 'targets'],
    'search-branch-a': ['hitAreas', 'targets'],
    'search-branch-b': ['hitAreas', 'targets'],
  },
  coverageGaps: [
    {
      state: 'invalid-qty',
      variant: 'two-line cart, one remaining valid line after edit',
      status: 'blocked-by-pre-shutter-gate',
      reason:
        'At 390/light the state assertion passed, but the sale-total uniqueness guard treated the sole valid line total and the equal cart total as duplicate text. The primary matrix uses the existing three-line cart and does not certify this variant.',
    },
  ],
};
if (previous) {
  manifest.commit = previous.commit ?? null;
  // DROPPED ENTRIES SURVIVE A CHUNK. The list was rebuilt per run, so a state dropped in an earlier chunk
  // and not re-shot in this one fell out of the manifest entirely - and the verifier's new rule reported it
  // as a state that disappeared, which is exactly what it had done.
  manifest.dropped = [...(previous.dropped ?? [])];
  manifest.state_fields = { ...(previous.state_fields ?? {}), ...manifest.state_fields };
  manifest.coverageGaps = [...(previous.coverageGaps ?? []), ...manifest.coverageGaps];
}
for (const name of selected.length ? selected : Object.keys(keys)) {
  const key = keys[name];
  keepStates.add(name);
  const definition = STATES[key];
  for (const theme of themes) {
    // ONE RUN PER THEME, FOUR ARMS IN IT. render.mjs refuses a run that omits a required arm, so a
    // per-width loop cannot work any more: the arms travel together and each frame's own sidecar says
    // which viewport it is.
    const log = `${name}-${theme}.log`;
    const shot = run({
      HARNESS_SKIP_BUILD: '1',
      HARNESS_STATE: key,
      HARNESS_WIDTHS: widths.map(([w, h], i) => `${w}:${h}:${ARM_LABELS[i]}`).join(','),
      HARNESS_THEMES: theme,
    });
    writeFileSync(join(logs, log), `${shot.stdout ?? ''}${shot.stderr ?? ''}`);
    const reports = readdirSync(packDir).filter(
      (file) => file.startsWith(`${key}-`) && file.endsWith(`-${theme}.pack.json`),
    );
    const error = shot.stderr?.split('\n').find((line) => line.startsWith('Error:'));
    for (const report of reports) {
      const measured = JSON.parse(readFileSync(join(packDir, report), 'utf8'));
      const hasEvidence =
        measured?.assertion?.state === key &&
        measured.assertion.measured?.ok === true &&
        Boolean(measured?.capture) &&
        existsSync(join(dir, basename(measured.capture)));
      const viewport = measured?.viewport ?? null;
      // CAPTURE, THEN CHECK THE FILE, THEN WRITE THE ENTRY. A sidecar is written by the renderer before
      // the frame lands, so its existence proves the state ran, not that a picture exists. The row is
      // only written once the file it names is on disk.
      if (!hasEvidence) {
        manifest.failures.push({
          state: name,
          harnessState: key,
          theme,
          status: 'not-captured',
          file: null,
          measured: measured?.assertion?.measured ?? null,
          issue: error || 'no frame file beside the sidecar',
          log: `logs/${log}`,
        });
        continue;
      }
      manifest.frames.push({
        state: name,
        harnessState: key,
        route: definition.route,
        reachedBy: definition.reachedBy,
        assertion: definition.assertionText,
        viewport: { width: viewport?.width ?? 0, height: viewport?.height ?? 0 },
        theme,
        status: hasEvidence
          ? shot.status === 0
            ? 'captured'
            : 'captured-pack-failed'
          : 'not-captured',
        file: hasEvidence ? basename(measured.capture) : null,
        pack: `measured/${report}`,
        sourceCommit: measured?.provenance?.bundle?.sourceCommit ?? null,
        measured: measured?.assertion?.measured ?? null,
        // THE KEYS state_fields NAMES LIVE ON THE FRAME ENTRY, not only in the sidecar: the verifier reads
        // frame[key], so a pack that measured everything and summarised nothing read as unmeasured.
        hitAreas: measured?.hitAreas
          ? {
              floor: measured.hitAreas.floor,
              floorApplies: measured.hitAreas.floorApplies,
              count: measured.hitAreas.count,
              underFloor: measured.hitAreas.underFloor,
            }
          : null,
        payButton: measured?.payButton ?? null,
        targets: measured?.targets ? { count: measured.targets.length } : null,
        issue:
          hasEvidence && shot.status === 0
            ? null
            : error ||
              (shot.status === 0 ? null : `Renderer exited with status ${shot.status}; see log.`),
        log: `logs/${log}`,
      });
    }
    if (reports.length === 0) {
      manifest.failures.push({
        state: name,
        harnessState: key,
        route: definition.route,
        reachedBy: definition.reachedBy,
        assertion: definition.assertionText,
        viewport: { width: 0, height: 0 },
        theme,
        status: 'not-captured',
        file: null,
        pack: null,
        sourceCommit: null,
        measured: null,
        issue: error || 'no sidecar written',
        log: `logs/${log}`,
      });
    }
    // THE VERIFIER LOOKS FOR `<frame>.json` BESIDE THE PNG. The harness writes `<frame>.pack.json`, so a
    // pack of perfect sidecars read as "0 sidecar(s) checked" - the artefact was there and the reader could
    // not see it. The alias is written rather than the original renamed, because the harness's own name is
    // what its other tools read.
    for (const report of readdirSync(packDir).filter((f) => f.endsWith('.pack.json'))) {
      const png = join(dir, report.replace(/\.pack\.json$/, '.png'));
      if (!existsSync(png)) continue;
      copyFileSync(join(packDir, report), join(dir, report.replace(/\.pack\.json$/, '.json')));
    }
    console.log(name, theme, shot.status === 0 ? 'ok' : 'render-failed');
  }
}
// THE MANIFEST IS DERIVED FROM WHAT IS ON DISK, NOT ACCUMULATED IN A FILE. Twice tonight a record
// forgot what the artefact already knew: an entry written before its picture existed, and a manifest
// written after every theme and merged only from itself, so a killed run truncated it and the next run
// merged from the truncated copy. The disk had 92 frames and the record had 24. The frames are the
// source of truth now: this run's states are rebuilt from their sidecars, and a frame reaches the
// manifest only if its file is on disk.
const derived = [];
for (const report of readdirSync(packDir).filter((f) => f.endsWith('.pack.json'))) {
  let measured;
  try {
    measured = JSON.parse(readFileSync(join(packDir, report), 'utf8'));
  } catch {
    continue;
  }
  const key = measured?.assertion?.state;
  // EVERY STATE THE PACK DECLARES, not only this run's: the sidecars on disk are the record of every
  // frame the pack has ever written, and a run that shot one state should not be able to shrink the
  // pack to that state. This is the recovery path for a truncated manifest as well as the writer.
  if (!key || !Object.values(keys).includes(key)) continue;
  if (!measured?.capture || !existsSync(join(dir, basename(measured.capture)))) continue;
  if (measured?.assertion?.measured?.ok !== true) continue;
  const name = Object.keys(keys).find((n) => keys[n] === key);
  const definition = STATES[key] ?? {};
  const viewport = measured?.viewport ?? null;
  derived.push({
    state: name,
    harnessState: key,
    route: definition.route,
    reachedBy: definition.reachedBy,
    assertion: definition.assertionText,
    viewport: { width: viewport?.width ?? 0, height: viewport?.height ?? 0 },
    theme: measured?.theme ?? null,
    status: 'captured',
    file: basename(measured.capture),
    pack: `measured/${report}`,
    sourceCommit: measured?.provenance?.bundle?.sourceCommit ?? null,
    measured: measured?.assertion?.measured ?? null,
    hitAreas: measured?.hitAreas
      ? {
          floor: measured.hitAreas.floor,
          floorApplies: measured.hitAreas.floorApplies,
          count: measured.hitAreas.count,
          underFloor: measured.hitAreas.underFloor,
        }
      : null,
    payButton: measured?.payButton ?? null,
    targets: measured?.targets ? { count: measured.targets.length } : null,
    issue: null,
    log: `logs/${name}-${measured?.theme ?? 'light'}.log`,
  });
}
// ONE ROW PER FRAME FILE: a state shot twice in one night (a re-shoot) must not appear twice.
// ONE FRAME PER CELL, AND THE NEWEST FILE WINS. A state re-shot with a different fixture writes a
// different filename into the same cell (state x arm x theme), so keying by filename left two frames
// in one cell - the matrix stops adding up and a reader cannot tell which picture the pack means.
// The cell is the identity; the file mtime decides which of them is the current one.
const byCell = new Map();
const mtime = (file) => {
  try {
    return statSync(join(dir, file)).mtimeMs;
  } catch {
    return 0;
  }
};
for (const frame of [...derived, ...manifest.frames]) {
  if (!frame.file) continue;
  if (!existsSync(join(dir, frame.file))) continue;
  const cell = `${frame.state}/${frame.viewport?.width}x${frame.viewport?.height}/${frame.theme}`;
  const held = byCell.get(cell);
  if (!held || mtime(frame.file) >= mtime(held.file)) byCell.set(cell, frame);
}
manifest.frames = [...byCell.values()];

// A STATE THIS RUN FAILED TO SHOOT IS RECORDED AS DROPPED, WITH THE REASON. Silence is what the verifier
// refuses; a reason is what makes the pack readable six hours later.
for (const name of keepStates) {
  const shot = manifest.frames.some((frame) => frame.state === name && frame.file);
  if (shot) continue;
  if (manifest.dropped.some((entry) => entry.state === name)) continue;
  const failure = manifest.failures.find((entry) => entry.state === name)?.issue ?? 'not reached';
  manifest.dropped.push({ state: name, because: failure });
}

// ONE FAILURE PER STATE AND THEME, NOT ONE PER ARM. The renderer writes a sidecar per arm, so a state that
// failed at four arms recorded the same failure four times - eight rows for two states, which is a count that
// overstates how many things went wrong. The first arm's message is kept: it names the assertion and the
// measured values, and the arms do not disagree about why.
{
  const seen = new Set();
  manifest.failures = manifest.failures.filter((entry) => {
    const id = `${entry.state}/${entry.theme}`;
    if (seen.has(id)) return false;
    seen.add(id);
    return true;
  });
}

// MERGE THE CHUNKS. Everything the previous manifest carried for a state this run did not shoot is kept.
if (previous) {
  const carried = (previous.frames ?? []).filter((frame) => !keepStates.has(frame.state));
  manifest.frames = [...carried, ...manifest.frames];
}
// THE COMMIT IS READ FROM THE FRAMES THEMSELVES, on every run. A first chunk has no previous manifest to
// inherit it from, and a manifest whose commit is null while its sidecars each name one is the exact defect
// the README generator prints as "Commit (none)".
manifest.commit ??= manifest.frames.find((frame) => frame.sourceCommit)?.sourceCommit ?? null;
// A FRAME FROM AN EARLIER CHUNK WAS SHOT AT AN EARLIER HEAD, AND THE PACK SAYS SO. Chunks are built across
// several runs and each run rebuilds the bundle, so a pack assembled over a night legitimately carries frames
// from more than one commit. Recording that is the difference between provenance and a provenance-shaped
// claim; the verifier accepts it exactly when it is declared.
for (const frame of manifest.frames) {
  const shotAt = String(frame.sourceCommit ?? '');
  const packAt = String(manifest.commit ?? '');
  frame.olderHead = Boolean(
    shotAt && packAt && !packAt.startsWith(shotAt) && !shotAt.startsWith(packAt),
  );
}
// ONE FRAME PER CELL, LAST THING BEFORE THE WRITE. The merge with `previous` re-adds carried entries
// after the derivation, so a dedupe that ran before it would be undone by it - which is exactly what
// happened: three frames in every cell. The cell is state x arm x theme; the newest file wins.
{
  const cells = new Map();
  const mtimeOf = (file) => {
    try {
      return statSync(join(dir, file)).mtimeMs;
    } catch {
      return 0;
    }
  };
  for (const frame of manifest.frames) {
    if (!frame.file || !existsSync(join(dir, frame.file))) continue;
    const cell = `${frame.state}/${frame.viewport?.width}x${frame.viewport?.height}/${frame.theme}`;
    const held = cells.get(cell);
    if (!held || mtimeOf(frame.file) >= mtimeOf(held.file)) cells.set(cell, frame);
  }
  manifest.frames = [...cells.values()];
}
writeFileSync(join(dir, 'manifest.json'), `${JSON.stringify(manifest, null, 2)}\n`);

// A retained frame with a rejected pack is still evidence of its state, not a green run.
if (manifest.frames.some(({ status }) => status !== 'captured')) process.exitCode = 1;
