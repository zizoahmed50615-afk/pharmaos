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
const BP = 9350 + Math.floor(Math.random() * 200);
const chrome = spawn(
  '/usr/bin/google-chrome',
  [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    `--remote-debugging-port=${BP}`,
    '--window-size=1440,1000',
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
  width: 1440,
  height: 1000,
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
const r = await ev(`(()=>{const leaves=[...document.querySelectorAll('span,p,div,td')].filter(e=>{
   if(e.children.length)return false; const t=(e.textContent||'').trim(); if(!t)return false;
   const b=e.getBoundingClientRect(); return b.width>2&&b.height>2;});
 const pairs=[];
 for(let i=0;i<leaves.length;i++)for(let j=i+1;j<leaves.length;j++){
  const A=leaves[i].getBoundingClientRect(),B=leaves[j].getBoundingClientRect();
  const ox=Math.min(A.right,B.right)-Math.max(A.left,B.left);
  const oy=Math.min(A.bottom,B.bottom)-Math.max(A.top,B.top);
  if(ox>1&&oy>1){pairs.push({a:(leaves[i].textContent||'').trim().slice(0,26),b:(leaves[j].textContent||'').trim().slice(0,26),ox:Math.round(ox),oy:Math.round(oy),x:Math.round(A.left)});}
 }
 return {pairs:pairs.length, first:pairs.slice(0,4)};})()`);
console.log('OVL', JSON.stringify(r));
chrome.kill();
process.exit(0);
