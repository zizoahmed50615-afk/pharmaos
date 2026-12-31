// Does the drawer's current item survive a GREYSCALE read?
//
// R1.10 says the current item must be distinguishable without relying on colour. A council returned
// 10, 8, 6 on it - one reader saw the cue, two did not - which is what a near-miss looks like in
// numbers. The only way to test the claim is to remove the colour: desaturate the painted frame and
// ask whether the current row still differs from its neighbour by LUMINANCE.
//
// It reports the mean luminance of the current row's band and of the next row's band, plus the bar's
// own column, and fails when the rows are closer than the floor.
import { spawn } from 'node:child_process';
import { assertFreshBundle } from './bundle-fresh.mjs';
import { attachFetch } from './net.mjs';

assertFreshBundle();

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const THEMES = ['light', 'dark'];
const FLOOR = 6; // luminance steps between the current row and its neighbour
let failures = 0;
// --plant removes the marker before the shutter, so the gate has to report the row it exists for.
const PLANT = process.argv.includes('--plant');

for (const theme of THEMES) {
  const PORT = 9760 + Math.floor(Math.random() * 30);
  const chrome = spawn(
    process.env.CHROME ?? '/usr/bin/google-chrome-stable',
    [
      '--headless=new',
      '--no-sandbox',
      '--disable-gpu',
      '--disable-dev-shm-usage',
      `--remote-debugging-port=${PORT}`,
      '--window-size=1440,900',
      `file:///tmp/harness/dist/page.html?theme=${theme}&page=designStage`,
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
      /* not up */
    }
    await sleep(250);
  }
  if (!ws) {
    chrome.kill();
    console.log(`${theme}: no chrome target`);
    failures += 1;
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
    width: 1440,
    height: 900,
    deviceScaleFactor: 1,
    mobile: false,
  });
  await sleep(2400);
  await send('Runtime.evaluate', {
    expression: `(() => { const el = document.querySelector('[data-design-drawer-open]'); if (el) el.click(); return true; })()`,
    returnByValue: true,
  });
  await sleep(600);

  const rects = JSON.parse(
    (
      await send('Runtime.evaluate', {
        expression: `(() => {
          const rows = Array.from(document.querySelectorAll('[role="dialog"] nav a'));
          if (rows.length < 2) return JSON.stringify({ error: 'no rows' });
          const a = rows[0].getBoundingClientRect();
          const b = rows[1].getBoundingClientRect();
          return JSON.stringify({
            current: { x: Math.round(a.left), y: Math.round(a.top), w: Math.round(a.width), h: Math.round(a.height) },
            neighbour: { x: Math.round(b.left), y: Math.round(b.top), w: Math.round(b.width), h: Math.round(b.height) },
          });
        })()`,
        returnByValue: true,
      })
    ).result.value,
  );
  if (rects.error) {
    chrome.kill();
    console.log(`${theme}: ${rects.error}`);
    failures += 1;
    continue;
  }

  const clip = {
    x: rects.current.x,
    y: rects.current.y,
    width: rects.current.w,
    height: rects.neighbour.y + rects.neighbour.h - rects.current.y,
    scale: 1,
  };
  // --plant removes the marker before the shutter: the bar is measured from a PIXEL COLUMN, not from the
  // element, so a run that still passes with the bar gone is measuring something other than the marker.
  if (PLANT) {
    await send('Runtime.evaluate', {
      expression: `document.querySelectorAll('[data-current-bar]').forEach((el) => el.remove()); true`,
      returnByValue: true,
    });
  }
  const shot = await send('Page.captureScreenshot', { format: 'png', clip });
  const dataUrl = `data:image/png;base64,${shot.data}`;
  const read = JSON.parse(
    (
      await send('Runtime.evaluate', {
        expression: `(async () => {
          const img = new Image(); img.src = ${JSON.stringify(dataUrl)}; await img.decode();
          const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
          const x = c.getContext('2d'); x.drawImage(img, 0, 0);
          const h = ${rects.current.h};
          const lum = (d, i) => 0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2];
          const band = (y0, y1) => {
            const d = x.getImageData(0, y0, c.width, y1 - y0).data;
            let sum = 0, n = 0;
            for (let i = 0; i < d.length; i += 4) { sum += lum(d, i); n += 1; }
            return Math.round((sum / n) * 10) / 10;
          };
          // The bar's own column. In RTL the inline-start edge is the RIGHT side of the box, so
          // sampling x=4 measured the inline-END and found the row's own padding - which is how a
          // guard can pass while testing nothing.
          const barColumn = (() => {
            const d = x.getImageData(c.width - 4, Math.round(h * 0.2), 3, Math.round(h * 0.6)).data;
            let sum = 0, n = 0;
            for (let i = 0; i < d.length; i += 4) { sum += lum(d, i); n += 1; }
            return Math.round((sum / n) * 10) / 10;
          })();
          const barNeighbour = (() => {
            const d = x.getImageData(c.width - 4, Math.round(h + 2 + h * 0.2), 3, Math.round(h * 0.6)).data;
            let sum = 0, n = 0;
            for (let i = 0; i < d.length; i += 4) { sum += lum(d, i); n += 1; }
            return Math.round((sum / n) * 10) / 10;
          })();
          const barEl = document.querySelector('[data-current-bar]');
          const barRect = barEl ? barEl.getBoundingClientRect() : null;
          return JSON.stringify({
            current: band(0, h),
            neighbour: band(h + 2, c.height),
            barColumn,
            barNeighbour,
            bar: barRect ? { x: Math.round(barRect.left), w: Math.round(barRect.width) } : null,
          });
        })()`,
        awaitPromise: true,
        returnByValue: true,
      })
    ).result.value,
  );
  chrome.kill();
  const delta = Math.round((read.current - read.neighbour) * 10) / 10;
  const barDelta = Math.round((read.barColumn - read.barNeighbour) * 10) / 10;
  // The bar is the unmistakable marker; the row tint alone was the near-miss the council split on.
  const barOk = Math.abs(barDelta) >= 30;
  const ok = Math.abs(delta) >= FLOOR && barOk;
  if (!ok) failures += 1;
  console.log(
    `${theme}: row luminance ${read.current} vs ${read.neighbour}, delta ${delta} (floor ${FLOOR}); bar column ${read.barColumn} vs ${read.barNeighbour}, delta ${barDelta} (floor 30); bar rect ${JSON.stringify(read.bar)} - ${ok ? 'PASS' : 'FAIL'}`,
  );
}

if (PLANT) {
  if (failures === 0) {
    console.log(
      'current marker: PLANT NOT CAUGHT - the bar was removed from the DOM and every row still passed, so this gate is not measuring the marker it names',
    );
    process.exit(1);
  }
  console.log(`current marker: plant caught - ${failures} row(s) failed with the bar removed`);
  process.exit(0);
}
process.exit(failures === 0 ? 0 : 1);
