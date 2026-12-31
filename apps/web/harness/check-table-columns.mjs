// Table-column gate: two tables that break down two sums of the same page share their column edges.
//
// The defect this exists for: the reports screen stacks «حسب طريقة الدفع» over «حسب طريقة الاسترداد»,
// both drawn by one component, and the browser's automatic table layout sized each column to its own
// widest cell. Measured 2026-12-22 at 1440, the count column of the payment table sat at 290-348 and
// the refund table's at 298-370: 22px apart, in one card column, on the two tables a reader compares a
// count across. A picture shows two tables that look similar; only the boxes show that the columns do
// not line up, which is why this is a measurement and not a capture.
//
// --plant strips the shared <colgroup> out of the second table, which is exactly the state the fix
// replaced: automatic layout, content-sized columns. The gate must then report the edges apart, so a
// pass here means the declared geometry is what is holding the columns together.
//
// Usage: node harness/check-table-columns.mjs [--widths 1440,1024] [--plant]
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';

import { assertFreshBundle } from './bundle-fresh.mjs';
import { attachFetch } from './net.mjs';

const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
if (!existsSync(`${OUT}/page.html`)) throw new Error('run render.mjs first to build the bundle');
assertFreshBundle();

const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = argv.indexOf(flag);
  return at === -1 ? fallback : argv[at + 1];
};
const WIDTHS = value('--widths', '1440,1024').split(',').map(Number);
const plant = argv.includes('--plant');
// The reports screen's sales tab over a month, with every figure scaled by a hundred: the widest
// content these two tables ever carry.
const URL = `page=reports&query=seven&range=30&tab=sales`;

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

// THE TWO TABLES ARE FOUND BY THEIR HEAD, not by their order: a third table on the page (top items)
// must not shift what "the second one" means. Both method tables carry the same three headings.
const MEASURE = `(() => {
  const wanted = ['الطريقة', 'العدد'];
  const tables = [...document.querySelectorAll('table')].filter((t) => {
    if (t.offsetParent === null) return false;
    const heads = [...t.querySelectorAll('thead th')].map((th) => (th.textContent || '').trim());
    return heads.length === 3 && heads[0] === wanted[0] && heads[1] === wanted[1];
  });
  if (tables.length < 2) return JSON.stringify({ ok: false, why: 'fewer than two method tables on the page' });
  const edges = (t) =>
    [...t.querySelectorAll('thead th')].map((th) => {
      const b = th.getBoundingClientRect();
      return [Math.round(b.left), Math.round(b.right)];
    });
  const widths = tables.slice(0, 2).map((t) => Math.round(t.getBoundingClientRect().width));
  // A COLUMN THAT AGREES AND CLIPS IS WORSE THAN TWO THAT DISAGREE. Fixing the geometry can squeeze the
  // method column to nothing (measured at 1024: 13px holding a 39px word), so the same pass checks that
  // every cell holds its own content. scrollWidth > clientWidth is the overflow, on the cell itself.
  const clipped = tables.slice(0, 2).flatMap((t, ti) =>
    [...t.querySelectorAll('thead th, tbody td')]
      .filter((c) => c.scrollWidth > c.clientWidth + 1)
      .map((c) => ({ table: ti, text: (c.textContent || '').trim().slice(0, 24), w: c.clientWidth, need: c.scrollWidth })),
  );
  return JSON.stringify({ ok: true, edges: tables.slice(0, 2).map(edges), widths, clipped });
})()`;

let failures = 0;
let measured = 0;
for (const width of WIDTHS) {
  const height = width < 500 ? 1000 : 2400;
  await send('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: 1,
    mobile: width < 500,
  });
  await send('Page.navigate', { url: `file://${OUT}/page.html?theme=light&${URL}` });
  await sleep(2600);
  if (plant) {
    // THE PLANT IS THE PRE-FIX STATE: the second table loses the shared geometry and falls back to
    // automatic layout, which is what put its count column 22px off the first table's.
    // BOTH TABLES GO BACK TO AUTOMATIC LAYOUT - that is the pre-fix state, and stripping only one of
    // them would leave the fixed table setting the edges the other is measured against (the plant ran
    // that way first and was NOT caught at 1440: the auto table happened to land on the fixed table's
    // edges, so the gate saw agreement it had not checked for).
    const planted = await evaluate(`(() => {
      const tables = [...document.querySelectorAll('table')].filter((t) => {
        if (t.offsetParent === null) return false;
        const heads = [...t.querySelectorAll('thead th')].map((th) => (th.textContent || '').trim());
        return heads.length === 3 && heads[0] === 'الطريقة' && heads[1] === 'العدد';
      });
      if (tables.length < 2) return 'fewer than two tables';
      for (const t of tables) {
        const group = t.querySelector('colgroup');
        if (group) group.remove();
        t.classList.remove('table-fixed');
      }
      return 'planted';
    })()`);
    await sleep(300);
    const result = JSON.parse(await evaluate(MEASURE));
    measured += 1;
    const apart =
      result.ok &&
      JSON.stringify(result.edges[0][1]) !== JSON.stringify(result.edges[1][1]);
    if (!apart) failures += 1;
    console.log(
      `${width}px: plant ${apart ? 'CAUGHT' : 'NOT CAUGHT'} (${planted}) - ` +
        `payment count column ${JSON.stringify(result.edges?.[0]?.[1])} against refund ${JSON.stringify(result.edges?.[1]?.[1])}`,
    );
    continue;
  }
  const result = JSON.parse(await evaluate(MEASURE));
  measured += 1;
  if (!result.ok) {
    failures += 1;
    console.log(`${width}px: NOT MEASURED - ${result.why}`);
    continue;
  }
  const [a, b] = result.edges;
  const same = a.every((edge, i) => edge[0] === b[i][0] && edge[1] === b[i][1]);
  const clipped = result.clipped ?? [];
  if (!same || clipped.length > 0) failures += 1;
  console.log(
    `${width}px: ${same ? 'shared edges' : 'FAIL - edges differ'}` +
      `${clipped.length ? `, ${clipped.length} cell(s) clip` : ', no cell clips'} - ` +
      `payment ${JSON.stringify(a)} refund ${JSON.stringify(b)} in tables ${result.widths.join('px and ')}px`,
  );
  for (const cell of clipped) {
    console.log(`    table ${cell.table}: «${cell.text}» needs ${cell.need}px in ${cell.w}px`);
  }
}
ws.close();
chrome.kill('SIGKILL');
console.log(
  `${measured} measurement(s), ${failures} failure(s)` +
    (plant ? ' (plant run: a failure here is the gate working)' : ''),
);
process.exit(failures > 0 ? 1 : 0);
