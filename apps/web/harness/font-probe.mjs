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

const file = process.argv[2];
const face = file ? `'ProbeFace'` : STACK;
const fontFace = file
  ? `@font-face{font-family:'ProbeFace';src:url(data:font/woff2;base64,${readFileSync(file).toString('base64')}) format('woff2');font-weight:400}`
  : '';

const page = `<!doctype html><meta charset=utf-8><style>${fontFace}</style><pre id=out>pending</pre><script>
const fam = ${JSON.stringify(face)};
const cv = document.createElement('canvas');
const ctx = cv.getContext('2d', { willReadFrequently: true });
const mask = (text, px) => {
  cv.width = Math.ceil(px * 12); cv.height = Math.ceil(px * 6);
  ctx.clearRect(0, 0, cv.width, cv.height);
  ctx.font = px + 'px ' + fam;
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
document.fonts.load('40px ' + fam).then(() => {
  const A = mask('\\u0648', 40), B = mask('g', 40);
  let diff = 0; for (let i = 0; i < A.length; i++) diff += Math.abs(A[i] - B[i]);
  document.getElementById('out').textContent = JSON.stringify({ fam, wawVsG: +(diff / A.length).toFixed(3) });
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
const { fam, wawVsG } = JSON.parse(out);
const verdict = wawVsG < FLOOR ? 'FAIL' : 'PASS';
console.log(`${verdict} waw-vs-g ${wawVsG} (floor ${FLOOR}) in ${fam}`);
if (file) console.log(`      file: ${file}`);
process.exit(verdict === 'FAIL' ? 1 : 0);
