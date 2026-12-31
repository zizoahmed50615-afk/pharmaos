// PAINTED GATE: a control with a full-size box and no pixels.
//
// THE DEFECT THIS EXISTS FOR. The home screen's counting tiles row paints three tiles at 1440, two at 390
// and one at 320, while its own manifest lists all three with full-size boxes at every width. So a control
// exists, has a rect, is inside the viewport, has no clipped label, and is not painted. Every other gate in
// this harness passes it by construction: a rect test passes it, clippedText passes it (nothing is clipped,
// nothing is drawn), a viewport test passes it, and even check-x-scroll passes it because the tile is inside
// the viewport and outside its own card.
//
// IT MUST BE MEASURED FROM THE FRAME'S PIXELS, NOT FROM THE DOM. This defect exists only in the paint, which
// is why nothing that reads the DOM can see it. So this gate screenshots the page through CDP, decodes the
// PNG itself, and asks a question about colours.
//
// TWO RULES, because there are two ways to be invisible.
//   1. NOTHING WAS DRAWN. The pixels inside the rect are one colour and that colour is also what surrounds
//      the control - no background, no border, no label. Uniform alone is not a failure: a white button on a
//      white card is painted, and a rule that failed every uniform rect would fail half the product.
//   2. THE LABEL WAS NOT DRAWN. A control that CARRIES TEXT must have more than one distinct colour inside
//      its rect. A coloured tile with no label is a tile a pharmacist cannot read, and it passes rule 1
//      because its background is drawn - which is exactly the case that matters and the one the first
//      version of this gate would have called painted.
//
// THE PLANT, BOTH WAYS. `--self-test` renders two fixtures: a div with a box and no pixels (must be
// `unpainted`) and a white button with a border on a white card (must be `painted`). A gate that has only
// ever said "clean" cannot be told from a gate that is broken.
//
// Usage: node harness/check-painted.mjs [--widths 390,1440] [--pages home,pos,...] [--self-test]

import { requireProductFace } from './font-guard.mjs';
import { spawn } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { inflateSync } from 'node:zlib';
import { measuredOn } from './measured-on.mjs';
import { attachFetch } from './net.mjs';

let faceChecked = false;
let faceLine = '';
const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = argv.indexOf(flag);
  return at === -1 ? fallback : argv[at + 1];
};
const WIDTHS = value('--widths', '390,1440')
  .split(',')
  .map(Number)
  .filter((n) => Number.isFinite(n) && n > 0);
const DIST = process.env.HARNESS_DIST || '/tmp/harness/dist';
// THE PAGE THIS MEASURES IS BUILT BY ANOTHER STEP, AND IT WAS NOT THERE. In CI on 22 Dec the
// bundle was rendered five steps after this gate ran, so it swept an empty path and printed no
// population sentence at all - which reads as a gate that forgot to say what it measured rather
// than a job that ran things in the wrong order. Exit 78 is what gate.mjs counts as COULD-NOT-RUN.
if (!existsSync(`${DIST}/page.html`)) {
  console.error(
    `NOT MEASURED  painted: no harness bundle at ${DIST}/page.html. Nothing was measured, so this is not a pass - run render.mjs first.`,
  );
  process.exit(78);
}
const CHROME = process.env.CHROME || '/usr/bin/google-chrome-stable';
const PORT = Number(process.env.PAINTED_PORT || 9444);
// A ring this many pixels outside the control, compared with the control's own pixels.
const RING = 6;

const pageBook = JSON.parse(
  readFileSync(new URL('./target-size-pages.json', import.meta.url), 'utf8'),
);
const ALL_PAGES = [
  ...new Set([
    ...Object.values(pageBook.mapping).filter((v) => typeof v === 'string'),
    ...(pageBook.harness_only ?? []),
  ]),
];
// A PAGE WHOSE CONTENT IS ON PAPER IS NOT ON SCREEN. receipt sits in harness_only, so every page sweep
// walked it, found nothing on the display and reported a pass - the exact failure harness/print-only.mjs
// was written for. The page list names the print-only pages now, each sweep subtracts them, and the run
// says so rather than counting an empty page as clean. render.mjs measures them under print emulation.
const PRINT_ONLY = new Set(pageBook.print_only ?? []);
const SWEEP_PAGES = ALL_PAGES.filter((page) => !PRINT_ONLY.has(page));
if (PRINT_ONLY.size) {
  console.log(
    `  print-only page(s) not swept here: ${[...PRINT_ONLY].join(', ')} - their content is not on the display; render.mjs measures them under print emulation`,
  );
}
const requested = value('--pages');
if (requested) {
  const unknown = requested
    .split(',')
    .map((p) => p.trim())
    .filter(Boolean)
    .filter((p) => !ALL_PAGES.includes(p));
  if (unknown.length) {
    console.error(
      `REFUSING: --pages named ${unknown.join(', ')}, which the harness does not have.`,
    );
    process.exit(2);
  }
}
const PAGES = requested
  ? SWEEP_PAGES.filter((p) =>
      requested
        .split(',')
        .map((x) => x.trim())
        .includes(p),
    )
  : SWEEP_PAGES;

// ---------------------------------------------------------------- the predicate
// THE SAME CONTROL SET check:target-size measures, so the two gates cannot disagree about what a control is.
const CONTROLS = `(() => {
  const pathOf = (el) => {
    const parts = [];
    for (let n = el; n && n.nodeType === 1 && parts.length < 6; n = n.parentElement) {
      let s = n.tagName.toLowerCase();
      if (n.id) { s += '#' + n.id; parts.unshift(s); break; }
      const cls = (n.getAttribute('class') || '').split(/\\s+/).filter(Boolean).slice(0, 2);
      if (cls.length) s += '.' + cls.join('.');
      parts.unshift(s);
    }
    return parts.join('>');
  };
  const sel = 'button, a[href], input, select, textarea, [role="button"], [role="menuitem"], [role="option"], [tabindex]';
  const out = [];
  const seen = document.querySelectorAll(sel);
  for (let i = 0; i < seen.length; i += 1) {
    const el = seen[i];
    const r = el.getBoundingClientRect();
    if (r.width < 8 || r.height < 8) continue;
    // A CONTROL THAT IS OFF-SCREEN IS NOT THIS GATE'S QUESTION: it has no pixels to be missing yet.
    if (r.bottom <= 0 || r.top >= innerHeight || r.right <= 0 || r.left >= innerWidth) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || Number(cs.opacity) === 0) continue;
    // A CONTROL WITH NO TEXT OF ITS OWN IS STILL A CONTROL, but the defect this gate is for is a control a
    // person is meant to read and press; an empty input's box is its border and that is painted or not.
    const text = ((el.textContent || '') + ' ' + (el.getAttribute('aria-label') || '') + ' ' + (el.getAttribute('title') || '')).replace(/\\s+/g, ' ').trim();
    // PAINT SUPPRESSED BY AN ANCESTOR IS NOT AN UNPAINTED CONTROL. A closed <details> hides its content
    // with content-visibility, so the control keeps its rect and has no pixels - and the verdict read "the
    // label was not drawn" about a button nobody can see. Measured on the licence screen at 1440, 25 Dec
    // 2026: the «نسخ» button inside the collapsed "للدفع الفني" disclosure. Same rule as the frame edge: the
    // instrument does not fail what it cannot see, and it names what it skipped.
    let hiddenByClosedDetails = false;
    for (let a = el; a && a !== document.body; a = a.parentElement) {
      if (a.tagName === 'DETAILS' && !a.open) {
        const sum = a.querySelector(':scope > summary');
        hiddenByClosedDetails = !(sum && sum.contains(el));
        break;
      }
    }
    if (hiddenByClosedDetails) {
      out.push({ path: pathOf(el), tag: el.tagName.toLowerCase(), text: text.slice(0, 50), hasText: text.length > 0, x: 0, y: 0, w: Math.round(r.width), h: Math.round(r.height), fullyInside: true, hiddenByClosedDetails: true });
      continue;
    }
    out.push({
      path: pathOf(el),
      tag: el.tagName.toLowerCase(),
      text: text.slice(0, 50),
      hasText: text.length > 0,
      // FULLY INSIDE THE VIEWPORT, OR ONLY PART OF IT. The frame is 844 tall and the page is taller, so a
      // control at the bottom edge is caught half-painted by a capture that ends at the edge: the pixels
      // inside its own rect that exist are the band above its label, which is one colour, and the verdict
      // was "the label was not drawn" about a button that is drawn. Measured on the audit sheet at 1440,
      // 25 Dec 2026: the row-12 details button, 44x44 at the frame's bottom edge. A control the frame
      // cuts is NOT MEASURED, and it is named as such rather than counted either way.
      fullyInside: r.top >= 0 && r.left >= 0 && r.bottom <= innerHeight && r.right <= innerWidth,
      x: Math.max(0, Math.round(r.left)),
      y: Math.max(0, Math.round(r.top)),
      w: Math.round(r.width),
      h: Math.round(r.height),
    });
  }
  return JSON.stringify({
    controls: out,
    pageMissing: document.documentElement.dataset.harnessPageMissing ?? null,
    renderedPage: document.documentElement.dataset.harnessPage ?? null,
  });
})()`;

// ------------------------------------------------------------------- png decode
// CHROME HANDS BACK A PNG AND NODE HAS NO IMAGE LIBRARY HERE, so the file decodes its own: chunks, inflate,
// and the five per-line filters. 8-bit RGB or RGBA only, which is what a screenshot is.
function decodePng(buf) {
  let pos = 8;
  let width = 0;
  let height = 0;
  let colorType = 0;
  let bitDepth = 0;
  const idat = [];
  while (pos < buf.length) {
    const len = buf.readUInt32BE(pos);
    const type = buf.toString('ascii', pos + 4, pos + 8);
    const data = buf.subarray(pos + 8, pos + 8 + len);
    if (type === 'IHDR') {
      width = data.readUInt32BE(0);
      height = data.readUInt32BE(4);
      bitDepth = data[8];
      colorType = data[9];
    } else if (type === 'IDAT') idat.push(data);
    else if (type === 'IEND') break;
    pos += 12 + len;
  }
  const bpp = colorType === 6 ? 4 : colorType === 2 ? 3 : 0;
  if (!bpp || bitDepth !== 8)
    throw new Error(`unsupported png (colorType ${colorType}, depth ${bitDepth})`);
  const raw = inflateSync(Buffer.concat(idat));
  const stride = width * bpp;
  const out = Buffer.alloc(width * height * bpp);
  let prev = Buffer.alloc(stride);
  for (let y = 0; y < height; y += 1) {
    const filter = raw[y * (stride + 1)];
    const line = raw.subarray(y * (stride + 1) + 1, (y + 1) * (stride + 1));
    const cur = Buffer.alloc(stride);
    for (let x = 0; x < stride; x += 1) {
      const a = x >= bpp ? cur[x - bpp] : 0;
      const b = prev[x];
      const c = x >= bpp ? prev[x - bpp] : 0;
      let v = line[x];
      if (filter === 1) v += a;
      else if (filter === 2) v += b;
      else if (filter === 3) v += (a + b) >> 1;
      else if (filter === 4) {
        const p = a + b - c;
        const pa = Math.abs(p - a);
        const pb = Math.abs(p - b);
        const pc = Math.abs(p - c);
        v += pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
      }
      cur[x] = v & 255;
    }
    cur.copy(out, y * stride);
    prev = cur;
  }
  return { width, height, bpp, data: out };
}

const key = (img, x, y) => {
  const at = (y * img.width + x) * img.bpp;
  return (img.data[at] << 16) | (img.data[at + 1] << 8) | img.data[at + 2];
};

// THE VERDICT IS A PURE FUNCTION OF THE PIXELS, and the self-test goes through the same one.
export function paintVerdict(img, box) {
  const x0 = Math.max(0, box.x);
  const y0 = Math.max(0, box.y);
  const x1 = Math.min(img.width - 1, box.x + box.w - 1);
  const y1 = Math.min(img.height - 1, box.y + box.h - 1);
  if (x1 - x0 < 2 || y1 - y0 < 2)
    return { verdict: 'skipped', why: 'the box is too small to sample' };
  const inside = new Set();
  for (let y = y0; y <= y1; y += 2) for (let x = x0; x <= x1; x += 2) inside.add(key(img, x, y));
  // THE RING JUST OUTSIDE. Sampled on all four sides at the same stride, and the corners are skipped: a
  // corner belongs to neither the control nor the band beside it, and a rounded radius would poison both.
  const outside = new Set();
  for (let y = y0; y <= y1; y += 2) {
    for (const x of [x0 - RING, x0 - RING - 1, x1 + RING, x1 + RING + 1]) {
      if (x >= 0 && x < img.width) outside.add(key(img, x, y));
    }
  }
  for (let x = x0; x <= x1; x += 2) {
    for (const y of [y0 - RING, y0 - RING - 1, y1 + RING, y1 + RING + 1]) {
      if (y >= 0 && y < img.height) outside.add(key(img, x, y));
    }
  }
  const uniformInside = inside.size === 1;
  const insideColors = [...inside];
  const onlyBackground = insideColors.every((c) => outside.has(c));
  if (uniformInside && box.hasText) {
    return {
      verdict: 'unpainted',
      why: `carries text but its whole box is one colour (#${insideColors[0].toString(16).padStart(6, '0')}) - the label was not drawn`,
      inside: inside.size,
      outside: outside.size,
    };
  }
  if (uniformInside && onlyBackground) {
    return {
      verdict: 'unpainted',
      why: `one colour (#${insideColors[0].toString(16).padStart(6, '0')}) across the whole box, and that colour is also what surrounds it`,
      inside: inside.size,
      outside: outside.size,
    };
  }
  return { verdict: 'painted', why: '', inside: inside.size, outside: outside.size };
}

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const chrome = spawn(CHROME, [
  '--headless=new',
  '--disable-gpu',
  '--no-sandbox',
  '--hide-scrollbars',
  `--user-data-dir=/tmp/chrome-painted-${process.pid}`,
  '--allow-file-access-from-files',
  `--remote-debugging-port=${PORT}`,
  'about:blank',
]);
chrome.stderr.on('data', () => {});
process.on('exit', () => chrome.kill('SIGKILL'));
const json = async (p) => (await attachFetch(`http://127.0.0.1:${PORT}${p}`)).json();
let wsUrl;
for (let i = 0; i < 80 && !wsUrl; i += 1) {
  try {
    const v = await json('/json/version');
    if (v.webSocketDebuggerUrl) wsUrl = v.webSocketDebuggerUrl;
  } catch {
    /* Chrome is not listening yet; the loop polls until it is. */
  }
  if (!wsUrl) await wait(250);
}
if (!wsUrl) {
  console.error('NOT RUN  chrome never answered, so no pixel was sampled');
  process.exit(2);
}
const sock = new WebSocket(wsUrl);
await new Promise((r) => sock.addEventListener('open', r, { once: true }));
let id = 0;
const pending = new Map();
sock.addEventListener('message', (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) {
    pending.get(m.id)(m);
    pending.delete(m.id);
  }
});
const send = (method, params = {}, sessionId) => {
  id += 1;
  const msg = { id, method, params };
  if (sessionId) msg.sessionId = sessionId;
  sock.send(JSON.stringify(msg));
  return new Promise((r) => pending.set(id, r));
};
const { result: target } = await send('Target.createTarget', { url: 'about:blank' });
const { result: attached } = await send('Target.attachToTarget', {
  targetId: target.targetId,
  flatten: true,
});
const S = attached.sessionId;
await send('Page.enable', {}, S);
await send('Runtime.enable', {}, S);

const measure = async (url, width) => {
  await send(
    'Emulation.setDeviceMetricsOverride',
    { width, height: 844, deviceScaleFactor: 1, mobile: width < 500 },
    S,
  );
  await send('Page.navigate', { url }, S);
  await wait(3200);
  if (!faceChecked) {
    const evaluate = async (expression) => {
      const r = await send(
        'Runtime.evaluate',
        { expression, returnByValue: true, awaitPromise: true },
        S,
      );
      return r.result.result.value;
    };
    faceLine = await requireProductFace(evaluate, 'painted');
    faceChecked = true;
  }
  const ev = await send('Runtime.evaluate', { expression: CONTROLS, returnByValue: true }, S);
  const data = JSON.parse(ev.result.result.value || '{}');
  const shot = await send(
    'Page.captureScreenshot',
    { format: 'png', captureBeyondViewport: false },
    S,
  );
  const raw = Buffer.from(shot.result.data, 'base64');
  if (process.env.PAINTED_DUMP) {
    const { writeFileSync } = await import('node:fs');
    writeFileSync(process.env.PAINTED_DUMP, raw);
  }
  const img = decodePng(raw);
  return { ...data, img };
};

/* -------------------------------------------------------------------- self-test */
if (argv.includes('--self-test')) {
  // THE VIEWPORT META IS LOAD-BEARING IN A FIXTURE. Without it Chrome lays the page out at 980px and scales it
  // into the emulated width, so the screenshot is the page at a third of its size and every rect misses the
  // pixels it names. The harness pages all carry one; a data: fixture does not inherit it.
  const blank = `<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
  <body style="margin:0;background:#ffffff">
    <div id="tile" role="button" aria-label="لوحة" style="width:150px;height:60px;margin:20px"></div>
  </body></html>`;
  const button = `<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
  <body style="margin:0;background:#ffffff">
    <div style="width:300px;height:120px;background:#ffffff;padding:20px">
      <button id="b" style="width:150px;height:44px;background:#ffffff;border:1px solid #d0d0d0">حفظ</button>
    </div>
  </body></html>`;
  const blankShot = await measure(`data:text/html;charset=utf-8,${encodeURIComponent(blank)}`, 390);
  // THE CASE THAT MATTERS: a tile with a coloured background and no label drawn in it. Rule 1 passes it -
  // its background is painted - and a pharmacist still cannot read it.
  const blankTile = `<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
  <body style="margin:0;background:#ffffff">
    <div role="button" aria-label="لوحة" style="width:150px;height:60px;margin:20px;background:#e8eef7"></div>
  </body></html>`;
  const blankTileShot = await measure(
    `data:text/html;charset=utf-8,${encodeURIComponent(blankTile)}`,
    390,
  );
  const buttonShot = await measure(
    `data:text/html;charset=utf-8,${encodeURIComponent(button)}`,
    390,
  );
  const tile = blankShot.controls.find((c) => c.tag === 'div') ?? blankShot.controls[0];
  const blankVerdict = tile ? paintVerdict(blankShot.img, tile) : { verdict: 'none' };
  const btn = buttonShot.controls.find((c) => c.tag === 'button');
  const buttonVerdict = btn ? paintVerdict(buttonShot.img, btn) : { verdict: 'none' };
  const blankTileVerdict = blankTileShot.controls[0]
    ? paintVerdict(blankTileShot.img, blankTileShot.controls[0])
    : { verdict: 'none' };
  const blankTileOk = blankTileVerdict.verdict === 'unpainted';
  const blankOk = blankVerdict.verdict === 'unpainted';
  const buttonOk = buttonVerdict.verdict === 'painted';
  console.log(
    `self-test: box with no pixels -> ${blankVerdict.verdict}; coloured tile with no label -> ${blankTileVerdict.verdict}; white button on a white card -> ${buttonVerdict.verdict}`,
  );
  chrome.kill('SIGKILL');
  if (!blankOk || !blankTileOk || !buttonOk) {
    console.error(
      'SELF-TEST FAILED  a div with a box and no paint must be "unpainted", and a white button with a border on ' +
        'a white card must be "painted". A gate that cannot tell those apart would either pass the tile or fail ' +
        'every button in the product.',
    );
    process.exit(2);
  }
  console.log('SELF-TEST PASS  all three arms classify correctly');
  process.exit(0);
}

/* ----------------------------------------------------------------------- the run */
let unpainted = 0;
let painted = 0;
console.log(measuredOn('painted'));
let sampled = 0;
const rows = [];

for (const page of PAGES) {
  for (const width of WIDTHS) {
    const data = await measure(
      `file://${DIST}/page.html?theme=light&page=${encodeURIComponent(page)}`,
      width,
    );
    if (data.pageMissing) {
      console.error(
        `  ${page} @${width}: NOT RUN - the harness has no page called "${data.pageMissing}"`,
      );
      continue;
    }
    const controls = data.controls ?? [];
    const whole = controls.filter(
      (c) => c.fullyInside !== false && c.hiddenByClosedDetails !== true,
    );
    const cut = controls.filter((c) => c.fullyInside === false);
    const collapsed = controls.filter((c) => c.hiddenByClosedDetails === true);
    const results = whole.map((c) => ({ c, v: paintVerdict(data.img, c) }));
    const bad = results.filter((r) => r.v.verdict === 'unpainted');
    const ok = results.filter((r) => r.v.verdict === 'painted');
    unpainted += bad.length;
    painted += ok.length;
    sampled += whole.length;
    rows.push({ page, width, controls: whole.length, unpainted: bad.length });
    console.log(
      `  ${page} @${width}: ${whole.length} control(s) wholly inside the ${844}px frame - ${ok.length} painted, ${bad.length} with a box and no pixels`,
    );
    for (const r of bad) {
      console.log(`      ${r.c.path} ${r.c.w}x${r.c.h} «${r.c.text}» - ${r.v.why}`);
    }
    // A CONTROL THE FRAME CUTS IS NAMED, NOT COUNTED. Silence here would be the old defect in a new place:
    // a row that measured less than it says it measured.
    if (collapsed.length) {
      console.log(
        `  ${collapsed.length} control(s) NOT MEASURED: a closed <details> above them hides their content, so there are no pixels to judge`,
      );
      for (const c of collapsed) console.log(`      ${c.path} ${c.w}x${c.h} «${c.text}»`);
    }
    if (cut.length) {
      console.log(
        `  ${cut.length} control(s) NOT MEASURED: the ${844}px frame cuts their box, and a capture that ends at the edge cannot answer whether the label was drawn`,
      );
      for (const c of cut) console.log(`      ${c.path} ${c.w}x${c.h} «${c.text}»`);
    }
  }
}

chrome.kill('SIGKILL');

if (sampled === 0) {
  console.error(
    'NOT RUN  no control was sampled on any page at any width, so "every control is painted" would mean nothing.',
  );
  process.exit(2);
}
const overall = unpainted > 0 ? 'FAIL' : 'PASS';
console.log(
  `${overall}  ${unpainted} control(s) with a box and no pixels, ${painted} painted, of ${sampled} sampled over ${rows.length} page/width row(s) - ${faceLine}`,
);
process.exit(overall === 'PASS' ? 0 : 1);
