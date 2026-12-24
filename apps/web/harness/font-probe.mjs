#!/usr/bin/env node
// THE LEGIBILITY PROBE, STANDALONE, SO THE PLANT CAN BE RE-RUN BY ANYONE.
//
// The capture gate in render.mjs refuses a frame whose face cannot be read at UI size. A gate is
// only a gate once it has been shown to fail, and the face it was built against is no longer in the
// tree - so this script runs the SAME metric against any font file you hand it:
//
//   node harness/font-probe.mjs <file.woff2>     judge that file
//   node harness/font-probe.mjs                  judge the system stack the product declares
//
// It prints the numbers and exits 1 when the face fails. The defective file to prove it against is
// @fontsource-variable/cairo@5.2.7's cairo-arabic-wght-normal.woff2 (sha256 748022f50c427456…),
// which measured 0.369; the declared stack measures 0.539. The floor is 0.45.
import { execFileSync } from 'node:child_process';
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const FLOOR = 0.45;
const CHROME = '/usr/bin/google-chrome-stable';
const STACK = (
  readFileSync(new URL('../src/app/globals.css', import.meta.url), 'utf8').match(
    /--font-arabic:\s*([^;]+);/,
  )?.[1] ?? ''
).trim();

// THE STACK IS A LIST, AND EVERY ENTRY IN IT IS A CLAIM. The first version measured the stack as one
// string and printed it, so a stack with an empty entry ("Cairo, , sans-serif") measured the fallback
// and passed, and deleting a family from it changed nothing visible: the browser fell through to the
// next one and the number stayed green. Both are the same defect - the probe was reporting on whatever
// rendered rather than on what the product declares - so each family is measured on its own against a
// control family that cannot exist. A family whose number equals the control's is not installed, and the
// probe says so instead of counting the fallback as the declared face.
const file = process.argv[2];
const CONTROL = 'pharmaos-no-such-face-zz9';
const families = file
  ? [`'ProbeFace'`]
  : STACK.split(',')
      .map((family) => family.trim())
      .filter((family) => family.length > 0);
const emptyEntries = file
  ? 0
  : STACK.split(',').filter((family) => family.trim().length === 0).length;
const face = families[0] ?? '';
const fontFace = file
  ? `@font-face{font-family:'ProbeFace';src:url(data:font/woff2;base64,${readFileSync(file).toString('base64')}) format('woff2');font-weight:400}`
  : '';

const page = `<!doctype html><meta charset=utf-8><style>${fontFace}</style><pre id=out>pending</pre><script>
const fam = ${JSON.stringify(face)};
const fams = ${JSON.stringify(families.length ? families : [face])};
const cv = document.createElement('canvas');
const ctx = cv.getContext('2d', { willReadFrequently: true });
const mask = (text, px, family) => {
  cv.width = Math.ceil(px * 12); cv.height = Math.ceil(px * 6);
  ctx.clearRect(0, 0, cv.width, cv.height);
  ctx.font = px + 'px ' + (family ?? fam);
  ctx.textBaseline = 'top'; ctx.fillStyle = '#000';
  ctx.fillText(text, px, px);
  const d = ctx.getImageData(0, 0, cv.width, cv.height).data;
  const m = new Uint8Array(cv.width * cv.height);
  let x0 = 1e9, x1 = -1, y0 = 1e9, y1 = -1;
  for (let i = 0, q = 3; i < m.length; i++, q += 4) {
    if (d[q] > 40) { m[i] = 1; const x = i % cv.width, y = (i / cv.width) | 0;
      if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
  }
  const n = 64, out = new Float64Array(n * n);
  const bw = x1 - x0 + 1, bh = y1 - y0 + 1;
  for (let gy = 0; gy < n; gy++) for (let gx = 0; gx < n; gx++) {
    const sx = x0 + Math.min(bw - 1, Math.round((gx + 0.5) * bw / n));
    const sy = y0 + Math.min(bh - 1, Math.round((gy + 0.5) * bh / n));
    out[gy * n + gx] = m[sy * cv.width + sx];
  }
  return out;
};
// THE MEASUREMENT WAITS FOR THE FACE, and the first version of this script did not: it rasterised at
// parse time, measured the fallback, and reported the defective Cairo as 0.561 - a PASS on the face
// it was built to catch. The plant caught the instrument, which is the only reason to keep one.
const ratioFor = (family) => {
  const A = mask('\\u0648', 40, family), B = mask('g', 40, family);
  let diff = 0; for (let i = 0; i < A.length; i++) diff += Math.abs(A[i] - B[i]);
  return +(diff / A.length).toFixed(3);
};
Promise.all(fams.map((f) => document.fonts.load('40px ' + f))).then(() => {
  const control = ratioFor(${JSON.stringify(CONTROL)});
  const measured = fams.map((f) => ({ fam: f, wawVsG: ratioFor(f), installed: ratioFor(f) !== control }));
  document.getElementById('out').textContent = JSON.stringify({ fam, control, measured });
});
</script>`;

const dir = mkdtempSync(join(tmpdir(), 'font-probe-'));
const file_ = join(dir, 'probe.html');
writeFileSync(file_, page);
const dom = execFileSync(
  CHROME,
  [
    '--headless',
    '--disable-gpu',
    '--no-sandbox',
    '--virtual-time-budget=4000',
    '--dump-dom',
    `file://${file_}`,
  ],
  { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] },
);
const out = dom.match(/\[\{|\{"fam".*\}/)?.[0];
if (!out) {
  console.error('probe produced no measurement - the page did not run');
  process.exit(2);
}
const { fam, control, measured } = JSON.parse(out);
let failed = false;

// AN EMPTY ENTRY IS A DEFECT, NOT A SEPARATOR. A stack with a dangling comma used to measure the
// fallback and pass; the entry is named here and the probe exits 1.
if (emptyEntries > 0) {
  console.error(
    `FAIL the declared stack has ${emptyEntries} empty entr${emptyEntries === 1 ? 'y' : 'ies'} in it: ` +
      `${JSON.stringify(STACK)}. An empty family names nothing and the browser falls through it silently.`,
  );
  failed = true;
}

console.log(`control: a family that cannot exist measures ${control} - anything equal to it is not installed`);
for (const { fam: family, wawVsG, installed } of measured) {
  const verdict = !installed ? 'not installed' : wawVsG < FLOOR ? 'FAIL' : 'PASS';
  console.log(`  ${verdict.padEnd(13)} waw-vs-g ${String(wawVsG).padStart(6)} (floor ${FLOOR})  ${family}`);
}

// THE VERDICT COMES FROM THE FIRST FAMILY THAT IS ACTUALLY THERE. The stack's first entry is the face
// the product intends; a machine that lacks it renders the next one, and saying which one decided the
// number is the difference between "the declared face is legible" and "something legible rendered".
const installed = measured.filter((entry) => entry.installed);
if (installed.length === 0) {
  console.error(
    'FAIL not one family in the declared stack is installed: every number above is the browser default, ' +
      'which is the fallback measured as if it were the product\'s face.',
  );
  failed = true;
} else {
  const decider = installed[0];
  const first = measured[0];
  if (first && !first.installed) {
    // THREE STATES, NOT TWO (ruled 24 Dec). The declared first face is what the product intends, and on
    // this machine it is not there, so the number above was measured on a face the product did not choose.
    // Reporting that as a PASS is how the audit found this gate green with Noto Naskh deleted; reporting
    // it as FAIL fails every run for a fact about the runner, and a gate that is always red is one nobody
    // reads. NOT MEASURED is the only true answer here, and the register counts it in the unproven column.
    //
    // ON THE DEVICE IT IS A DEFECT, NOT AN ABSENCE. Windows is the machine the product ships to; a face
    // the product declares and the device does not have is something a pharmacy would see, so there it
    // fails instead of abstaining.
    const where = `${process.platform} ${process.arch}, ${process.version}`;
    if (process.platform === 'win32') {
      console.error(
        `FAIL the device does not have the face the product declares first: ${first.fam}. ` +
          `Declared stack: ${JSON.stringify(STACK)}. The number above (${decider.wawVsG}) came from ` +
          `${decider.fam}, which is not the face the product chose.`,
      );
      failed = true;
    } else {
      console.log(
        `NOT MEASURED: the product declares ${first.fam} first and this machine (${where}) does not have ` +
          `it, so the ${decider.wawVsG} above is ${decider.fam}, not the declared face. Only a machine ` +
          'that has the face can measure it.',
      );
      if (file) console.log(`      file: ${file}`);
      process.exit(78);
    }
  }
  if (decider.wawVsG < FLOOR) {
    console.error(`FAIL waw-vs-g ${decider.wawVsG} below the floor ${FLOOR} in ${decider.fam}`);
    failed = true;
  } else {
    console.log(`PASS waw-vs-g ${decider.wawVsG} (floor ${FLOOR}) in ${decider.fam}`);
  }
}
if (file) console.log(`      file: ${file}`);
process.exit(failed ? 1 : 0);
