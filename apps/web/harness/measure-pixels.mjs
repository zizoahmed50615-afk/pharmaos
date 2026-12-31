// What colour is actually PAINTED under a sticky header?
//
// measure-columns.mjs reads computed style, which is what the code intends. Three times tonight the
// computed value and the pixels disagreed - a contrast pair, a crop, and a box-shadow that computed
// correctly and painted nothing while three judges measured flat panel colour under it. So anything
// about colour or shadow is measured here, in the browser, from the screenshot itself: capture a
// clip, decode it in a canvas (the browser is the decoder), and print the pixel column.
//
// Usage: node harness/measure-pixels.mjs [--widths 1440,390] [--themes light,dark]
import { spawn } from 'node:child_process';
import { assertFreshBundle } from './bundle-fresh.mjs';
import { attachFetch } from './net.mjs';

assertFreshBundle();

const argv = process.argv.slice(2);
const at = (flag, fallback) =>
  argv.indexOf(flag) === -1 ? fallback : argv[argv.indexOf(flag) + 1];
const WIDTHS = at('--widths', '1440').split(',').map(Number);
const THEMES = at('--themes', 'light,dark').split(',');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const FIND = `(() => {
  // The taller table: the scrolling demo, which is where a scrolled body sits under the header.
  const tables = Array.from(document.querySelectorAll('table'));
  const table = tables.sort((a, b) => b.querySelectorAll('tbody tr').length - a.querySelectorAll('tbody tr').length)[0];
  if (!table) return JSON.stringify({ error: 'no table' });
  const th = table.querySelector('thead th');
  if (!th) return JSON.stringify({ error: 'no header cell' });
  const rect = th.getBoundingClientRect();
  return JSON.stringify({ bottom: Math.round(rect.bottom), left: Math.round(rect.left), right: Math.round(rect.right) });
})()`;

const DECODE = (dataUrl, x, y0, y1) => `(async () => {
  const img = new Image();
  img.src = ${JSON.stringify(dataUrl)};
  await img.decode();
  const canvas = document.createElement('canvas');
  canvas.width = img.width;
  canvas.height = img.height;
  const ctx = canvas.getContext('2d');
  ctx.drawImage(img, 0, 0);
  const rows = [];
  for (let y = ${y0}; y <= ${y1}; y += 1) {
    const d = ctx.getImageData(${x}, y, 1, 1).data;
    rows.push([y, d[0], d[1], d[2]]);
  }
  return JSON.stringify(rows);
})()`;

for (const theme of THEMES) {
  for (const W of WIDTHS) {
    const PORT = 9650 + Math.floor(Math.random() * 40);
    const chrome = spawn(
      process.env.CHROME ?? '/usr/bin/google-chrome-stable',
      [
        '--headless=new',
        '--no-sandbox',
        '--disable-gpu',
        '--disable-dev-shm-usage',
        `--remote-debugging-port=${PORT}`,
        `--window-size=${W},900`,
        `file:///tmp/harness/dist/page.html?theme=${theme}&page=design`,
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
    for (let i = 0; i < 60; i += 1) {
      try {
        const list = await (await attachFetch(`http://127.0.0.1:${PORT}/json/list`)).json();
        const target = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
        if (target) {
          ws = new WebSocket(target.webSocketDebuggerUrl);
          break;
        }
      } catch {
        /* not up yet */
      }
      await sleep(250);
    }
    if (!ws) {
      chrome.kill();
      console.log(`${W}px ${theme}: no chrome target`);
      continue;
    }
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
      width: W,
      height: 900,
      deviceScaleFactor: 1,
      mobile: W < 500,
    });
    await sleep(2400);
    const found = JSON.parse(
      (await send('Runtime.evaluate', { expression: FIND, returnByValue: true })).result.value,
    );
    if (found.error) {
      chrome.kill();
      console.log(`${W}px ${theme}: ${found.error}`);
      continue;
    }
    const x = Math.round((found.left + found.right) / 2);
    const clip = {
      x: found.left,
      y: Math.max(0, found.bottom - 12),
      width: found.right - found.left,
      height: 40,
      scale: 1,
    };
    const shot = await send('Page.captureScreenshot', { format: 'png', clip });
    if (!shot?.data) {
      chrome.kill();
      console.log(`${W}px ${theme}: no screenshot`);
      continue;
    }
    const dataUrl = `data:image/png;base64,${shot.data}`;
    const rows = JSON.parse(
      (
        await send('Runtime.evaluate', {
          expression: DECODE(dataUrl, x - found.left, 8, 34),
          awaitPromise: true,
          returnByValue: true,
        })
      ).result.value,
    );
    chrome.kill();
    console.log(
      `${W}px ${theme}: pixels down the column at x=${x}, from 8px above the header's bottom edge`,
    );
    for (const [y, r, g, b] of rows) {
      console.log(`  +${String(y - 12).padStart(3)}px  rgb(${r}, ${g}, ${b})`);
    }
  }
}
