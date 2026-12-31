// PRINT MEDIA, SHOT AND MEASURED.
//
// `globals.css` has a print block that hides `body *` and un-hides only `.receipt-print` and
// `.till-z-print` and their ancestors. So a screen that carries neither prints a blank sheet, and
// no screen frame can show that: a screen frame is not the media the printer uses. This module is
// the instrument - it opens a harness page under print media, reads what survived, and writes the
// sheet.
//
// It shoots and reports; it does not judge. `text=0` on a white page is the fact that matters, and
// a person reads the frame.
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { attachFetch } from './net.mjs';

const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome-stable';
export const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let port = Number(process.env.HARNESS_PRINT_PORT ?? 9421);

/** Shoot one harness URL under print media. Returns the facts a look needs, and writes the PNG. */
export async function shootPrintMedia({ url, width = 1440, height = 1000, png, settle = 3500 }) {
  const mine = (port += 1);
  const profile = `/tmp/chrome-print-${mine}`;
  rmSync(profile, { recursive: true, force: true });
  const chrome = spawn(
    CHROME,
    [
      '--headless=new',
      '--disable-gpu',
      '--no-sandbox',
      '--hide-scrollbars',
      '--allow-file-access-from-files',
      `--remote-debugging-port=${mine}`,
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
      const mine2 = ++id;
      pending.set(mine2, resolve);
      ws.send(JSON.stringify({ id: mine2, method, params }));
    });
  try {
    for (let i = 0; i < 60 && !ws; i += 1) {
      try {
        const list = await (await attachFetch(`http://127.0.0.1:${mine}/json/list`)).json();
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
    // THE MEDIA IS THE POINT: this is the only place the print block is ever applied.
    await send('Emulation.setEmulatedMedia', { media: 'print' });
    await send('Page.navigate', { url });
    await sleep(settle);
    const probe = await send('Runtime.evaluate', {
      expression: `(() => {
        const state = (sel) => {
          const el = document.querySelector(sel);
          if (!el) return 'none';
          const cs = getComputedStyle(el);
          const shown = cs.display !== 'none' && cs.visibility !== 'hidden';
          return shown ? 'visible' : 'hidden';
        };
        const text = (document.body.innerText || '').trim();
        return {
          print: matchMedia('print').matches,
          height: document.documentElement.scrollHeight,
          width: document.documentElement.scrollWidth,
          text: text.length,
          receipt: state('.receipt-print'),
          tillz: state('.till-z-print'),
          privacy: state('.privacy-print'),
        };
      })()`,
      returnByValue: true,
    });
    const facts = probe?.result?.value ?? {};
    if (png) {
      const shot = await send('Page.captureScreenshot', {
        format: 'png',
        captureBeyondViewport: true,
        clip: { x: 0, y: 0, width, height: Math.max(facts.height ?? height, height), scale: 1 },
      });
      mkdirSync(png.replace(/\/[^/]+$/, ''), { recursive: true });
      writeFileSync(png, Buffer.from(shot.data, 'base64'));
    }
    return { ...facts, png: png ?? null };
  } finally {
    if (ws) ws.close();
    chrome.kill();
  }
}
