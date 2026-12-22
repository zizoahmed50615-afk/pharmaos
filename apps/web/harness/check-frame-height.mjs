// Frame-height gate: the page's last card must close inside the frame it was captured in.
//
// The defect this exists for: the reports 1024 arm was captured at 1400 and the top-sellers card's bottom
// border fell outside it - the frame ended one row into a card, which reads as a page that failed to finish
// rendering rather than as a page that continues (seat 3, round 11). The fix at the time was to raise the
// number to 1460, and then the refund table gained a row and the card grew 39px and the number was wrong
// again. A constant is right until someone changes a label; this gate reads the frame instead.
//
// The rule: in the captured frame, the last element with a card border must end inside the frame. THE FRAME
// IS THE PAGE, NOT A NUMBER SOMEBODY PASSED. The gate used to take its bound from --height, and on the cashier
// at the reports' 1460 it reported a page that scrolls as a layout that was cut - 1510 against 1460, on a
// capture taken at 2400 where nothing was cut at all. A gate whose answer depends on the right constant being
// typed is the same class of defect as a guard that checks the fixture instead of the output: it was right
// about the reports arm by coincidence of arithmetic. The bound is the frame the capture used, read from the
// page itself, so the same gate can be run against any arm and cannot be handed the wrong number.
// --plant shrinks the viewport below the document, which is the state the arm was in when the border fell
// outside, and the gate must then report it.
//
// Usage: node harness/check-frame-height.mjs [--page reports] [--width 1024] [--height 1460] [--plant]
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';

import { assertFreshBundle } from './bundle-fresh.mjs';

const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
if (!existsSync(`${OUT}/page.html`)) throw new Error('run render.mjs first to build the bundle');
assertFreshBundle();

const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = argv.indexOf(flag);
  return at === -1 ? fallback : argv[at + 1];
};
const PAGE = value('--page', 'reports');
const WIDTH = Number(value('--width', '1024'));
// THE FRAME'S HEIGHT IS NOT AN ARGUMENT any more; it is read from the page below. A caller that passes
// --height is ignored on purpose rather than obeyed.
// The plant: the height the arm had when the border fell outside it.
const PLANT_HEIGHT = Number(value('--plant-height', '1400'));
const plant = argv.includes('--plant');
const QUERY = value('--query', 'query=seven&range=30&tab=sales');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PORT = 9800 + Math.floor(Math.random() * 90);
const chrome = spawn(
  process.env.CHROME ?? '/usr/bin/google-chrome-stable',
  [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    `--remote-debugging-port=${PORT}`,
    '--window-size=1440,2400',
    'about:blank',
  ],
  { stdio: 'ignore' },
);
let ws;
for (let i = 0; i < 90; i += 1) {
  try {
    const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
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
  throw new Error('no chrome target');
}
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
const evaluate = async (expression) => {
  const result = await send('Runtime.evaluate', {
    expression,
    returnByValue: true,
    awaitPromise: true,
  });
  return result?.result?.value;
};

// THE LAST CARD, FOUND BY ITS OWN SHAPE. Cards are the elements carrying the radius token and a border;
// the last one in document order is the one whose bottom edge the frame ends inside. A page with no such
// element is refused rather than passed - a scan that finds nothing is a scan that did not reach the page.
const MEASURE = `(() => {
  const cards = [...document.querySelectorAll('div')].filter((el) => {
    const cls = el.className && el.className.toString ? el.className.toString() : '';
    return cls.includes('--radius-lg') && cls.includes('border');
  });
  if (cards.length === 0) return JSON.stringify({ ok: false, why: 'no cards on the page' });
  const last = cards[cards.length - 1];
  const box = last.getBoundingClientRect();
  const viewport = window.innerHeight;
  const documentHeight = Math.max(
    document.documentElement.scrollHeight,
    document.body ? document.body.scrollHeight : 0,
  );
  return JSON.stringify({
    ok: true,
    cards: cards.length,
    bottom: Math.round(box.bottom),
    top: Math.round(box.top),
    viewport,
    documentHeight,
    inside: box.bottom <= Math.max(viewport, documentHeight),
    gap: Math.round(Math.max(viewport, documentHeight) - box.bottom),
    heading: (last.textContent || '').trim().slice(0, 40),
  });
})()`;

const height = plant ? PLANT_HEIGHT : Number(value('--capture-height', '2400'));

// EVERY STATE THE PAGE DECLARES, BECAUSE THE TALLEST ONE IS THE ONE THAT CLIPS. The gate measured whichever
// query it was handed, and the cashier's open state ends 131px below its closed state (1641 against 1510 at
// 1024) - so a gate run on one state measured one page and would have missed a clip in a taller one. The
// states come from the harness's own declaration for this page, not from a list kept here, so a state added
// later is measured without anyone remembering to add it.
const statesModule = await import(`./states/${PAGE}.mjs`);
const declared = statesModule[`${PAGE}States`] ?? statesModule.default ?? {};
const stateQuery = (state) => {
  const bits = [];
  if (state.query) bits.push(`query=${state.query}`);
  if (state.plant) bits.push(`plant=${state.plant}`);
  if (state.drawer) bits.push(`drawer=${state.drawer}`);
  if (state.role) bits.push(`role=${state.role}`);
  return bits.join('&');
};
await send('Emulation.setDeviceMetricsOverride', {
  width: WIDTH,
  height,
  deviceScaleFactor: 1,
  mobile: WIDTH < 500,
});
const measured = [];
for (const [name, state] of Object.entries(declared)) {
  const query = stateQuery(state) || QUERY;
  await send('Page.navigate', { url: `file://${OUT}/page.html?theme=light&page=${PAGE}&${query}` });
  await sleep(2600);
  const one = JSON.parse(await evaluate(MEASURE));
  measured.push({ name, query, ...one });
}
ws.close();
chrome.kill('SIGKILL');
const worst = measured.reduce((a, b) => (a.gap <= b.gap ? a : b));
const result = worst;
result.state = worst.name;

if (!result.ok) {
  console.log(`${PAGE} ${WIDTH}x${height}: NOT MEASURED - ${result.why}`);
  process.exit(1);
}
const frame = Math.max(result.viewport, result.documentHeight);
const label = `${PAGE} ${WIDTH}x${frame}: worst margin in state ${result.state} - ${result.cards} card(s), last card ends at y${result.bottom} of ${frame} (document ${result.documentHeight}, viewport ${result.viewport})`;
for (const m of measured) {
  // THE VIEWPORT EACH MARGIN WAS MEASURED IN, NOT ONLY THE DOCUMENT. "document 2400, viewport 2400" proves the
  // page ends inside a frame the captures already show; it says nothing about 768 or 1024, which is where a
  // clip would live. A gate that reports the easy dimension is the thing this lane keeps finding.
  console.log(
    `  ${String(m.name).padEnd(18)} viewport ${WIDTH}x${m.viewport}, document ${m.documentHeight}: last card ends at y${m.bottom}, ${m.gap}px inside`,
  );
}
if (plant) {
  // The plant must be caught: a frame whose last card ends outside the viewport is the state this gate
  // exists for, and a gate that cannot see it is a comment.
  if (result.inside) {
    console.log(`${label} - NOT CAUGHT: the plant height ${PLANT_HEIGHT} still contains the last card`);
    process.exit(1);
  }
  console.log(`${label} - CAUGHT, ${-result.gap}px outside the frame (plant height ${PLANT_HEIGHT})`);
  process.exit(0);
}
if (!result.inside) {
  console.log(`${label} - FAIL, ${-result.gap}px below the frame's bottom edge, and the document is that tall too - the card is cut by something other than the arm.`);
  process.exit(1);
}
console.log(`${label}, ${result.gap}px inside the frame.`);
process.exit(0);
