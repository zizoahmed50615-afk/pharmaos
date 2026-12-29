// Open the supplier ledger panel in a real render of the purchases page and
// shoot it. Two widths, plus the paid variant as the negative control: the
// no-payments note must disappear when a payment exists.
import { spawn } from 'node:child_process';
import { writeFileSync } from 'node:fs';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const chrome = spawn(
  '/usr/bin/google-chrome-stable',
  [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    '--hide-scrollbars',
    '--user-data-dir=/tmp/chrome-ledger',
    '--remote-debugging-port=9351',
    'about:blank',
  ],
  { stdio: 'ignore' },
);

let ws,
  id = 0;
const pending = new Map();
const errors = [];
const send = (m, p = {}) =>
  new Promise((res) => {
    const i = ++id;
    pending.set(i, { res });
    ws.send(JSON.stringify({ id: i, method: m, params: p }));
  });
for (let i = 0; i < 80; i++) {
  try {
    const l = await (await fetch('http://127.0.0.1:9351/json/list')).json();
    const p = l.find((t) => t.type === 'page');
    if (p) {
      ws = new WebSocket(p.webSocketDebuggerUrl);
      break;
    }
  } catch {
    // The debug port is not listening yet. That is the expected state for the
    // first few hundred milliseconds of this loop, not an error worth stopping
    // for; the loop's own attempt limit is what fails the shot.
  }
  await sleep(250);
}
await new Promise((r) => ws.addEventListener('open', r));
ws.addEventListener('message', (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) {
    pending.get(m.id).res(m.result);
    pending.delete(m.id);
    return;
  }
  if (m.method === 'Runtime.exceptionThrown')
    errors.push((m.params.exceptionDetails?.exception?.description || 'exception').slice(0, 300));
});
await send('Runtime.enable');
await send('Page.enable');

const clickByText = async (text) =>
  send('Runtime.evaluate', {
    expression: `(() => {
    const els = [...document.querySelectorAll('button,[role=tab]')];
    const el = els.find((e) => (e.textContent || '').trim().includes(${JSON.stringify(text)}));
    if (!el) return 'missing';
    el.click();
    return 'clicked';
  })()`,
    returnByValue: true,
  });

const shots = [];
for (const [name, w, h, paid] of [
  ['supplier-ledger-1440', 1440, 1000, 0],
  ['supplier-ledger-390', 390, 844, 0],
  ['supplier-ledger-390-paid', 390, 844, 1],
]) {
  await send('Emulation.setDeviceMetricsOverride', {
    width: w,
    height: h,
    deviceScaleFactor: 1,
    mobile: w < 500,
  });
  await send('Page.navigate', {
    url: `file:///tmp/harness/dist-ledger/page.html?theme=light${paid ? '&paid=1' : ''}`,
  });
  await sleep(1800);
  const tab = await clickByText('الموردون');
  await sleep(1200);
  const btn = await clickByText('الرصيد والمدفوعات');
  await sleep(1200);
  const state = await send('Runtime.evaluate', {
    expression: `JSON.stringify({
      note: [...document.querySelectorAll('p')].map(p=>p.textContent.trim()).filter(t=>t.includes('لا توجد مدفوعات')||t.includes('عدد المدفوعات')),
      dialogOpen: !!document.querySelector('[role=dialog]'),
      body: document.body.innerText.length
    })`,
    returnByValue: true,
  });
  console.log(name, tab.result.value, btn.result.value, state.result.value);
  const shot = await send('Page.captureScreenshot', { format: 'png' });
  const path = `/downloads/${name}.png`;
  writeFileSync(path, Buffer.from(shot.data, 'base64'));
  shots.push(path);
}
console.log('ERRORS', JSON.stringify(errors.slice(0, 5)));
console.log(shots.join('\n'));
chrome.kill();
