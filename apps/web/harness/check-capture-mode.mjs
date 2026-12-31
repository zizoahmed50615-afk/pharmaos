// Capture-mode check: a frame may not move the page it is capturing.
//
// The invariant, not the artifact: measure a named set of rects, take the frame,
// measure the same rects again, and fail if any edge moved. A sha256 of one known-bad
// frame would catch that frame and nothing else; this catches any capture mode that
// re-lays the page out, which is the property worth keeping.
//
// Four cases, and the gate only passes when every one of them behaves:
//   A  viewport mode, document fits the viewport        -> rects must not move
//   B  full-page mode, document taller than the viewport -> rects must not move
//   C  the old capture-beyond-viewport mode, tall document -> rects MUST move
//   D  the old mode, document fits the viewport           -> rects must not move
// C is the negative control. If C stops moving, the hazard has gone or the probe has
// stopped seeing it, and the gate exits 2 rather than claiming a pass it cannot prove.
//
// Usage: node harness/check-capture-mode.mjs [page] [--widths 390x844,1440x1000] [--plant-d-not-fit]
import { spawn } from 'node:child_process';
import { writeFileSync, mkdirSync } from 'node:fs';
import { assertFreshBundle } from './bundle-fresh.mjs';
import { captureFrame, captureFrameUnsafe, describeCapture } from './capture.mjs';
import { attachFetch } from './net.mjs';

assertFreshBundle();

const argv = process.argv.slice(2);
const widthArg = argv.indexOf('--widths');
const sizes = (widthArg === -1 ? '390x844,1440x1000' : argv[widthArg + 1])
  .split(',')
  .map((s) => s.trim())
  .map((s) => s.split('x').map(Number));
const page =
  argv.find((a, i) => !a.startsWith('--') && (widthArg === -1 || i !== widthArg + 1)) ?? 'catalog';
const plant = argv.includes('--plant-d-not-fit');
const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
const OUT_DIR = '/tmp/capture-mode-check';
mkdirSync(OUT_DIR, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// CHROME TAKES LONGER THAN 18 SECONDS TO OPEN ITS DEVTOOLS PORT ON A COLD RUNNER, AND A GATE THAT NEVER
// ATTACHED HAS NOT MEASURED ANYTHING. Measured 29 Dec 2026, run 52602372287: this gate is the first in its
// job to spawn chrome, it waited 18s, threw "no chrome target", and the job reported a FAILED rendered gate -
// while the eleven chrome gates after it in that same job passed on that same runner minutes later, and the
// same job passed all fourteen on the same image fifteen minutes after that. So the failure is a cold-start
// timing one and not a property of the page, the tree or the repository; it had never been seen because the
// throw path had never been exercised on the old repo. The launch is now retried once on a fresh port, each
// attempt waits 30s, chrome's own stderr is kept instead of discarded, and a launch that still cannot attach
// exits 78 (EX_CONFIG) - "this gate could not measure here" is a different sentence from "the page moved",
// and the workflow already reads 78 as NOT RUN rather than as a failed gate.
const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome-stable';
const ATTACH_ATTEMPTS = 2;
const ATTACH_POLLS = 150; // 150 x 200ms = 30s per attempt

async function attach(width, height) {
  const PORT = 9200 + Math.floor(Math.random() * 120);
  const said = [];
  const chrome = spawn(
    CHROME,
    [
      '--headless=new',
      '--no-sandbox',
      '--disable-gpu',
      '--disable-dev-shm-usage',
      `--remote-debugging-port=${PORT}`,
      `--window-size=${width},${height}`,
      `file://${OUT}/page.html?theme=light&page=${page}`,
    ],
    { stdio: ['ignore', 'ignore', 'pipe'] },
  );
  chrome.stderr.on('data', (chunk) => said.push(String(chunk)));
  let ws;
  for (let i = 0; i < ATTACH_POLLS; i += 1) {
    try {
      const list = await (await attachFetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const target = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
      if (target) {
        ws = new WebSocket(target.webSocketDebuggerUrl);
        break;
      }
    } catch {
      /* chrome is not listening yet */
    }
    await sleep(200);
  }
  if (!ws) {
    chrome.kill();
    return { ws: null, chrome: null, said: said.join('').trim() };
  }
  return { ws, chrome, said: '' };
}

async function withTab(width, height, fn) {
  let attached = null;
  for (let attempt = 1; attempt <= ATTACH_ATTEMPTS && !attached; attempt += 1) {
    const tried = await attach(width, height);
    if (tried.ws) {
      attached = tried;
      continue;
    }
    const why = tried.said ? tried.said.split('\n').slice(-3).join(' | ') : 'chrome said nothing';
    console.error(
      `capture-mode: attempt ${attempt} of ${ATTACH_ATTEMPTS} opened no DevTools target on ${CHROME} - ${why}`,
    );
  }
  if (!attached) {
    console.error(
      `NOT RUN  capture-mode could not attach to a browser after ${ATTACH_ATTEMPTS} attempts (exit 78: the gate has nothing to measure in this environment, and that is not a finding about the page)`,
    );
    process.exit(78);
  }
  const { ws, chrome } = attached;
  let id = 0;
  const pending = new Map();
  const send = (method, params = {}) =>
    new Promise((resolve) => {
      const mine = ++id;
      pending.set(mine, resolve);
      ws.send(JSON.stringify({ id: mine, method, params }));
    });
  await new Promise((r) => ws.addEventListener('open', r));
  ws.addEventListener('message', (event) => {
    const message = JSON.parse(event.data);
    if (message.id && pending.has(message.id)) {
      pending.get(message.id)(message.result);
      pending.delete(message.id);
    }
  });
  await send('Runtime.enable');
  await send('Page.enable');
  await send('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: 1,
    mobile: width < 500,
  });
  await sleep(2000);
  try {
    return await fn({ send, width, height });
  } finally {
    chrome.kill();
  }
}

// A document taller than the viewport, built from the page's own content rather than
// from a fake: the app shell is h-screen, so the document only grows when something
// outside the shell does. This is the condition the full-page mode exists for.
const TALL = `(() => {
  const spacer = document.createElement('div');
  spacer.setAttribute('data-capture-mode-spacer', '');
  spacer.style.cssText = 'height:1200px;width:1px';
  document.body.appendChild(spacer);
  return document.documentElement.scrollHeight;
})()`;

let bad = 0;
let controlFired = false;
let dMeasured = 0;
let dNotMeasured = 0;

for (const [width, height] of sizes) {
  // A: viewport mode, document fits
  const a = await withTab(width, height, async ({ send }) => {
    const record = await captureFrame({
      send,
      width,
      height,
      fullPage: false,
      write: (b) => writeFileSync(`${OUT_DIR}/${page}-${width}x${height}-A.png`, b),
    });
    return record;
  });
  console.log(
    `A  ${width}x${height} viewport, fits: ${describeCapture(a)}, moved ${a.moved.length}`,
  );
  for (const m of a.moved) console.log(`     ${m.rect}.${m.edge} ${m.before} -> ${m.after}`);
  if (a.moved.length) bad += 1;

  // B: full-page mode with a document taller than the viewport
  const b = await withTab(width, height, async ({ send }) => {
    const tall = (await send('Runtime.evaluate', { expression: TALL, returnByValue: true })).result
      .value;
    await sleep(300);
    const record = await captureFrame({
      send,
      width,
      height,
      fullPage: true,
      write: (bytes) => writeFileSync(`${OUT_DIR}/${page}-${width}x${height}-B.png`, bytes),
    });
    return { ...record, tallDocument: tall };
  });
  console.log(
    `B  ${width}x${height} full-page, document ${b.tallDocument}px: ${describeCapture(b)}, shutter moved ${b.moved.length}, growth moved ${b.growthMoved.length} (declared)`,
  );
  for (const m of b.growthMoved)
    console.log(`     growth  ${m.rect}.${m.edge} ${m.before} -> ${m.after}`);
  for (const m of b.moved)
    console.log(`     SHUTTER ${m.rect}.${m.edge} ${m.before} -> ${m.after}`);
  if (b.moved.length) bad += 1;

  // C: the old mode with a document taller than the viewport - must move
  const c = await withTab(width, height, async ({ send }) => {
    await send('Runtime.evaluate', { expression: TALL, returnByValue: true });
    await sleep(300);
    const record = await captureFrameUnsafe({
      send,
      write: (bytes) => writeFileSync(`${OUT_DIR}/${page}-${width}x${height}-C.png`, bytes),
    });
    return record;
  });
  console.log(
    `C  ${width}x${height} capture-beyond-viewport, tall document (negative control), moved ${c.moved.length}`,
  );
  for (const m of c.moved) console.log(`     ${m.rect}.${m.edge} ${m.before} -> ${m.after}`);
  if (c.moved.length) controlFired = true;
  else
    console.log(
      '     the control did not fire at this width: the old mode did not move the page here (mobile emulation paints overlay scrollbars, which take no layout space)',
    );

  // D: the old mode with a document that fits. The label is conditional: read the document and
  // CDP's content size first, and do not call a tall document a fit-case merely because this block
  // did not plant a spacer. An inapplicable case is NOT MEASURED, never a shutter finding.
  const d = await withTab(width, height, async ({ send }) => {
    if (plant) await send('Runtime.evaluate', { expression: TALL, returnByValue: true });
    const layout = await send('Page.getLayoutMetrics');
    const measured = await send('Runtime.evaluate', {
      expression: `({
        scrollHeight: document.documentElement.scrollHeight,
        clientHeight: document.documentElement.clientHeight,
        clientWidth: document.documentElement.clientWidth,
        scrollWidth: document.documentElement.scrollWidth,
      })`,
      returnByValue: true,
    });
    const documentMetrics = measured?.result?.value;
    const cssContentSize = layout?.cssContentSize ?? layout?.contentSize ?? null;
    if (!documentMetrics)
      throw new Error('D precondition could not read documentElement dimensions');
    if (documentMetrics.scrollHeight > height) {
      return { applicable: false, documentMetrics, cssContentSize };
    }
    const record = await captureFrameUnsafe({
      send,
      write: (bytes) => writeFileSync(`${OUT_DIR}/${page}-${width}x${height}-D.png`, bytes),
    });
    return { ...record, applicable: true, documentMetrics, cssContentSize };
  });
  if (!d.applicable) {
    dNotMeasured += 1;
    console.log(
      `D  ${width}x${height} NOT MEASURED - document.scrollHeight ${d.documentMetrics.scrollHeight}px ` +
        `exceeds viewport ${height}px; cssContentSize ${JSON.stringify(d.cssContentSize)}, ` +
        `documentElement clientWidth/scrollWidth ${d.documentMetrics.clientWidth}/${d.documentMetrics.scrollWidth}. ` +
        'The fit precondition is false, so this is not a shutter finding.',
    );
  } else {
    dMeasured += 1;
    console.log(
      `D  ${width}x${height} capture-beyond-viewport, document fits ` +
        `(scrollHeight ${d.documentMetrics.scrollHeight} <= ${height}, ` +
        `cssContentSize ${JSON.stringify(d.cssContentSize)}, ` +
        `documentElement clientWidth/scrollWidth ${d.documentMetrics.clientWidth}/${d.documentMetrics.scrollWidth}), ` +
        `moved ${d.moved.length}`,
    );
    for (const m of d.moved) console.log(`     ${m.rect}.${m.edge} ${m.before} -> ${m.after}`);
    if (d.moved.length) bad += 1;
  }
}

console.log('');
if (bad > 0) {
  console.log(`FAIL: ${bad} case(s) moved the page under the shutter`);
  process.exit(1);
}
if (!controlFired) {
  console.log(
    'INCONCLUSIVE: the safe cases held, but the negative control did not fire, so this run does not prove the check can fail',
  );
  process.exit(2);
}
if (dMeasured === 0) {
  console.log(
    `INCONCLUSIVE: D's fit-case was not measured at any requested width (${dNotMeasured} inapplicable); ` +
      'the safe shutter cases and negative control cannot prove this case.',
  );
  process.exit(2);
}
console.log(
  `PASS: no safe case moved the page, and the old mode was seen moving it; D measured ${dMeasured}, not measured ${dNotMeasured}`,
);
process.exit(0);
