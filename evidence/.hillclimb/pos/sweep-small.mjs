/**
 * The small-screen sweep for the POS page, at one width (default 390).
 *
 * Judge C scored small_screen 5 and A/B 6, and nobody is above 6. The named instances
 * are not the gap; the class of fault is. This enumerates the class at a narrow width:
 *
 *   OVERFLOW   a text run painted past its container's edge, or clipped by it
 *              (scrollWidth > clientWidth under overflow:hidden) - the case where a
 *              name is truncated to nothing and nobody notices on a desktop frame.
 *   BRACKET    a parenthesised or bracketed run that wraps, so the reader meets half a
 *              quantity on one line and the unit on the next. Detected with a Range over
 *              the run: more than one line top inside the brackets means it wrapped.
 *   SCROLLBAR  a native scrollbar track drawn inside the cart list. The list scrolls,
 *              but the product's own scroll affordance is not the OS one.
 *
 * Every finding names the element and prints the words, so a count is never the answer.
 * Exit non-zero when anything is found.
 *
 *   node .hillclimb/pos/sweep-small.mjs --width 390 --height 844 --token "$TOK" --csrf "$CSRF"
 */
import { spawn } from 'node:child_process';

const argv = process.argv.slice(2);
const opt = (n, d) => {
  const i = argv.indexOf(`--${n}`);
  return i === -1 ? d : argv[i + 1];
};
const token = opt('token', ''),
  csrf = opt('csrf', ''),
  port = opt('port', '3100');
const W = Number(opt('width', '390')),
  H = Number(opt('height', '844'));
// THE LEGAL NOTICE IS A DECLARED STATE, NOT AN EMERGENT ONE. Round 6 shipped with the
// e-invoice notice absent from all eighteen frames and nobody noticed, because nothing
// measured its absence. The capture now declares which readiness state it seeded, and the
// sweep fails when the page disagrees - `--expect-notice present` on a not-ready branch,
// `absent` on a ready one.
const expectNotice = opt('expect-notice', 'absent');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const BP = 9800 + Math.floor(Math.random() * 600);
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
await scan('6224000000017');
await scan('6224000000924');
await ev(
  `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const all=[...document.querySelectorAll('[data-pos-qty]')].filter(e=>e.offsetParent!==null);const inp=all[all.length-1];if(!inp)return 0;inp.focus();
Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set.call(inp,'40');inp.dispatchEvent(new Event('input',{bubbles:true}));await s(2500);return 1})()`,
  true,
);

await ev(`(()=>{ window.__sweep=function(){
 const out={overflow:[],bracket:[],scrollbar:[]};
 const words=(s)=>(s||'').replace(/\\s+/g,' ').trim().slice(0,40);
 const ident=(e)=>{const hooks=[...e.attributes].filter(a=>/^data-pos-/.test(a.name)).map(a=>'['+a.name+']').join('');
   return e.tagName.toLowerCase()+hooks+(e.className?'.'+(e.className||'').toString().split(/\\s+/).slice(0,2).join('.'):'');};
 const skip=(e)=>!!(e.closest('[data-tab-chip]')||e.closest('header')||e.closest('nav'));
 // OVERFLOW: a text run wider than the box that holds it, or clipped by it.
 const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
 while(walker.nextNode()){
  const n=walker.currentNode; const txt=(n.nodeValue||'').trim(); if(!txt)continue;
  const p=n.parentElement; if(!p||skip(p))continue;
  const cs=getComputedStyle(p); if(cs.display==='none'||cs.visibility==='hidden')continue;
  // A screen-reader-only node is 1px and clipped on purpose; it is not overflow.
  if((cs.clipPath&&cs.clipPath!=='none')||(cs.position==='absolute'&&parseFloat(cs.width)<=1))continue;
  const rng=document.createRange(); rng.selectNodeContents(n); const r=rng.getBoundingClientRect();
  if(r.width===0&&r.height===0)continue;
  const pr=p.getBoundingClientRect();
  const clipped = (cs.overflowX==='hidden'||cs.overflow==='hidden') && p.scrollWidth>p.clientWidth+1;
  const spills = r.right>pr.right+1.5 || r.left<pr.left-1.5 || r.right>window.innerWidth+1;
  if(clipped||spills) out.overflow.push({el:ident(p),text:words(txt),spill:Math.round(Math.max(r.right-pr.right,pr.left-r.left,0)),clipped,box:Math.round(pr.width)+'x'+Math.round(pr.height)});
 }
 // BRACKET: a bracketed run that wraps inside itself.
 for(const p of document.querySelectorAll('p,span,div,li,td,th,small,b,strong')){
  if(skip(p))continue; const txt=(p.textContent||''); if(!/[()\\[\\]\\u060C]/.test(txt))continue;
  if(p.children.length>0)continue;
  const n=p.firstChild; if(!n||n.nodeType!==3)continue;
  const s=n.nodeValue||'';
  for(const m of s.matchAll(/\\(([^)]{1,40})\\)|\\[([^\\]]{1,40})\\]/g)){
   const a=m.index+1, b=m.index+m[0].length-1;
   const rng=document.createRange(); rng.setStart(n,a); rng.setEnd(n,b);
   const rects=[...rng.getClientRects()].filter(r=>r.width>0);
   const tops=new Set(rects.map(r=>Math.round(r.top)));
   if(tops.size>1) out.bracket.push({el:ident(p),run:words(m[0]),lines:tops.size,text:words(s)});
  }
 }
 // SCROLLBAR: an OS track drawn inside the cart list.
 for(const e of document.querySelectorAll('*')){
  if(skip(e))continue; const cs=getComputedStyle(e);
  if(!/(auto|scroll)/.test(cs.overflowY)&&!/(auto|scroll)/.test(cs.overflow))continue;
  if(e.scrollHeight<=e.clientHeight+1)continue;
  const track=Math.round(e.offsetWidth-e.clientWidth-parseFloat(cs.borderLeftWidth||0)-parseFloat(cs.borderRightWidth||0));
  // THE APP SHELL'S <main> IS THE SCROLLER, not a list inside this page. Hiding its track
  // from here would fix one of six pages and leave five; it is reported with its owner
  // named and it does not fail the page gate.
  const shell = e.tagName==='MAIN';
  if(track>0) out.scrollbar.push({el:ident(e),track,shell,box:Math.round(e.getBoundingClientRect().width)+'x'+Math.round(e.getBoundingClientRect().height)});
 }
 // TRUNCATION IS NOT OVERFLOW. A line-clamped node hides its text without ever making
 // scrollWidth exceed clientWidth: the text is clipped and replaced, not overflowed. So this
 // compares the node's own scrollHeight against its clientHeight and its rendered height
 // against the height its text needs, and reports any node where something is hidden.
 const trunc=[];
 for(const e of document.querySelectorAll('span,p,div,td,th,li')){
  if(skip(e))continue; const cs=getComputedStyle(e);
  if(cs.display==='none'||cs.visibility==='hidden')continue;
  if(e.children.length>0)continue;
  const t=(e.textContent||'').trim(); if(!t)continue;
  // Only a node that HIDES text counts: a clamp or an ellipsis plus hidden overflow plus a
  // scrollHeight the box cannot show. Line-height alone makes scrollHeight larger on healthy
  // nodes, and the first version reported fifteen of those.
  const clamps=(cs.webkitLineClamp&&cs.webkitLineClamp!=='none')||cs.textOverflow==='ellipsis';
  const hides=clamps&&/hidden/.test(cs.overflow+cs.overflowX+cs.overflowY)&&e.scrollHeight>e.clientHeight+1;
  if(hides) trunc.push({el:ident(e),text:words(t),sh:e.scrollHeight,ch:e.clientHeight,clamp:cs.webkitLineClamp||cs.textOverflow});
 }
 out.truncation=trunc;
 // TWO TEXT NODES IN ONE BOX. The unit-price cell drew «1 شريط = 10 قرص» and «30.00 ج.م» on top of
 // each other and no sweep saw it: neither node overflowed, neither was clipped, they simply
 // occupied the same pixels. The first version of this detector walked one level of children and
 // missed the pair, because the two strings sit at different depths. This one compares every
 // text-bearing leaf on the page against every other, which is what the standalone check that
 // caught it does. Overlap is measured on both axes; one axis alone is normal (a label inside a
 // taller row).
 const over=[];
 // A FIXED, OPAQUE BAR IS EXPECTED TO COVER WHAT SCROLLS UNDER IT. Comparing a leaf inside the
 // bar or a dialog with one outside it measures paint order, not a collision, so those pairs are
 // excluded and the bar's own contents are compared with each other only.
 const inOverlay=(e)=>!!(e.closest('[data-pos-bar]')||e.closest('[role=dialog]'));
 const leaves=[...document.querySelectorAll('span,p,div,td,th,li')].filter((e)=>{
  if(skip(e)||e.children.length)return false;
  const t=(e.textContent||'').trim(); if(!t)return false;
  const b=e.getBoundingClientRect(); return b.width>2&&b.height>2;});
 // PER LINE FRAGMENT, NOT PER ELEMENT. A wrapped inline element's bounding box spans both of its
 // lines and therefore overlaps whatever sits beside the last one - «بنادول تجريبي ٥٠٠» over the
 // shelf hint «A3» measured 13x20 and the two never touch on screen. getClientRects() gives one
 // box per line, so a fragment on line two is compared with what is actually on line two.
 const frags=(e)=>[...e.getClientRects()].filter(r=>r.width>2&&r.height>2);
 for(let i=0;i<leaves.length;i++)for(let j=i+1;j<leaves.length;j++){
  if(inOverlay(leaves[i])!==inOverlay(leaves[j]))continue;
  for(const A of frags(leaves[i]))for(const B of frags(leaves[j])){
  const ox=Math.min(A.right,B.right)-Math.max(A.left,B.left);
  const oy=Math.min(A.bottom,B.bottom)-Math.max(A.top,B.top);
  // MORE THAN HALF THE SMALLER BOX ON BOTH AXES. A rect intersection alone is not a collision:
  // a 3xl total's line box overlaps the sentence under it by 5px and the two read perfectly
  // (measured on the 1440 bar, 126x5). Half the smaller box in both directions is drawn on top
  // of itself; anything less is line boxes touching.
  const minW=Math.min(A.width,B.width), minH=Math.min(A.height,B.height);
  if(ox>minW/2&&oy>minH/2)over.push({a:words(leaves[i].textContent),b:words(leaves[j].textContent),ox:Math.round(ox),oy:Math.round(oy),x:Math.round(A.left)});
  }
 }
 out.overlap=over;
 // JUDGE C'S THREE, NAMED. A sweep that finds ten new things and misses the three the
 // judge actually named is the same instrument failure as every other tonight, so these
 // three are printed on every run whether they pass or fail.
 out.named={
  stockChip:(()=>{const e=document.querySelector('[data-pos-shortage-t]')||document.querySelector('[id^=pos-shortage-t-]');if(!e)return {present:false};
    const r=e.getBoundingClientRect();const cell=e.closest('td');const cr=cell?cell.getBoundingClientRect():null;
    return {present:true,text:words(e.textContent),box:Math.round(r.width)+'x'+Math.round(r.height),
      cell:cr?Math.round(cr.width)+'x'+Math.round(cr.height):null,overflowPx:cr?Math.round(r.width-cr.width):null};})(),
  oversellBracket:(()=>{const b=out.bracket.find(x=>x.run.indexOf('(')>=0);return b?{wraps:true,el:b.el,run:b.run,lines:b.lines}:{wraps:false};})(),
  cartScrollbar:(()=>{const s=out.scrollbar[0];return s?{drawn:true,el:s.el,track:s.track}:{drawn:false};})()};
 return out;};
 return 1;})()`);
const res = await ev('window.__sweep()');

const pageScrollbar = res.scrollbar.filter((r) => !r.shell);
// PLANTS. A detector that cannot fire on a defect built to be caught is a detector people learn to
// trust for no reason. Two are planted every run: a pair of spans drawn on top of each other, and a
// two-line clamp holding three lines of text. Both must be reported, and the gate fails if either
// is missed - the same discipline as the targets sweep's planted button and planted heading.
const plant =
  await ev(`(()=>{try{const mk=(css,txt,id)=>{const s=document.createElement('span');s.id=id;s.textContent=txt;s.style.cssText=css;document.body.appendChild(s);return s;};
 const a=mk('position:fixed;left:10px;top:10px;width:120px;height:20px;z-index:99999','مزروع أ','plant-a');
 const b=mk('position:fixed;left:20px;top:14px;width:120px;height:20px;z-index:99999','مزروع ب','plant-b');
 const c=mk('position:fixed;left:10px;top:200px;width:60px;height:16px;overflow:hidden;display:-webkit-box;-webkit-line-clamp:1;-webkit-box-orient:vertical;z-index:99999','سطر أول سطر ثانٍ سطر ثالث','plant-c');
 const r=window.__sweep();
 const hitOver=r.overlap.find(x=>x.a.includes('مزروع')||x.b.includes('مزروع'));
 const hitTrunc=r.truncation.find(x=>x.text.includes('سطر أول'));
 [a,b,c].forEach(e=>e.remove());
 return {overlapCaught:!!hitOver, overlapNamed:hitOver?hitOver.a+' / '+hitOver.b:null, truncationCaught:!!hitTrunc};}catch(e){return {error:String(e&&e.message||e)};}})()`);
console.log('PLANTS ' + JSON.stringify(plant));
// A PINNED BAR CUTS WHAT SCROLLS UNDER IT - that is what scrolling is. The defect is
// content still cut when the scroll is at its END, so the sweep scrolls the cart to the
// bottom first and then measures the last content against the bar's top edge. Judge B
// read the interaction card as sliced; this prints the number either way.
await ev(
  `(()=>{const l=document.querySelector('[data-pos-line-list]')||document.querySelector('main');const sc=document.scrollingElement;if(l)l.scrollTop=l.scrollHeight;if(sc)sc.scrollTop=sc.scrollHeight;return true;})()`,
);
const ddi =
  await ev(`(()=>{const bar=document.querySelector('[data-pos-bar]');const card=document.querySelector('[data-pos-ddi-verdict]');
 if(!bar||!card)return {present:!!card,bar:!!bar};
 const b=bar.getBoundingClientRect(),c=card.getBoundingClientRect();
 return {cardBottom:Math.round(c.bottom),barTop:Math.round(b.top),clearance:Math.round(b.top-c.bottom)};})()`);
console.error('DDI_END_OF_SCROLL ' + JSON.stringify(ddi));
const noticePresent = await ev('!!document.querySelector("[data-ereceipt-setup-notice]")');
console.error(`NOTICE ${W}px present=${noticePresent} expected=${expectNotice}`);
const noticeOk = (expectNotice === 'present') === noticePresent;
const ok =
  noticeOk &&
  plant &&
  plant.overlapCaught &&
  plant.truncationCaught &&
  res.overflow.length === 0 &&
  res.bracket.length === 0 &&
  pageScrollbar.length === 0 &&
  res.truncation.length === 0 &&
  res.overlap.length === 0;
console.error('NAMED ' + JSON.stringify(res.named));
console.log(JSON.stringify({ width: W, ...res }, null, 1));
if (res.scrollbar.length)
  console.error(
    'SHELL_SCROLLBAR ' + res.scrollbar.map((r) => r.el + ' track=' + r.track).join(' | '),
  );
// A GATE WHOSE FAILURE LINE CANNOT NAME WHAT FAILED IS A GATE PEOPLE SKIP. Each detector's rows
// carry different fields, so each gets its own formatter instead of one that prints «undefined».
const fmt = {
  overlap: (r) => '«' + r.a + '» over «' + r.b + '» ' + r.ox + 'x' + r.oy + ' at x=' + r.x,
  truncation: (r) => r.el + ' «' + r.text + '» ' + r.sh + '>' + r.ch + ' clamp=' + r.clamp,
  bracket: (r) => r.el + ' «' + r.run + '» lines=' + r.lines + ' in «' + r.text + '»',
  scrollbar: (r) => r.el + ' track=' + r.track,
  overflow: (r) => r.el + ' «' + r.text + '» spill=' + r.spill + (r.clipped ? ' clipped' : ''),
};
for (const k of ['overflow', 'bracket', 'truncation', 'overlap'])
  if (res[k] && res[k].length)
    console.error(`SMALL_FAIL ${k} ${res[k].length}: ` + res[k].map(fmt[k]).join(' | '));
if (!noticeOk) console.error(`SMALL_FAIL notice present=${noticePresent} expected=${expectNotice}`);
if (ok)
  console.error(
    `SMALL_OK ${W}px overflow=0 bracket=0 truncation=0 overlap=0 pageScrollbar=0 notice=${noticePresent}`,
  );
chrome.kill();
process.exit(ok ? 0 : 1);
