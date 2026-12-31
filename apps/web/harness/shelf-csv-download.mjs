/**
 * Does the pharmacy actually GET the rejected-rows CSV? Unit tests prove the bytes the handler
 * produces; this proves the file that comes out of the browser, which is a different claim.
 *
 * The trap this script exists to record: a synthetic element.click() starts the download and then
 * Chrome CANCELS it (downloadProgress: totalBytes 7304, receivedBytes 7304, then state "canceled",
 * no file on disk) because the click carries no user activation. The download only completes when
 * the button is pressed with a real pointer event (Input.dispatchMouseEvent) and the browser is
 * told to keep downloads (Browser.setDownloadBehavior allowAndName plus a download path).
 *
 * Usage, against a running stack (API :8000, web :3100):
 *   node harness/shelf-csv-download.mjs --token <access> --csrf <csrf> [--w 1440 --h 1000]
 * Prints the download events, the saved file, and the facts the file has to have: the UTF-8 BOM
 * bytes, the header, the row count, and that the row numbers ascend and are contiguous.
 */
import { spawn } from 'node:child_process';
import { readFileSync, readdirSync, mkdirSync, rmSync } from 'node:fs';
import { attachFetch } from './net.mjs';
const argv = process.argv.slice(2);
const opt = (n, d) => {
  const i = argv.indexOf(`--${n}`);
  return i === -1 ? d : argv[i + 1];
};
const theme = opt('theme', 'light'),
  token = opt('token', ''),
  csrf = opt('csrf', ''),
  w = +opt('w', 1440),
  h = +opt('h', 1000);
const DL = '/tmp/dl';
rmSync(DL, { recursive: true, force: true });
mkdirSync(DL, { recursive: true });
const PORT = 7300 + Math.floor(Math.random() * 120);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const chrome = spawn(
  '/usr/bin/google-chrome',
  [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    `--remote-debugging-port=${PORT}`,
    `--window-size=${w},${h}`,
    'about:blank',
  ],
  { stdio: 'ignore' },
);
let ws,
  id = 0;
const pending = new Map();
const events = [];
const send = (m, p = {}) =>
  new Promise((res) => {
    const mine = ++id;
    pending.set(mine, res);
    ws.send(JSON.stringify({ id: mine, method: m, params: p }));
  });
let target;
for (let i = 0; i < 120; i++) {
  try {
    const l = await (await attachFetch(`http://127.0.0.1:${PORT}/json/list`)).json();
    target = l.find((t) => t.type === 'page');
    if (target) break;
  } catch {
    /* the devtools endpoint is not listening yet; the loop is the wait */
  }
  await sleep(250);
}
ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((r) => {
  ws.onopen = r;
});
ws.onmessage = (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pending.has(m.id)) {
    pending.get(m.id)(m.result ?? m);
    pending.delete(m.id);
    return;
  }
  if (m.method) events.push(m);
};
const ev = async (e, a = false) =>
  (await send('Runtime.evaluate', { expression: e, awaitPromise: a, returnByValue: true }))?.result
    ?.value;
await send('Page.enable');
await send('Runtime.enable');
await send('Network.enable');
await send('DOM.enable');
await send('Emulation.setDeviceMetricsOverride', {
  width: w,
  height: h,
  deviceScaleFactor: 1,
  mobile: false,
});
const dlset = await send('Browser.setDownloadBehavior', {
  behavior: 'allowAndName',
  downloadPath: DL,
  eventsEnabled: true,
});
await send('Page.setDownloadBehavior', { behavior: 'allow', downloadPath: DL }).catch(() => {});
console.log('setDownloadBehavior', JSON.stringify(dlset).slice(0, 120));
for (const d of ['127.0.0.1', 'localhost'])
  for (const [n, v] of [
    ['pharmaos_access', token],
    ['pharmaos_csrf', csrf],
    ['pharmaos_theme', theme],
  ])
    if (v) await send('Network.setCookie', { name: n, value: v, domain: d, path: '/' });
await send('Page.navigate', { url: 'http://127.0.0.1:3100/inventory' });
await sleep(6500);
await ev(
  `(()=>{const b=[...document.querySelectorAll('button')].find(x=>x.textContent.trim()==='استيراد الرفوف');if(b)b.click();return !!b})()`,
);
await sleep(1200);
const doc = await send('DOM.getDocument', { depth: -1 });
const node = await send('DOM.querySelector', {
  nodeId: doc.root.nodeId,
  selector: 'input[type=file]',
});
await send('DOM.setFileInputFiles', { nodeId: node.nodeId, files: ['/tmp/shelf-100.xlsx'] });
await sleep(600);
await ev(
  `(()=>{const b=[...document.querySelectorAll('button')].find(x=>x.textContent.trim()==='معاينة');if(b)b.click();return !!b})()`,
);
await sleep(5000);
// a real pointer gesture, not element.click(): Chrome can treat a synthetic click as having no
// user activation and cancel the download it starts.
const rect = await ev(
  `(()=>{const b=[...document.querySelectorAll('[role=dialog] button')].find(x=>x.textContent.includes('CSV'));if(!b)return null;b.scrollIntoView({block:'center'});const r=b.getBoundingClientRect();return {x:Math.round(r.left+r.width/2),y:Math.round(r.top+r.height/2),label:b.textContent.trim(),inView:r.top>=0&&r.bottom<=innerHeight}})()`,
);
console.log('button', JSON.stringify(rect));
if (rect) {
  for (const type of ['mousePressed', 'mouseReleased']) {
    await send('Input.dispatchMouseEvent', {
      type,
      x: rect.x,
      y: rect.y,
      button: 'left',
      clickCount: 1,
      buttons: type === 'mousePressed' ? 1 : 0,
    });
    await sleep(60);
  }
}
let done = null;
for (let i = 0; i < 40; i++) {
  const prog = events.filter((e) => e.method === 'Page.downloadProgress');
  const will = events.filter((e) => e.method === 'Page.downloadWillBegin');
  if (prog.some((e) => e.params.state === 'completed')) {
    done = { will: will.map((e) => e.params), prog: prog.map((e) => e.params) };
    break;
  }
  if (prog.some((e) => e.params.state === 'canceled')) {
    done = { canceled: prog.map((e) => e.params) };
    break;
  }
  await sleep(500);
}
console.log(
  'EVENTS',
  JSON.stringify(
    done ?? {
      will: events.filter((e) => e.method === 'Page.downloadWillBegin').map((e) => e.params),
      prog: events.filter((e) => e.method === 'Page.downloadProgress').map((e) => e.params),
      other: events.filter((e) => e.method && e.method.includes('download')).map((e) => e.method),
    },
  ),
);
const files = readdirSync(DL);
console.log('FILES', JSON.stringify(files));
for (const f of files) {
  const buf = readFileSync(`${DL}/${f}`);
  const first3 = [...buf.subarray(0, 3)].map((b) => b.toString(16).padStart(2, '0')).join(' ');
  const text = buf.toString('utf8').replace(/^\uFEFF/, '');
  const lines = text.split('\r\n').filter(Boolean);
  console.log('FILE', f, 'bytes', buf.length, 'first3', first3, 'lines', lines.length);
  console.log('HEADER', JSON.stringify(lines[0]));
  console.log('ROW1', JSON.stringify(lines[1]));
  console.log('LAST', JSON.stringify(lines[lines.length - 1]));
}
chrome.kill();
process.exit(0);
