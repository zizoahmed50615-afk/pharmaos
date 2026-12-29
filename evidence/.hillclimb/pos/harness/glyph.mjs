// HOW BIG IS A DIGIT, IN PIXELS, ON THE ROW THAT SHOWS IT.
//
// Judge B measured the «٠» in a product name as 2x2 device pixels with a 2px gap and called it
// threshold-invariant, so it is not anti-aliasing: the glyph is drawn correctly and is too small to
// read. The Arabic-Indic zero is a dot by convention, and the convention assumes a line height this
// screen does not have. That is a claim about pixels, so it is measured in pixels and not argued.
//
// The instrument measures the INK, not the layout box: a digit's advance width says nothing about
// whether a human can see it. It takes the computed font of the element that actually carries the
// name in the DOM (family, weight, size, letter-spacing untouched) and rasterises the glyph on a
// canvas at deviceScaleFactor 1 - the same 1:1 mapping the screenshot has - then reads the alpha
// channel for the ink bounding box and the ink pixel count. Rendering through a canvas rather than
// scraping the frame means the answer is a property of the type, not of where the row happened to
// land in a 390px viewport.
//
// Run it against a cart that contains a product whose name ends in a strength, and it prints, per
// width, every visible name with digits in it plus the zero, the two and a Western zero at that
// name's own font. The parent's threshold: 3px or more for the zero, or the strength comes out of
// the name and is set in Western digits.
import { spawn } from 'node:child_process';

const argv = process.argv.slice(2);
const opt = (n, d) => {
  const i = argv.indexOf(`--${n}`);
  return i === -1 ? d : argv[i + 1];
};
const token = opt('token', ''),
  csrf = opt('csrf', ''),
  port = opt('port', '3100');
const widths = opt('widths', '390,1440').split(',').map(Number);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const BP = 9500 + Math.floor(Math.random() * 400);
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
for (const d of ['127.0.0.1', 'localhost'])
  for (const [n, v] of [
    ['pharmaos_access', token],
    ['pharmaos_csrf', csrf],
    ['pharmaos_theme', 'light'],
  ])
    if (v) await send('Network.setCookie', { name: n, value: v, domain: d, path: '/' });

const scan = async (code) =>
  ev(
    `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const sc=document.querySelector('[data-pos-scan]');if(!sc)return 'no-scan';sc.focus();
 Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set.call(sc,'${code}');sc.dispatchEvent(new Event('input',{bubbles:true}));await s(400);
 sc.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));await s(3200);return 'ok'})()`,
    true,
  );
const setQty = async (i, q) =>
  ev(
    `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const all=[...document.querySelectorAll('[data-pos-qty]')].filter(e=>e.offsetParent!==null);const inp=all[${i}];
 if(!inp)return 'no-input';inp.focus();Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set.call(inp,'${q}');
 inp.dispatchEvent(new Event('input',{bubbles:true}));await s(1800);return 'ok'})()`,
    true,
  );

const PROBE = `(()=>{
  const cv=document.createElement('canvas'); cv.width=120; cv.height=60;
  const cx=cv.getContext('2d',{willReadFrequently:true});
  const ink=(ch)=>{cx.clearRect(0,0,120,60);cx.fillText(ch,12,44);
    const d=cx.getImageData(0,0,120,60).data; let x0=999,x1=-1,y0=999,y1=-1,n=0;
    for(let y=0;y<60;y++)for(let x=0;x<120;x++){const a=d[(y*120+x)*4+3]; if(a>40){n++; if(x<x0)x0=x; if(x>x1)x1=x; if(y<y0)y0=y; if(y>y1)y1=y;}}
    return x1<0?{w:0,h:0,px:0}:{w:x1-x0+1,h:y1-y0+1,px:n};};
  const out=[];
  for(const e of document.querySelectorAll('span,p,td,div')){
    if(e.getClientRects().length===0) continue;
    const txt=(e.textContent||'').trim();
    if(!txt || txt.length>48 || !/[0-9\\u0660-\\u0669]/.test(txt)) continue;
    if(e.querySelector('span,p,td,div')) continue;
    const cs=getComputedStyle(e); const r=e.getBoundingClientRect();
    if(r.width<8||r.height<8) continue;
    cx.font = cs.fontStyle+' '+cs.fontWeight+' '+cs.fontSize+' '+cs.fontFamily;
    out.push({text:txt, size:cs.fontSize, weight:cs.fontWeight, family:cs.fontFamily.split(',')[0], y:Math.round(r.top), h:Math.round(r.height),
      zero:ink('\\u0660'), two:ink('\\u0662'), western:ink('0')});
  }
  return out;})()`;

for (const w of widths) {
  const h = w === 390 ? 844 : 1000;
  await send('Emulation.setDeviceMetricsOverride', {
    width: w,
    height: h,
    deviceScaleFactor: 1,
    mobile: false,
  });
  await send('Page.navigate', { url: `http://127.0.0.1:${port}/pos` });
  await sleep(6000);
  await ev(
    `(async()=>{try{localStorage.clear();sessionStorage.clear();}catch(e){} location.reload(); return 1})()`,
    true,
  );
  await sleep(8000);
  await scan('6224000000017');
  await setQty(0, '2');
  await scan('6224000000924');
  await setQty(-1, '40');
  await sleep(1200);
  const raw = await send('Runtime.evaluate', { expression: PROBE, returnByValue: true });
  if (raw?.exceptionDetails) console.log('EXC', JSON.stringify(raw.exceptionDetails).slice(0, 500));
  const res = raw?.result?.value;
  console.log(`== ${w}x${h}`);
  for (const r of res || []) console.log('  ' + JSON.stringify(r));
}
process.exit(0);
