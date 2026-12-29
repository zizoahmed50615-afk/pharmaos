import { spawn } from 'node:child_process';
const argv = process.argv.slice(2);
const opt = (n, d) => {
  const i = argv.indexOf(`--${n}`);
  return i === -1 ? d : argv[i + 1];
};
const token = opt('token', ''),
  csrf = opt('csrf', ''),
  port = opt('port', '3100');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const BP = 9450 + Math.floor(Math.random() * 200);
const chrome = spawn(
  '/usr/bin/google-chrome',
  [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    `--remote-debugging-port=${BP}`,
    '--window-size=390,844',
    'about:blank',
  ],
  { stdio: 'ignore' },
);
let ws,
  id = 0;
const pending = new Map();
const send = (m, p = {}) =>
  new Promise((res) => {
    const mine = ++id;
    pending.set(mine, res);
    ws.send(JSON.stringify({ id: mine, method: m, params: p }));
  });
let t;
for (let i = 0; i < 120; i++) {
  try {
    const l = await (await fetch(`http://127.0.0.1:${BP}/json/list`)).json();
    t = l.find((x) => x.type === 'page');
    if (t) break;
  } catch {}
  await sleep(250);
}
ws = new WebSocket(t.webSocketDebuggerUrl);
await new Promise((r) => {
  ws.onopen = r;
});
ws.onmessage = (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) {
    pending.get(m.id)(m.result ?? m);
    pending.delete(m.id);
  }
};
const ev = async (x, a = false) =>
  (await send('Runtime.evaluate', { expression: x, awaitPromise: a, returnByValue: true }))?.result
    ?.value;
await send('Page.enable');
await send('Runtime.enable');
await send('Emulation.setFocusEmulationEnabled', { enabled: true });
await send('Network.enable');
await send('Emulation.setDeviceMetricsOverride', {
  width: 390,
  height: 844,
  deviceScaleFactor: 1,
  mobile: false,
});
for (const d of ['127.0.0.1', 'localhost'])
  for (const [n, v] of [
    ['pharmaos_access', token],
    ['pharmaos_csrf', csrf],
    ['pharmaos_theme', 'light'],
  ])
    if (v) await send('Network.setCookie', { name: n, value: v, domain: d, path: '/' });
await send('Page.navigate', { url: `http://127.0.0.1:${port}/pos` });
await sleep(6000);
await ev(
  `(async()=>{try{localStorage.clear();sessionStorage.clear();}catch(e){}location.reload();return 1})()`,
  true,
);
await sleep(8000);
await ev(
  `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const n=document.querySelector('[data-ereceipt-setup-notice]');if(n){const b=n.querySelector('button');if(b)b.click();await s(900);}return 1})()`,
  true,
);
const scan = async (c) => {
  await ev(
    `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const sc=document.querySelector('[data-pos-scan]');if(!sc)return 0;sc.focus();
Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set.call(sc,'${c}');sc.dispatchEvent(new Event('input',{bubbles:true}));await s(400);
sc.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));await s(3200);return 1})()`,
    true,
  );
};
await scan('6224000000017');
await ev(
  `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const p=document.querySelector('[data-pos-pay]');if(p)p.click();await s(2200);return 1})()`,
  true,
);
const r =
  await ev(`(()=>{const at=(x,y)=>{const e=document.elementFromPoint(x,y);return e?{tag:e.tagName,cls:(e.className||'').toString().slice(0,40),inDialog:!!e.closest('[role=dialog]'),isScrim:!!(e.dataset&&e.dataset.scrim!==undefined)||/bg-black/.test((e.className||'').toString()),txt:(e.textContent||'').trim().slice(0,12)}:null;};
 const box=(s)=>{const e=document.querySelector(s);if(!e)return null;const b=e.getBoundingClientRect();return {x:Math.round(b.left+b.width/2),y:Math.round(b.top+b.height/2),w:Math.round(b.width),h:Math.round(b.height)};};
 const search=box('[data-pos-scan]');const tab=box('button[data-tab]');const tabNew=box('button[data-tab-new]');
 const dlg=document.querySelector('[role=dialog]');
 return {dialogOpen:!!dlg, search, searchHit:search?at(search.x,search.y):null, tab, tabHit:tab?at(tab.x,tab.y):null, tabNew, tabNewHit:tabNew?at(tabNew.x,tabNew.y):null,
  scrims:[...document.querySelectorAll('div')].filter(d=>/bg-black\\//.test((d.className||'').toString())).map(d=>{const b=d.getBoundingClientRect();return {y:Math.round(b.top),h:Math.round(b.height),z:getComputedStyle(d).zIndex};})};})()`);
console.log('MODAL', JSON.stringify(r, null, 1));
chrome.kill();
process.exit(0);
