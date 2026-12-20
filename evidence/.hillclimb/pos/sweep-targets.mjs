/**
 * The targets sweep for the POS screen.
 *
 * WHY THIS FILE EXISTS. Twice tonight an instrument answered a narrower question than
 * the rule it claimed to check: a sweep that measured a page heading as a target, and a
 * static read of `min-h-11` that concluded a 19px control was fine because the class
 * was in the list. Both are the same defect - a check that can be satisfied by the
 * state it is meant to catch. So this sweep:
 *
 *   1. measures computed boxes, never class strings;
 *   2. names every element it measured (tag, data hook, id, class, words), not a count;
 *   3. proves it still works on every run: it plants a 20px button and requires the
 *      sweep to catch it, and plants a heading-sized non-control and requires the
 *      sweep to ignore it. If either probe fails, the sweep fails;
 *   4. applies the product's two floors and prints which one it used at this width:
 *      below `sm` 44x44; at `sm` and up 32x32 minimum, with 44 flagged as preferred
 *      for repeated hits. Under 32 is a defect at any width, so a 36x44 box fails at
 *      390 and passes at 1440 on height while still being reported under 44.
 *   5. separates the POS page from the shell's tab strip. The strip's targets are a
 *      shell component owned by another lane; they are reported, never silently
 *      dropped and never fixed from here.
 *
 * Exit code 0 only when: no page target is under the floor for this width, and both
 * self-test probes pass.
 *
 *   node .hillclimb/pos/sweep-targets.mjs --width 390 --height 844 \
 *     --token "$TOK" --csrf "$CSRF" --port 3100 [--scenario cart|empty] [--sheet]
 */
import { spawn } from 'node:child_process';

const argv = process.argv.slice(2);
const opt = (n, d) => {
  const i = argv.indexOf(`--${n}`);
  return i === -1 ? d : argv[i + 1];
};
const has = (n) => argv.includes(`--${n}`);
const token = opt('token', ''),
  csrf = opt('csrf', ''),
  port = opt('port', '3100');
const W = Number(opt('width', '390')),
  H = Number(opt('height', '844'));
const COARSE = opt('pointer', 'fine') === 'coarse';
const scenario = opt('scenario', 'cart');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// THE PREDICATE. A target is something a thumb or a pointer is expected to hit:
// a native control, an ARIA widget, a focusable element, or a label bound to a control.
// Everything else - headings, paragraphs, chips that are only styled, table cells -
// is not a target even when it is 19px tall, and must not be counted.
const PREDICATE = [
  'button',
  'a[href]',
  'input',
  'select',
  'textarea',
  '[role=button]',
  '[role=menuitem]',
  '[role=option]',
  '[role=tab]',
  '[role=checkbox]',
  '[tabindex]',
  'label[for]',
].join(',');

const BP = 9000 + Math.floor(Math.random() * 800);
const chrome = spawn(
  '/usr/bin/google-chrome',
  [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    `--remote-debugging-port=${BP}`,
    `--window-size=${W},${H}`,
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
  width: W,
  height: H,
  deviceScaleFactor: 1,
  mobile: false,
});
// THE POINTER IS A FACT ABOUT THE SCREEN, NOT ABOUT THE WIDTH. A pharmacy counter is a touch
// surface at 1440 as much as at 390, so --pointer coarse emulates a finger and the sweep applies
// the 44 floor there too; the default stays the pointer's own floor so the two runs can be compared.
if (opt('pointer', 'fine') === 'coarse') {
  await send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 });
  await send('Emulation.setEmulatedMedia', {
    features: [
      { name: 'pointer', value: 'coarse' },
      { name: 'any-pointer', value: 'coarse' },
    ],
  });
}
for (const d of ['127.0.0.1', 'localhost'])
  for (const [n, v] of [
    ['pharmaos_access', token],
    ['pharmaos_csrf', csrf],
    ['pharmaos_theme', opt('theme', 'light')],
  ])
    if (v) await send('Network.setCookie', { name: n, value: v, domain: d, path: '/' });
await send('Page.navigate', { url: `http://127.0.0.1:${port}/pos` });
await sleep(7000);
await ev(
  `(async()=>{try{localStorage.clear();sessionStorage.clear();}catch(e){}location.reload();return 1})()`,
  true,
);
await sleep(8000);

const scan = async (code) => {
  await ev(
    `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const scan=document.querySelector('[data-pos-scan]');if(!scan)return 'no-scan';scan.focus();
Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set.call(scan,'${code}');scan.dispatchEvent(new Event('input',{bubbles:true}));await s(400);
scan.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));await s(3200);return 'ok'})()`,
    true,
  );
};
if (scenario === 'cart') {
  await scan('6224000000017');
  await scan('6224000000924');
  await ev(
    `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const all=[...document.querySelectorAll('[data-pos-qty]')].filter(e=>e.offsetParent!==null);const inp=all[all.length-1];if(!inp)return 0;inp.focus();
Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set.call(inp,'40');inp.dispatchEvent(new Event('input',{bubbles:true}));await s(2500);return 1})()`,
    true,
  );
}
if (has('sheet')) {
  await ev(
    `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const b=document.querySelector('[data-pos-alternatives-open]');if(b){b.click();await s(1600);}return 1})()`,
    true,
  );
}

// The sweep, installed once so the self-test runs exactly the code the pass runs.
await ev(`(()=>{
 const SEL=${JSON.stringify(PREDICATE)};
 const words=(e)=>(e.getAttribute('aria-label')||e.textContent||'').trim().replace(/\\s+/g,' ').slice(0,30);
 const cls=(e)=>(e.className||'').toString().split(/\\s+/).filter(Boolean).slice(0,2).join('.');
 const ident=(e)=>{const tag=e.tagName.toLowerCase();
  const hooks=[...e.attributes].filter(a=>/^data-(pos|tab|ereceipt)-/.test(a.name)).map(a=>'['+a.name+']').join('');
  const id=e.id?'#'+e.id:'';
  const c=cls(e)?'.'+cls(e):'';
  const w=words(e);
  return tag+hooks+id+c+(w?' «'+w+'»':'');};
 const inShell=(e)=>!!(e.closest('[data-tab-chip]')||e.matches('[data-tab],[data-tab-close],[data-tab-new]'));
 window.__sweep=function(){
  const vw=window.innerWidth;
  const floor=(vw<640||${COARSE})?44:32;   // below sm, or a coarse pointer anywhere: 44.
  const preferred=44;              // 44 preferred for anything hit repeatedly, at any width.
  const seen=new Set(); const rows=[];
  for(const e of document.querySelectorAll(SEL)){
   if(seen.has(e))continue; seen.add(e);
   const cs=getComputedStyle(e);
   if(cs.display==='none'||cs.visibility==='hidden')continue;
   if(e.offsetParent===null && cs.position!=='fixed')continue;   // not painted
   if(e.tagName==='INPUT'&&e.type==='hidden')continue;
   const r=e.getBoundingClientRect(); if(r.width===0&&r.height===0)continue;
   const w=Math.round(r.width), h=Math.round(r.height);
   rows.push({name:ident(e),tag:e.tagName.toLowerCase(),w,h,shell:inShell(e),
     below:(w<floor||h<floor), under44:(w<preferred||h<preferred)});
  }
  const page=rows.filter(r=>!r.shell), shell=rows.filter(r=>r.shell);
  return {vw,floor,preferred,pageCounted:page.length,shellCounted:shell.length,
   pageBelow:page.filter(r=>r.below), pageUnder44:page.filter(r=>r.under44&&!r.below),
   shellBelow:shell.filter(r=>r.below)};};
 return 1;})()`);

const result = await ev('window.__sweep()');
// Named boxes for the controls this pass touched, so the report can carry numbers
// instead of the class list. Absent means the notice is not rendered in this state.
const named =
  await ev(`(()=>{const b=(sel)=>{const e=document.querySelector(sel);if(!e)return null;const r=e.getBoundingClientRect();return {w:Math.round(r.width),h:Math.round(r.height),shown:e.offsetParent!==null};};
 return {noticeAction:b('[data-ereceipt-setup-action]'), noticeDismiss:b('[data-ereceipt-setup-dismiss]'), alternativesChip:b('[data-pos-alternatives-open]'), lineRemove:b('[data-pos-line-remove]'), qtyField:b('[data-pos-qty]'), stepperGroup:(()=>{const i=document.querySelector('[data-pos-qty]');if(!i||!i.parentElement)return null;const r=i.parentElement.getBoundingClientRect();return {w:Math.round(r.width),h:Math.round(r.height)};})()};})()`);
const sheet =
  await ev(`(()=>{const p=document.querySelector('[data-pos-alternatives]')||document.querySelector('[role=dialog]');const a=document.activeElement;
 return {dialog:!!document.querySelector('[role=dialog]'), panel:p?{pos:getComputedStyle(p).position,x:Math.round(p.getBoundingClientRect().left),w:Math.round(p.getBoundingClientRect().width)}:null,
  focusInsidePanel:!!(p&&a&&p.contains(a)), active:a?a.tagName:null};})()`);

// SELF-TEST: the sweep must catch a planted 20px button and must ignore a heading.
const selftest = await ev(`(()=>{
 const b=document.createElement('button');b.id='sweep-plant';b.textContent='مزروع';b.style.cssText='width:20px;height:20px;position:fixed;left:2px;top:2px;z-index:9999';document.body.appendChild(b);
 const h=document.createElement('h2');h.id='sweep-heading';h.textContent='نقطة البيع';h.style.cssText='width:220px;height:19px;position:fixed;left:2px;top:40px;z-index:9999';document.body.appendChild(h);
 const r=window.__sweep();
 const caught=r.pageBelow.concat(r.pageUnder44).find(x=>x.name.includes('#sweep-plant'))||null;
 const heading=[...r.pageBelow,...r.pageUnder44].find(x=>x.name.includes('#sweep-heading'))||null;
 b.remove();h.remove();
 return {caught:!!caught, caughtName:caught?caught.name:null, caughtBox:caught?caught.w+'x'+caught.h:null, headingCounted:!!heading};})()`);

const out = {
  width: W,
  height: H,
  scenario,
  sheet: has('sheet'),
  ...result,
  named,
  panel: sheet,
  selftest,
};
console.log(JSON.stringify(out, null, 1));

const ok = selftest.caught && !selftest.headingCounted && result.pageBelow.length === 0;
if (!selftest.caught)
  console.error(
    'SWEEP_FAIL: a planted 20x20 button was not caught - the sweep cannot see what it is meant to catch',
  );
if (selftest.headingCounted)
  console.error('SWEEP_FAIL: a heading-sized non-control was counted as a target');
if (result.pageBelow.length)
  console.error(
    `SWEEP_FAIL: ${result.pageBelow.length} page target(s) under the ${result.floor}px floor at ${W}: ${result.pageBelow.map((r) => r.name + ' ' + r.w + 'x' + r.h).join(' | ')}`,
  );
if (ok)
  console.error(
    `SWEEP_OK ${W}px floor=${result.floor} pageTargets=${result.pageCounted} below=0 under44=${result.pageUnder44.length} shellBelow=${result.shellBelow.length}${has('sheet') ? ' focusInsidePanel=' + sheet.focusInsidePanel : ''}`,
  );
chrome.kill();
process.exit(ok ? 0 : 1);
