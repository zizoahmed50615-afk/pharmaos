// Ask the live DOM for the top bar's numbers at an exact viewport.
//
// --dump-dom would be simpler but it will not render narrower than ~500 CSS px,
// so a 390 measurement taken that way is a measurement of a different layout.
// This drives Chrome over CDP instead: set the device metrics to the exact
// width and height, load the page, wait for the app, then evaluate the probe in
// the page. Same bundle as render.mjs (run render.mjs first).
import { spawn } from 'node:child_process';
import { writeFileSync, existsSync } from 'node:fs';
import { attachFetch } from './net.mjs';

const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
if (!existsSync(`${OUT}/page.html`)) throw new Error('run render.mjs first to build the bundle');
const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome-stable';
const PORT = 9333;

const PAGE_FN = `(() => {
  const out = {};
  const box = (el) => { const b = el.getBoundingClientRect(); return {x:Math.round(b.x),y:Math.round(b.y),w:Math.round(b.width),h:Math.round(b.height)}; };
  const paint = (el) => { const c = getComputedStyle(el); return {color:c.color,bg:c.backgroundColor,size:c.fontSize,weight:c.fontWeight}; };
  const header = document.querySelector('header');
  if (!header) return {error:'no header'};
  const hc = getComputedStyle(header);
  out.header = {box: box(header), bg: hc.backgroundColor, padding: hc.padding, gap: hc.gap, border: hc.borderBottomColor};
  out.children = [...header.children].map((el) => ({tag: el.tagName.toLowerCase(), text: (el.textContent||'').trim().slice(0,24), box: box(el), paint: paint(el)}));
  const targets = [...header.querySelectorAll('a,button,input,select,[role="menuitem"]')].filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
  out.targets = targets.map((el) => { const o = {tag: el.tagName.toLowerCase(), text: (el.textContent||'').trim().slice(0,20), box: box(el), paint: paint(el)}; const svg = el.querySelector('svg'); if (svg) o.chevron = paint(svg); return o; });
  out.gapsBetweenTargets = out.targets.slice(1).map((t, i) => Math.round(Math.abs(out.targets[i].box.x - (t.box.x + t.box.w))));
  const seen = {};
  [...header.querySelectorAll('*')].forEach((el) => {
    if (!(el.textContent||'').trim()) return;
    const p = paint(el);
    if (p.color === 'rgba(0, 0, 0, 0)') return;
    const px = parseFloat(p.size);
    if (!seen[p.color] || px < seen[p.color].px) seen[p.color] = {px, weight: p.weight, sample: (el.textContent||'').trim().slice(0,16)};
  });
  out.textColors = seen;
  // the second row: the tab strip, for the same treatment
  const tab = document.querySelector('[data-tab-bar]') || document.querySelector('nav[aria-label]');
  if (tab) out.tabBar = {box: box(tab), paint: paint(tab)};
  return out;
})()`;

const chrome = spawn(CHROME, [
  '--headless=new',
  '--disable-gpu',
  '--no-sandbox',
  '--hide-scrollbars',
  `--user-data-dir=/tmp/chrome-probe`,
  '--allow-file-access-from-files',
  `--remote-debugging-port=${PORT}`,
  'about:blank',
]);
chrome.stderr.on('data', () => {});

async function cdp(urlPath) {
  const res = await attachFetch(`http://127.0.0.1:${PORT}${urlPath}`);
  return res.json();
}
async function waitForChrome() {
  for (let i = 0; i < 60; i += 1) {
    try {
      const v = await cdp('/json/version');
      if (v.webSocketDebuggerUrl) return v.webSocketDebuggerUrl;
    } catch {
      /* not up yet */
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error('chrome did not open the debug port');
}

const wsUrl = await waitForChrome();
const ws = new WebSocket(wsUrl);
await new Promise((r) => ws.addEventListener('open', r, { once: true }));
let id = 0;
const pending = new Map();
ws.addEventListener('message', (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    pending.get(msg.id)(msg);
    pending.delete(msg.id);
  }
});
function send(method, params = {}, sessionId) {
  id += 1;
  const msg = { id, method, params };
  if (sessionId) msg.sessionId = sessionId;
  ws.send(JSON.stringify(msg));
  return new Promise((resolve) => pending.set(id, resolve));
}

const { result: targetInfo } = await send('Target.createTarget', { url: 'about:blank' });
const { result: attached } = await send('Target.attachToTarget', {
  targetId: targetInfo.targetId,
  flatten: true,
});
const sessionId = attached.sessionId;
await send('Page.enable', {}, sessionId);
await send('Runtime.enable', {}, sessionId);

const results = [];
for (const theme of ['light', 'dark']) {
  for (const [name, width, height] of [
    ['desktop', 1440, 1000],
    ['laptop', 1280, 800],
    ['narrow', 390, 844],
  ]) {
    await send(
      'Emulation.setDeviceMetricsOverride',
      { width, height, deviceScaleFactor: 1, mobile: false },
      sessionId,
    );
    await send(
      'Page.navigate',
      { url: `file://${OUT}/page.html?theme=${theme}&page=${process.env.HARNESS_PAGE ?? 'home'}` },
      sessionId,
    );
    await new Promise((r) => setTimeout(r, 2200));
    const ev = await send(
      'Runtime.evaluate',
      { expression: PAGE_FN, returnByValue: true, awaitPromise: false },
      sessionId,
    );
    results.push({
      theme,
      name,
      width,
      height,
      data: ev.result?.result?.value ?? { error: 'no value' },
    });
  }
}

writeFileSync('/tmp/probe.json', JSON.stringify(results, null, 2));
for (const r of results) {
  const d = r.data;
  if (d.error) {
    console.log(`${r.theme}/${r.name}: ${d.error}`);
    continue;
  }
  const t = d.targets ?? [];
  const minH = t.length ? Math.min(...t.map((x) => x.box.h)) : 0;
  const minW = t.length ? Math.min(...t.map((x) => x.box.w)) : 0;
  console.log(
    `${r.theme}/${r.name} (${r.width}x${r.height}): header ${d.header.box.w}x${d.header.box.h} bg ${d.header.bg} | children ${(d.children ?? []).length} | targets ${t.length} | min target ${minW}x${minH} | gaps ${JSON.stringify(d.gapsBetweenTargets)}`,
  );
}
ws.close();
chrome.kill('SIGKILL');
