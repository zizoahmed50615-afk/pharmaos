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
const BP = 9700 + Math.floor(Math.random() * 200);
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
const r = await ev(
  `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const R=(s)=>{const e=document.querySelector(s);if(!e)return null;const b=e.getBoundingClientRect();return {x:Math.round(b.left),y:Math.round(b.top),w:Math.round(b.width),h:Math.round(b.height)};};
 const bar=R('[data-pos-bar]');const pay=R('[data-pos-pay]');const cancel=R('[data-pos-cancel-sale]');
 const rows0=[];const rows=[...document.querySelectorAll('[data-pos-qty]')].filter(e=>e.offsetParent!==null).map(e=>e.getBoundingClientRect());
 const lastBottom=rows.length?Math.round(Math.max(...rows.map(r=>r.bottom))):null;
 const main=document.querySelector('main');
 return {bar,pay,cancel,clearance:bar&&lastBottom?Math.round(bar.top-lastBottom):null,
  payWidest: pay&&cancel? pay.w>cancel.w:null, cancelOnScreen: cancel? (cancel.x>=0&&cancel.x+cancel.w<=window.innerWidth):null,
  reserve:getComputedStyle(document.documentElement).getPropertyValue('--pos-bar-reserve'),
  mainScrollH:main?main.scrollHeight:null, mainClientH:main?main.clientHeight:null,
  atTop:{barBottom:bar?Math.round(bar.y+bar.h):null,innerH:window.innerHeight,gap:bar?Math.round(window.innerHeight-(bar.y+bar.h)):null}};
 if(main){main.scrollTop=main.scrollHeight;await s(600);}
 const bar2=R('[data-pos-bar]');const pay2=R('[data-pos-pay]');
 const hit=pay2?document.elementFromPoint(pay2.x+Math.round(pay2.w/2),pay2.y+Math.round(pay2.h/2)):null;
 r2={atEnd:{barBottom:bar2?Math.round(bar2.y+bar2.h):null,innerH:window.innerHeight,gap:bar2?Math.round(window.innerHeight-(bar2.y+bar2.h)):null,pay:pay2,
   payOnScreen:pay2?(pay2.y>=0&&pay2.y+pay2.h<=window.innerHeight):null,
   hitIsPay:hit?(!!hit.closest('[data-pos-pay]')):null,hitTag:hit?hit.tagName:null}};
 return {...r,...r2};})()`,
  true,
);
console.log('BAR', JSON.stringify(r));
chrome.kill();
process.exit(0);
