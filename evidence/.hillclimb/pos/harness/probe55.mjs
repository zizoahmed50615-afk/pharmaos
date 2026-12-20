// The one frame the criterion asks for: at 390, scrolled to the bottom, is the last cart line
// and its total fully clear of the pinned bar. Both themes, working till (notice dismissed).
import { spawn } from 'node:child_process';
const argv = process.argv.slice(2);
const opt = (n, d) => {
  const i = argv.indexOf(`--${n}`);
  return i === -1 ? d : argv[i + 1];
};
const token = opt('token', ''),
  csrf = opt('csrf', ''),
  theme = opt('theme', 'light'),
  port = opt('port', '3100'),
  out = opt('out', '');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const w = 390,
  h = 844,
  BP = 9000 + Math.floor(Math.random() * 800);
const chrome = spawn(
  '/usr/bin/google-chrome',
  [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    `--remote-debugging-port=${BP}`,
    `--window-size=${w},${h}`,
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
let target;
for (let i = 0; i < 120; i++) {
  try {
    const l = await (await fetch(`http://127.0.0.1:${BP}/json/list`)).json();
    target = l.find((t) => t.type === 'page');
    if (target) break;
  } catch {}
  await sleep(250);
}
ws = new WebSocket(target.webSocketDebuggerUrl);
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
  width: w,
  height: h,
  deviceScaleFactor: 1,
  mobile: false,
});
for (const d of ['127.0.0.1', 'localhost'])
  for (const [n, v] of [
    ['pharmaos_access', token],
    ['pharmaos_csrf', csrf],
    ['pharmaos_theme', theme],
  ])
    if (v) await send('Network.setCookie', { name: n, value: v, domain: d, path: '/' });
await send('Page.navigate', { url: `http://127.0.0.1:${port}/pos` });
await sleep(6000);
await ev(
  `(async()=>{try{localStorage.clear();sessionStorage.clear();}catch(e){}location.reload();return 1})()`,
  true,
);
await sleep(8000);
const scan = async (code) =>
  ev(
    `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const scan=document.querySelector('[data-pos-scan]');if(!scan)return 'no-scan';scan.focus();
Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set.call(scan,'${code}');scan.dispatchEvent(new Event('input',{bubbles:true}));await s(400);
scan.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));await s(3000);return 'ok'})()`,
    true,
  );
for (const c of opt('codes', '6224000000017,6224000000917,6224000000924,6224000000931').split(','))
  await scan(c.trim());
// the working till is the primary state; --notice present keeps the setup banner for its own frame
if (opt('notice', 'absent') !== 'present') {
  await ev(
    `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const n=document.querySelector('[data-ereceipt-setup-notice]');if(n){const b=n.querySelector('button');if(b)b.click();await s(1200);}return 1})()`,
    true,
  );
}
// scroll the real scroller to the bottom
const to = opt('scroll', 'bottom');
const scroll = await ev(
  `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const m=document.querySelector('main');
 if('${to}'==='bottom'){ if(m){m.scrollTop=m.scrollHeight;} window.scrollTo(0,document.body.scrollHeight);} else { if(m){m.scrollTop=0;} window.scrollTo(0,0);} await s(900);
 return m?{top:Math.round(m.scrollTop),h:Math.round(m.scrollHeight),client:Math.round(m.clientHeight)}:null})()`,
  true,
);
const meas =
  await ev(`(()=>{const bar=document.querySelector('[data-pos-bar]');const barTop=bar?Math.round(bar.getBoundingClientRect().top):null;
 const lis=[...document.querySelectorAll('[data-pos-line]')].filter(e=>e.offsetParent!==null);
 const last=lis[lis.length-1];const r=last?last.getBoundingClientRect():null;
 const total=last?last.querySelector('[data-pos-line-total]'):null;const tr=total?total.getBoundingClientRect():null;
 return {barTop, lines:lis.length, lastBottom:r?Math.round(r.bottom):null, clear:r&&barTop!==null?Math.round(barTop-r.bottom):null,
  totalBottom:tr?Math.round(tr.bottom):null, totalClear:tr&&barTop!==null?Math.round(barTop-tr.bottom):null,
  lastTotalText:total?total.textContent.trim():null};})()`);
console.log('BOTTOM', JSON.stringify({ ...meas, scroll, theme }));
if (out) {
  await ev(
    `(()=>{const st=document.createElement('style');st.textContent='*{caret-color:transparent !important}';document.head.appendChild(st);return 1})()`,
  );
  await sleep(150);
  const fs = await import('node:fs');
  fs.mkdirSync(out, { recursive: true });
  const sh = await send('Page.captureScreenshot', { format: 'png' });
  fs.writeFileSync(
    `${out}/${opt('name', 'bottom-390')}-${theme}-${opt('notice', 'absent')}.png`,
    Buffer.from(sh.data, 'base64'),
  );
  console.log(
    'FRAME',
    `${out}/${opt('name', 'bottom-390')}-${theme}-${opt('notice', 'absent')}.png`,
  );
}
chrome.kill();
process.exit(0);
