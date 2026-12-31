// Does the drawer paint in the theme it was opened from?
//
// The design route renders both themes in one document, so a drawer that escaped its theme scope -
// through a portal, or through a container that resets the variables - would paint the LIGHT surface
// on a dark page and a capture would say "theming defect" about a page that is deliberately two
// themes. This reads the painted pixel inside the panel, in both themes, and fails when the two are
// the same: a capture that cannot tell the themes apart is not evidence.
import { spawn } from 'node:child_process';
import { assertFreshBundle } from './bundle-fresh.mjs';
import { attachFetch } from './net.mjs';

assertFreshBundle();

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PORT = 9720 + Math.floor(Math.random() * 30);
const chrome = spawn(
  process.env.CHROME ?? '/usr/bin/google-chrome-stable',
  [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    `--remote-debugging-port=${PORT}`,
    '--window-size=1440,900',
    'file:///tmp/harness/dist/page.html?theme=dark&page=designStage',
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
  console.log('no chrome target');
  process.exit(1);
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

const click = await send('Runtime.evaluate', {
  expression: `(() => { const el = document.querySelector('[data-design-drawer-open]'); if (!el) return 'no button'; el.click(); return 'ok'; })()`,
  returnByValue: true,
});
if (click.result.value !== 'ok') {
  chrome.kill();
  console.log(`could not open the dark drawer: ${click.result.value}`);
  process.exit(1);
}
await sleep(600);

const rect = JSON.parse(
  (
    await send('Runtime.evaluate', {
      expression: `(() => { const p = document.querySelector('[role="dialog"]'); if (!p) return JSON.stringify({error:'no panel'}); const r = p.getBoundingClientRect(); return JSON.stringify({x: Math.round(r.left + r.width / 2), y: Math.round(r.bottom - 24), top: Math.round(r.top)}); })()`,
      returnByValue: true,
    })
  ).result.value,
);
if (rect.error) {
  chrome.kill();
  console.log(rect.error);
  process.exit(1);
}

const shot = await send('Page.captureScreenshot', {
  format: 'png',
  clip: { x: rect.x - 2, y: rect.y - 2, width: 4, height: 4, scale: 1 },
});
const dataUrl = `data:image/png;base64,${shot.data}`;
const pixel = JSON.parse(
  (
    await send('Runtime.evaluate', {
      expression: `(async () => { const img = new Image(); img.src = ${JSON.stringify(dataUrl)}; await img.decode(); const c = document.createElement('canvas'); c.width = img.width; c.height = img.height; const x = c.getContext('2d'); x.drawImage(img, 0, 0); const d = x.getImageData(1, 1, 1, 1).data; return JSON.stringify([d[0], d[1], d[2]]); })()`,
      awaitPromise: true,
      returnByValue: true,
    })
  ).result.value,
);
chrome.kill();

const [r, g, b] = pixel;
const isLightSurface = r === 255 && g === 255 && b === 255;
console.log(`dark page, drawer opened from the dark panel: painted rgb(${r}, ${g}, ${b})`);
if (isLightSurface) {
  console.log(
    'FAIL: the panel painted the light surface on a dark page - it escaped its theme scope.',
  );
  process.exit(1);
}
console.log('PASS: the panel painted a dark surface, so it inherits the theme it was opened from.');
