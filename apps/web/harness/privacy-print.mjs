// WHAT COMES OUT OF A PRINTER WHEN A PHARMACIST PRINTS A PRIVACY RECORD.
//
// Every frame this harness has ever shot of /privacy is a screen frame. `PRINT_ONLY` in
// print-only.mjs names the three pages whose content lives on paper (receipt, rxprint, zreport)
// and puts print media on for them; /privacy is not among them, so the media query has never been
// applied to it and nobody has seen the sheet. A privacy record is a thing a person may ask for on
// paper, so the sheet is shot here, under print media, at the widths a page is printed at.
//
// It shoots, it does not judge: the frames are for a person to look at. What it does report is the
// facts a look needs - whether print media actually applied, how tall the document is, and whether
// the app's own chrome (the tab strip, the rail) is still in the document, because chrome on a
// printed record is the defect this lane exists to find.
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { STATES } from './states.mjs';

const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome-stable';
const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
const PACK = process.env.HARNESS_PRINT_PACK ?? '/downloads/privacy-print';
const PORT = Number(process.env.HARNESS_PRINT_PORT ?? 9411);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const SHOTS = [
  { name: 'access', state: 'PR2access', width: 1440, height: 1000 },
  { name: 'access-narrow', state: 'PR2access', width: 390, height: 844 },
];

function url(state, theme) {
  const s = STATES[state];
  const params = new URLSearchParams({ theme, page: s.page });
  if (s.router) params.set('router', '1');
  if (s.route) params.set('route', s.route);
  if (s.role) params.set('role', s.role);
  if (s.id) params.set('id', s.id);
  if (s.tab) params.set('tab', s.tab);
  return `file://${OUT}/page.html?${params.toString()}`;
}

async function shoot({ name, state, width, height }) {
  const profile = `/tmp/chrome-print-${name}`;
  rmSync(profile, { recursive: true, force: true });
  const chrome = spawn(
    CHROME,
    [
      '--headless=new',
      '--disable-gpu',
      '--no-sandbox',
      '--hide-scrollbars',
      '--allow-file-access-from-files',
      `--remote-debugging-port=${PORT}`,
      `--user-data-dir=${profile}`,
      `--window-size=${width},${height}`,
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
  try {
    for (let i = 0; i < 60 && !ws; i += 1) {
      try {
        const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
        const target = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
        if (target) ws = new WebSocket(target.webSocketDebuggerUrl);
      } catch {
        // chrome is not listening yet
      }
      if (!ws) await sleep(250);
    }
    if (!ws) throw new Error('no chrome target');
    await new Promise((r) => ws.addEventListener('open', r));
    ws.addEventListener('message', (event) => {
      const message = JSON.parse(event.data);
      if (message.id && pending.has(message.id)) {
        pending.get(message.id)(message.result);
        pending.delete(message.id);
      }
    });
    await send('Page.enable');
    await send('Runtime.enable');
    // THE MEDIA IS THE POINT: this is the only place the print block is ever applied to /privacy.
    await send('Emulation.setEmulatedMedia', { media: 'print' });
    await send('Page.navigate', { url: url(state, 'light') });
    await sleep(8000);
    const probe = await send('Runtime.evaluate', {
      expression: `(() => {
        const cs = (sel) => { const el = document.querySelector(sel); return el ? getComputedStyle(el).display : 'absent'; };
        return {
          print: matchMedia('print').matches,
          height: document.documentElement.scrollHeight,
          width: document.documentElement.scrollWidth,
          tabStrip: cs('[data-tab-strip]'),
          rail: cs('[data-rail], nav[aria-label]'),
          text: (document.body.innerText || '').length,
          heading: (document.querySelector('h1, [data-page-title]') || {}).textContent || '', ready: document.readyState, nodes: document.querySelectorAll('main *').length,
        };
      })()`,
      returnByValue: true,
    });
    const facts = probe?.result?.value ?? {};
    const shot = await send('Page.captureScreenshot', {
      format: 'png',
      captureBeyondViewport: true,
      clip: { x: 0, y: 0, width, height: Math.max(facts.height ?? height, height), scale: 1 },
    });
    mkdirSync(PACK, { recursive: true });
    const file = `${PACK}/${name}-print-${width}.png`;
    writeFileSync(file, Buffer.from(shot.data, 'base64'));
    console.log(
      `${name} ${width}: print=${facts.print} page=${facts.width}x${facts.height} text=${facts.text} tabStrip=${facts.tabStrip} rail=${facts.rail} -> ${file}`,
    );
  } finally {
    if (ws) ws.close();
    chrome.kill();
  }
}

for (const shot of SHOTS) await shoot(shot);
