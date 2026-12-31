// A focused capture: add the unsellable line to the cart and shoot the row that says why.
// Built once (HARNESS_BUILD_ONLY=1), probed here over CDP - the pattern CONTRACT.md prescribes
// for a measurement that needs the page driven and a frame from the same load.
import { spawn } from 'node:child_process';
import { writeFileSync } from 'node:fs';
import { setTimeout as sleep } from 'node:timers/promises';
import { attachFetch } from './net.mjs';

const CHROME = '/usr/bin/google-chrome';
const PORT = 9333;
const URL_ = 'file:///tmp/harness/dist/page.html?theme=light&page=pos&drawer=open';
const OUT = process.argv[2] ?? '/downloads/ledger-unusable-light.png';
const WIDTH = Number(process.argv[3] ?? 1440);

const chrome = spawn(CHROME, [
  '--headless=new',
  '--disable-gpu',
  '--no-sandbox',
  '--hide-scrollbars',
  `--remote-debugging-port=${PORT}`,
  `--window-size=${WIDTH},1400`,
  'about:blank',
]);

let ws;
try {
  let target = null;
  for (let i = 0; i < 60; i += 1) {
    try {
      const list = await (await attachFetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      target = list.find((t) => t.type === 'page');
      if (target) break;
    } catch {
      /* not up yet */
    }
    await sleep(200);
  }
  if (!target) throw new Error('chrome did not expose a page target');

  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((r, j) => {
    ws.onopen = r;
    ws.onerror = j;
  });

  let id = 0;
  const pending = new Map();
  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(JSON.stringify(msg.error)));
      else resolve(msg.result);
    }
  };
  const send = (method, params = {}) =>
    new Promise((resolve, reject) => {
      id += 1;
      pending.set(id, { resolve, reject });
      ws.send(JSON.stringify({ id, method, params }));
    });

  await send('Page.enable');
  await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', {
    width: WIDTH,
    height: 1400,
    deviceScaleFactor: 2,
    mobile: false,
  });
  await send('Page.navigate', { url: URL_ });
  await sleep(2500);

  const probe = `(async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const out = { steps: [] };
    const box = document.querySelector('[data-pos-scan]');
    if (!box) return JSON.stringify({ error: 'no scan box' });
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
    setter.call(box, 'زيثروماكس');
    box.dispatchEvent(new Event('input', { bubbles: true }));
    await sleep(1500);
    const rows = Array.from(document.querySelectorAll('[data-pos-result]'));
    out.steps.push({ step: 'results', ids: rows.map((r) => r.getAttribute('data-pos-result')) });
    const pick = (id) => rows.find((r) => r.getAttribute('data-pos-result') === id);
    const first = pick('m4');
    if (!first) return JSON.stringify({ ...out, error: 'no m4 result' });
    first.click();
    await sleep(2500);
    // A second line with a different reason, so one frame proves the sentence follows the
    // reason instead of repeating one hardcoded line.
    const box2 = document.querySelector('[data-pos-scan]');
    setter.call(box2, 'فلاجيل');
    box2.dispatchEvent(new Event('input', { bubbles: true }));
    await sleep(1300);
    const rows2 = Array.from(document.querySelectorAll('[data-pos-result]'));
    const second = rows2.find((r) => r.getAttribute('data-pos-result') === 'm5');
    if (second) {
      second.click();
      await sleep(2500);
    }
    await sleep(2500);
    let wire = null;
    try {
      const r = await fetch('/api/v1/pos/stock?branch_id=b1&medication_ids=m4');
      wire = await r.json();
    } catch (e) {
      wire = String(e);
    }
    const chips = Array.from(document.querySelectorAll('[data-pos-stock-unusable]'));
    const chip = chips[0] ?? null;
    const sentence = Array.from(document.querySelectorAll('[id^=pos-shortage-t-]')).map((el) => (el.textContent || '').replace(/\\s+/g, ' ').trim());
    // THE ROWS ARE NOT ALWAYS IN A TABLE. At 390 the cart is a list of cards
    // (the [data-pos-line] cards), so a probe that only knows tbody tr measured nothing and the
    // first 390 frame came back as the top of the page, a frame that was not the state it
    // was named for. Measure whichever shape is on screen, and say which one it was.
    // A hidden table still has rows: at 390 both shapes are in the DOM and one of them is
    // display:none, so "which exists" is the wrong question and "which is painted" is the
    // right one. Height is the test, not presence.
    const painted = (el) => el.getBoundingClientRect().height > 0;
    const rowsNow = () => {
      const t = Array.from(document.querySelectorAll('tbody tr')).filter(painted);
      if (t.length) return { rows: t, shape: 'table' };
      const c = Array.from(document.querySelectorAll('[data-pos-line]')).filter(painted);
      return { rows: c, shape: 'cards' };
    };
    const before = rowsNow();
    if (before.rows.length) before.rows[0].scrollIntoView({ block: 'center' });
    await sleep(400);
    const now = rowsNow();
    const trs = now.rows;
    const rect = trs.length
      ? {
          top: Math.min(...trs.map((r) => r.getBoundingClientRect().top)),
          bottom: Math.max(...trs.map((r) => r.getBoundingClientRect().bottom)),
          height: 0,
          shape: now.shape,
        }
      : null;
    if (rect) rect.height = Math.round(rect.bottom - rect.top);
    out.steps.push({ step: 'added', chip: chip ? (chip.textContent || '').replace(/\\s+/g, ' ').trim() : null });
    return JSON.stringify({
      ...out,
      chip: chip ? (chip.textContent || '').replace(/\\s+/g, ' ').trim() : null,
      chipCount: chips.length,
      allChips: chips.map((c) => (c.textContent || '').replace(/\\s+/g, ' ').trim()),
      sentences: sentence,
      rowRect: rect
        ? { top: Math.round(rect.top), bottom: Math.round(rect.bottom), height: Math.round(rect.height), shape: rect.shape }
        : null,
      wire,
      cartRows: document.querySelectorAll('[data-pos-qty]').length,
      tbodyRows: document.querySelectorAll('tbody tr').length,
      dialogs: document.querySelectorAll('[role=dialog]').length,
      cartText: (Array.from(document.querySelectorAll('tbody tr')).map((r) => (r.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 160))),
      bodyTail: (document.body.innerText || '').replace(/\\s+/g, ' ').slice(-600),
    });
  })()`;

  const result = await send('Runtime.evaluate', {
    expression: probe,
    awaitPromise: true,
    returnByValue: true,
  });
  const value = result.result?.value;
  console.log('PROBE', value);

  const parsed = JSON.parse(value);
  const rect = parsed.rowRect;
  const shot = await send('Page.captureScreenshot', {
    format: 'png',
    clip: rect
      ? {
          x: 0,
          y: Math.max(0, rect.top - 150),
          width: WIDTH,
          height: Math.min(1400, rect.height + 260),
          scale: 1,
        }
      : undefined,
  });
  writeFileSync(OUT, Buffer.from(shot.data, 'base64'));
  console.log('WROTE', OUT);
} finally {
  try {
    ws?.close();
  } catch {
    /* ignore */
  }
  chrome.kill('SIGKILL');
}
