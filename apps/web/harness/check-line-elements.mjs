// EVERY CART LINE CARRIES THE SAME CONTROL SET AT 390 AND AT 1440.
//
// The 390 cart line is a list item and the 1440 cart line is a table row. They render from one line object and
// one set of strings, and that was true before the set D defect as well - what was missing was a check that the
// RENDERED result carries the same controls. Set D shipped a frame whose first line had a stepper, a conversion
// and a money line and no name, no remove control and no flags, and no assertion noticed.
//
// This is a positive assertion rather than a diff of two DOM trees: for every line, at both widths, it requires
// the product name, a quantity control, a remove control, a unit control and a money total, and - on a line the
// stock check has flagged - the alternatives control. A control that exists in one renderer and not the other
// fails here, whichever renderer lost it.
//
// It runs against the LIVE app, not the static fixtures, because the frames the council reads come from the live
// app and the same instrument has to verify the fix. Requires the stack up (postgres :5433, api :8000, web :3100)
// and a seeded sale. Usage:
//   node harness/check-line-elements.mjs --token <access_token> --csrf <csrf_token> [--port 3100]
import { spawn } from 'node:child_process';
import { attachFetch } from './net.mjs';

const argv = process.argv.slice(2);
const opt = (n, d) => {
  const i = argv.indexOf(`--${n}`);
  return i === -1 ? d : argv[i + 1];
};
const token = opt('token', '');
const csrf = opt('csrf', '');
const port = opt('port', '3100');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const READ = `(() => {
  const norm = (s) => String(s || '').replace(/\\s+/g, ' ').trim();
  const lines = [...document.querySelectorAll('[data-pos-line]')].map((el) => ({
    where: 'list',
    text: norm(el.innerText),
    name: norm(el.querySelector('.line-clamp-2')?.textContent),
    qty: !!el.querySelector('[data-pos-qty]'),
    unit: !!el.querySelector('select, [data-pos-unit-chip]') || /شريط|علبة|قرص/.test(norm(el.innerText)),
    remove: !!el.querySelector('[data-pos-line-remove], [data-pos-remove]'),
    money: !!el.querySelector('[data-pos-line-total]'),
    alternatives: !!el.querySelector('[data-pos-alternatives-open]'),
  }));
  const rows = [...document.querySelectorAll('table tbody tr')]
    .filter((tr) => tr.querySelector('[data-pos-line-total]') || tr.querySelector('[data-pos-qty]'))
    .map((tr) => ({
      where: 'table',
      text: norm(tr.innerText),
      name: norm(tr.querySelector('td')?.innerText),
      qty: !!tr.querySelector('[data-pos-qty]'),
      unit: !!tr.querySelector('select') || /شريط|علبة|قرص/.test(norm(tr.innerText)),
      remove: !!tr.querySelector('button'),
      money: !!tr.querySelector('[data-pos-line-total]'),
      alternatives: !!tr.querySelector('[data-pos-alternatives-open]'),
    }));
  return JSON.stringify({ lines, rows });
})()`;

async function collect(width) {
  const PORT = 9900 + Math.floor(Math.random() * 60);
  const chrome = spawn(
    process.env.CHROME ?? '/usr/bin/google-chrome',
    [
      '--headless=new',
      '--no-sandbox',
      '--disable-gpu',
      '--disable-dev-shm-usage',
      `--remote-debugging-port=${PORT}`,
      `--window-size=${width},900`,
      'about:blank',
    ],
    { stdio: 'ignore' },
  );
  let ws;
  let id = 0;
  const pending = new Map();
  const send = (method, params = {}) =>
    new Promise((resolve) => {
      const mine = ++id;
      pending.set(mine, resolve);
      ws.send(JSON.stringify({ id: mine, method, params }));
    });
  for (let i = 0; i < 100; i += 1) {
    try {
      const list = await (await attachFetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const t = list.find((x) => x.type === 'page' && x.webSocketDebuggerUrl);
      if (t) {
        ws = new WebSocket(t.webSocketDebuggerUrl);
        break;
      }
    } catch {
      /* not up yet */
    }
    await sleep(250);
  }
  if (!ws) {
    chrome.kill();
    throw new Error('no chrome target');
  }
  await new Promise((r) => ws.addEventListener('open', r));
  ws.addEventListener('message', (e) => {
    const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) {
      pending.get(m.id)(m.result ?? m);
      pending.delete(m.id);
    }
  });
  const ev = async (expr, awaitPromise = false) =>
    (await send('Runtime.evaluate', { expression: expr, awaitPromise, returnByValue: true }))
      ?.result?.value;
  await send('Page.enable');
  await send('Runtime.enable');
  // A headless page has no window focus, so :focus never matches in it - see rounds.md, instrument rule 16.
  await send('Emulation.setFocusEmulationEnabled', { enabled: true });
  for (const [name, value] of [
    ['pharmaos_access', token],
    ['pharmaos_csrf', csrf],
    ['pharmaos_theme', 'light'],
  ])
    if (value) await send('Network.setCookie', { name, value, domain: '127.0.0.1', path: '/' });
  await send('Emulation.setDeviceMetricsOverride', {
    width,
    height: 900,
    deviceScaleFactor: 1,
    mobile: width < 500,
  });
  await send('Page.navigate', { url: `http://127.0.0.1:${port}/pos` });
  await sleep(6500);
  // one line with a shortfall and one clean line: the flagged line is the one whose extra control matters
  await ev(
    `(async () => {
    const s = (ms) => new Promise((r) => setTimeout(r, ms));
    const scan = document.querySelector('[data-pos-scan]');
    const set = (el, v) => { Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set.call(el, v); el.dispatchEvent(new Event('input', { bubbles: true })); };
    for (const barcode of ['6224000000017', '6224000000924']) {
      scan.focus(); set(scan, barcode); await s(400);
      scan.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); await s(2400);
    }
    const qty = [...document.querySelectorAll('[data-pos-qty]')];
    const last = qty[qty.length - 1];
    if (last) { last.focus(); set(last, '40'); await s(1800); }
    // the stock check is a round trip, and reading before it lands reports a line that is not yet flagged as a
    // line that is not flagged. Wait for the shortage sentence itself, then read.
    for (let i = 0; i < 48; i += 1) {
      if (document.querySelector('[data-pos-alternatives-open]')) break;
      await s(250);
    }
    await s(400);
    return 1;
  })()`,
    true,
  );
  const raw = await ev(READ);
  chrome.kill();
  return JSON.parse(raw);
}

let failures = 0;
const check = (label, items) => {
  const problems = [];
  if (!items.length) problems.push('no lines rendered');
  for (const [i, it] of items.entries()) {
    if (!it.name) problems.push(`line ${i + 1} (${it.where}): no product name`);
    if (!it.qty) problems.push(`line ${i + 1} (${it.where}): no quantity control`);
    if (!it.remove) problems.push(`line ${i + 1} (${it.where}): no remove control`);
    if (!it.unit) problems.push(`line ${i + 1} (${it.where}): no unit`);
    if (!it.money) problems.push(`line ${i + 1} (${it.where}): no money total`);
  }
  // the flagged line must offer its remedy at both widths, or the phone loses a capability the desk keeps
  const flagged = items.filter((it) => it.alternatives);
  if (flagged.length === 0)
    problems.push('no line offers the alternatives control - is the seeded line short?');
  console.log(`${label}: ${items.length} lines${problems.length ? '' : ' ok'}`);
  for (const p of problems) console.log(`  FAIL ${p}`);
  failures += problems.length;
};

const narrow = await collect(390);
const wide = await collect(1440);
check('390 list', narrow.lines);
check('1440 table', wide.rows);
if (process.env.DUMP) {
  console.log(JSON.stringify({ narrow: narrow.lines, wide: wide.rows }, null, 1));
}
// and the two renderers must agree on the count of lines and on which of them is flagged
if (narrow.lines.length !== wide.rows.length) {
  console.log(
    `  FAIL line count differs: 390 has ${narrow.lines.length}, 1440 has ${wide.rows.length}`,
  );
  failures += 1;
}
if (
  narrow.lines.filter((l) => l.alternatives).length !==
  wide.rows.filter((r) => r.alternatives).length
) {
  console.log('  FAIL the renderers disagree on which line is short');
  failures += 1;
}
process.exitCode = failures ? 1 : 0;
console.log(failures ? `FAILED (${failures})` : 'OK');
