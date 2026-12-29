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
const BP = 9600 + Math.floor(Math.random() * 300);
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
await scan('6224000000924');
await ev(
  `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const all=[...document.querySelectorAll('[data-pos-qty]')].filter(e=>e.offsetParent!==null);const inp=all[all.length-1];if(!inp)return 0;inp.focus();
Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set.call(inp,'40');inp.dispatchEvent(new Event('input',{bubbles:true}));await s(2500);return 1})()`,
  true,
);
const probe = `(()=>{const R=(s)=>{const e=document.querySelector(s);if(!e)return null;const b=e.getBoundingClientRect();return {x:Math.round(b.left),y:Math.round(b.top),w:Math.round(b.width),h:Math.round(b.height),bottom:Math.round(b.bottom)};};
 const bar=R('[data-pos-bar]');const pay=R('[data-pos-pay]');const cancel=R('[data-pos-cancel-sale]');
 const main=document.querySelector('main');
 const hitEl=pay?document.elementFromPoint(Math.round(pay.x+pay.w/2),Math.round(pay.y+pay.h/2)):null;
 return {innerH:window.innerHeight,bar,pay,cancel,scrollTop:main?Math.round(main.scrollTop):null,scrollMax:main?Math.round(main.scrollHeight-main.clientHeight):null,
  barGap:bar?Math.round(window.innerHeight-bar.bottom):null,
  payOnScreen:pay?(pay.y>=0&&pay.bottom<=window.innerHeight):null,
  hit:hitEl?{tag:hitEl.tagName,cls:(hitEl.className||'').toString().slice(0,40),isPay:!!hitEl.closest('[data-pos-pay]'),txt:(hitEl.textContent||'').trim().slice(0,14)}:null};})()`;
console.log('TOP', JSON.stringify(await ev(probe)));
await ev(
  `(()=>{const m=document.querySelector('main');if(m)m.scrollTop=m.scrollHeight;return m?m.scrollTop:null;})()`,
);
await sleep(900);
console.log('END', JSON.stringify(await ev(probe)));
await ev(
  `(()=>{const m=document.querySelector('main');if(m)m.scrollTop=Math.round((m.scrollHeight-m.clientHeight)/2);return 1})()`,
);
await sleep(700);
console.log('MID', JSON.stringify(await ev(probe)));
chrome.kill();
process.exit(0);
