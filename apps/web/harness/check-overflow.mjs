// OVERFLOW GATE: does the page keep every fact inside its box, and can a person reach the last one?
//
// WHY THIS AXIS EXISTS. `small_screen` measured only whether things shrink. It never asked whether
// a piece of text sits outside the container that holds it, whether it is cut with no way to reach
// the rest, or whether the list ends before its last row does. The last one is the case a cashier
// actually hits: the bottom of a long list.
//
// THE VERDICTS, PER ELEMENT THAT CARRIES A FACT:
//   ok         inside its container, inside the document
//   sr-only    a 1x1 absolutely-positioned screen-reader label: clipped on purpose, counted, named
//   reachable  overflows its box or the document, and a scrollable ancestor can bring it into view
//   outside    its box leaves its container's box, and nothing can scroll to it
//   clipped    its content is wider than its box while overflow hides it, with no scroll and no
//              ellipsis, so the tail is unreachable
//   past-doc   it ends after the document does, and no scrollable ancestor reaches it
// The gate fails on outside, clipped and past-doc.
//
// AND IT TESTS THE BOTTOM OF THE LIST BY GOING THERE. A document height and a last row's bottom are
// two numbers; whether the last row becomes visible is one fact. So the gate scrolls the list's own
// scroller (or the document, when there is none) to its end, waits for the paint, and measures the
// last row again inside the viewport. That is the check whose absence let 111px of the last card go
// missing at 390 and 1,671px at 320 while every element read ok against its own container.
//
// usage: node check-overflow.mjs <cookieHeader> <url> <width> [<url> <width> ...]
// env: REPO, CHROME, WEB_PORT, SETTLE_MS
import { execSync } from 'node:child_process';

const [cookieHeader, ...rest] = process.argv.slice(2);
const REPO = process.env.REPO ?? process.cwd();
const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome';
const targets = [];
for (let i = 0; i + 1 < rest.length; i += 2)
  targets.push({ url: rest[i], width: Number(rest[i + 1]) });
const PLANT_ONLY = rest.includes('--plant');
if (!targets.length && !PLANT_ONLY) {
  console.error('usage: node check-overflow.mjs <cookieHeader> <url> <width> [...] | --plant');
  process.exit(2);
}
let commit;
try {
  commit = execSync('git rev-parse --short HEAD', { cwd: REPO }).toString().trim();
} catch (error) {
  // NOT RUN: without a commit there is no provenance for a row, and a row nobody can
  // attribute is a number without a tree. The check abstains rather than reporting a
  // measurement it cannot name.
  console.error(`NOT RUN: git rev-parse failed in ${REPO}: ${error.message}`);
  process.exit(2);
}
// THE PLANT: A GATE THAT HAS ONLY EVER SAID PASS CANNOT BE TOLD FROM A BROKEN ONE.
// Two rows, one the scroller can reach and one it cannot. The reachable one must NOT be charged -
// a gate that calls a row it can scroll to a fault gets routed around by the next person, and then
// the check is worse than absent. The unreachable one MUST be charged, or the gate is blind to the
// case it exists for. `--plant` runs both and exits 2 if either classification is wrong.
function plantHtml() {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<style>body{margin:0;font:16px sans-serif}#sc{height:200px;overflow-y:auto;border:1px solid #ccc}
#box{width:120px;height:40px;overflow:hidden;border:1px solid #ccc}p{margin:0}</style></head><body>
<div id="sc">${'<div style="height:40px">filler</div>'.repeat(40)}<p id="reach" style="height:40px">REACHABLE ROW</p></div>
<div id="box"><p id="hide" style="white-space:nowrap">UNREACHABLE ROW THAT CANNOT WRAP AND CANNOT BE SCROLLED TO</p></div>
</body></html>`;
}

async function runPlant() {
  const profile = '/tmp/chrome-of-plant';
  execSync(`rm -rf ${profile}`);
  const { spawn } = await import('node:child_process');
  const chrome = spawn(
    CHROME,
    [
      '--headless=new',
      '--disable-gpu',
      '--no-sandbox',
      '--hide-scrollbars',
      '--remote-debugging-port=0',
      `--user-data-dir=${profile}`,
      '--window-size=390,800',
      'about:blank',
    ],
    { stdio: ['ignore', 'ignore', 'pipe'] },
  );
  let wsUrl = '';
  await new Promise((resolve, reject) => {
    let err = '';
    chrome.stderr.on('data', (c) => {
      err += String(c);
      const m = /DevTools listening on (ws:\/\/\S+)/.exec(err);
      if (m && !wsUrl) {
        wsUrl = m[1];
        resolve();
      }
    });
    chrome.on('exit', (code) => {
      if (!wsUrl) reject(new Error('chrome exited ' + code));
    });
  });
  const ws = new WebSocket(wsUrl);
  await new Promise((r) => ws.addEventListener('open', r, { once: true }));
  let id = 0;
  const pending = new Map();
  ws.addEventListener('message', (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) {
      pending.get(m.id)(m);
      pending.delete(m.id);
    }
  });
  const send = (method, params = {}, sessionId) =>
    new Promise((res) => {
      const i = ++id;
      pending.set(i, res);
      ws.send(JSON.stringify({ id: i, sessionId, method, params }));
    });
  const page = await send('Target.createTarget', { url: 'about:blank' });
  const attached = await send('Target.attachToTarget', {
    targetId: page.result.targetId,
    flatten: true,
  });
  const sid = attached.result.sessionId;
  const sendS = (m, p = {}) => send(m, p, sid);
  await sendS('Page.enable');
  await sendS('Emulation.setDeviceMetricsOverride', {
    width: 390,
    height: 800,
    deviceScaleFactor: 1,
    mobile: true,
  });
  await sendS('Page.navigate', {
    url: 'data:text/html;charset=utf-8,' + encodeURIComponent(plantHtml()),
  });
  await new Promise((r) => setTimeout(r, 1200));
  const res = await sendS('Runtime.evaluate', {
    returnByValue: true,
    awaitPromise: true,
    expression: MEASURE,
  });
  let data;
  try {
    data = JSON.parse(res.result.result.value);
  } catch {
    console.log('PLANT: measure failed - ' + JSON.stringify(res.result).slice(0, 200));
    ws.close();
    chrome.kill();
    return 2;
  }
  ws.close();
  chrome.kill();
  const bad = data.findings.filter((f) => ['outside', 'clipped', 'past-doc'].includes(f.verdict));
  const chargedReachable = bad.some((f) => f.id === 'reach');
  const chargedUnreachable = bad.some((f) => f.id === 'hide');
  const reachVerdict = (data.findings.find((f) => f.id === 'reach') || {}).verdict || 'ok';
  const hideVerdict = (data.findings.find((f) => f.id === 'hide') || {}).verdict || 'ok';
  const reachRec = data.findings.find((f) => f.id === 'reach');
  if (reachRec) console.log('  plant detail: ' + JSON.stringify(reachRec));
  console.log(
    `  plant @390: reachable row -> ${reachVerdict} (must not be charged); unreachable row -> ${hideVerdict} (must be charged)`,
  );
  if (chargedReachable) {
    console.log('PLANT FAIL the gate charged a row its own scroller can reach');
    return 2;
  }
  if (!chargedUnreachable) {
    console.log('PLANT FAIL the gate did not charge a row it cannot reach');
    return 2;
  }
  console.log('PLANT PASS both arms classify correctly');
  return 0;
}

const MEASURE = `(async () => {
  const scrollableAncestor = (el, axis) => {
    let p = el.parentElement;
    while (p && p !== document.documentElement) {
      const cs = getComputedStyle(p);
      const ov = axis === 'x' ? cs.overflowX : cs.overflowY;
      const over = axis === 'x' ? p.scrollWidth > p.clientWidth + 1 : p.scrollHeight > p.clientHeight + 1;
      if (/(auto|scroll)/.test(ov) && over) return p;
      p = p.parentElement;
    }
    return null;
  };
  const facts = [...document.querySelectorAll('td,th,button,a,input,select,textarea,label,p,span,li,h1,h2,h3,dd,dt')]
    .filter((el) => {
      const r = el.getBoundingClientRect();
      if (r.width === 0 && r.height === 0) return false;
      const cs = getComputedStyle(el);
      if (cs.visibility === 'hidden' || cs.display === 'none') return false;
      if (!(el.textContent || '').trim()) return false;
      return ![...el.children].some((c) => (c.textContent || '').trim().length > 0);
    });
  const docH = document.documentElement.scrollHeight;
  const docW = document.documentElement.scrollWidth;
  const out = [];
  for (const el of facts) {
    const r = el.getBoundingClientRect();
    const p = el.parentElement;
    if (!p) continue;
    const pr = p.getBoundingClientRect();
    const cs = getComputedStyle(el);
    const pcs = getComputedStyle(p);
    const label = ((el.getAttribute('aria-label') || el.textContent || '').trim().replace(/\\s+/g, ' ')).slice(0, 40);
    const rec = { id: el.id || null, tag: el.tagName.toLowerCase(), label, w: Math.round(r.width), h: Math.round(r.height), left: Math.round(r.left), right: Math.round(r.right), bottom: Math.round(r.bottom + window.scrollY), container: { left: Math.round(pr.left), right: Math.round(pr.right) } };
    const beyondRight = Math.round(r.right - pr.right);
    const beyondLeft = Math.round(pr.left - r.left);
    const clips = /(hidden|clip)/.test(pcs.overflowX);
    const selfClips = /(hidden|clip)/.test(cs.overflowX) && el.scrollWidth > el.clientWidth + 1;
    const scrollX = scrollableAncestor(el, 'x');
    const scrollY = scrollableAncestor(el, 'y');
    const srOnly = r.width <= 2 && r.height <= 2 && cs.position === 'absolute';
    let verdict = 'ok';
    if (srOnly) verdict = 'sr-only';
    else if (selfClips && !scrollX) verdict = 'clipped';
    // CONTENT WIDER THAN ITS OWN BOX, INSIDE A PARENT THAT CLIPS IT, IS CLIPPED - even when the
    // element's box itself fits. A nowrap cell in a 120px overflow:hidden wrapper has a rect the
    // width of the wrapper and a scrollWidth three times that; judging the box alone calls it ok and
    // the tail of the sentence is gone. That is the case this gate exists for.
    else if (clips && (el.scrollWidth > el.clientWidth + 1) && !scrollX) verdict = 'clipped';
    else if (clips && (beyondRight > 1 || beyondLeft > 1)) verdict = scrollX ? 'reachable' : 'outside';
    else if (rec.bottom > docH + 1) verdict = scrollY ? 'reachable' : 'past-doc';
    if (verdict !== 'ok') out.push({ ...rec, verdict, beyondRight, beyondLeft, parentOverflowX: pcs.overflowX, scrollX: !!scrollX, scrollY: !!scrollY });
  }
  // THE BOTTOM OF THE LIST, TESTED BY GOING THERE.
  const rows = [...document.querySelectorAll('tbody tr')];
  const lastRow = rows.length ? rows[rows.length - 1] : [...document.querySelectorAll('main li, main article, [data-row]')].pop() ?? null;
  let bottom = null;
  if (lastRow) {
    const before = lastRow.getBoundingClientRect();
    const sc = scrollableAncestor(lastRow, 'y');
    if (sc) sc.scrollTop = sc.scrollHeight;
    else window.scrollTo(0, document.documentElement.scrollHeight);
    await new Promise((r) => setTimeout(r, 350));
    const after = lastRow.getBoundingClientRect();
    bottom = {
      rowBottomBefore: Math.round(before.bottom + window.scrollY),
      docH,
      pastBy: Math.round(before.bottom + window.scrollY) - docH,
      scroller: sc ? { tag: sc.tagName.toLowerCase(), clientH: sc.clientHeight, scrollH: sc.scrollHeight, overflowY: getComputedStyle(sc).overflowY } : null,
      afterScroll: { top: Math.round(after.top), bottom: Math.round(after.bottom), viewportH: window.innerHeight },
      visibleAfterScroll: after.bottom <= window.innerHeight + 1 && after.bottom > 0,
    };
  }
  return JSON.stringify({ facts: facts.length, findings: out, bottom, doc: { w: docW, viewportW: window.innerWidth, h: docH } });
})()`;

let failed = 0;
if (PLANT_ONLY) {
  // The plant is defined above the measurement so a reader meets the assertion before the tool.
  process.exit(await runPlant());
}
for (const t of targets) {
  const profile = `/tmp/chrome-of-${t.width}`;
  execSync(`rm -rf ${profile}`);
  const { spawn } = await import('node:child_process');
  const chrome = spawn(
    CHROME,
    [
      '--headless=new',
      '--disable-gpu',
      '--no-sandbox',
      '--hide-scrollbars',
      '--remote-debugging-port=0',
      `--user-data-dir=${profile}`,
      `--window-size=${t.width},900`,
      'about:blank',
    ],
    { stdio: ['ignore', 'ignore', 'pipe'] },
  );
  let wsUrl = '';
  await new Promise((resolve, reject) => {
    let err = '';
    chrome.stderr.on('data', (c) => {
      err += String(c);
      const m = /DevTools listening on (ws:\/\/\S+)/.exec(err);
      if (m && !wsUrl) {
        wsUrl = m[1];
        resolve();
      }
    });
    chrome.on('exit', (code) => {
      if (!wsUrl) reject(new Error('chrome exited ' + code));
    });
  });
  const ws = new WebSocket(wsUrl);
  await new Promise((r) => ws.addEventListener('open', r, { once: true }));
  let id = 0;
  const pending = new Map();
  ws.addEventListener('message', (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) {
      pending.get(m.id)(m);
      pending.delete(m.id);
    }
  });
  const send = (method, params = {}, sessionId) =>
    new Promise((res) => {
      const i = ++id;
      pending.set(i, res);
      ws.send(JSON.stringify({ id: i, sessionId, method, params }));
    });
  const page = await send('Target.createTarget', { url: 'about:blank' });
  const attached = await send('Target.attachToTarget', {
    targetId: page.result.targetId,
    flatten: true,
  });
  const sid = attached.result.sessionId;
  const sendS = (method, params = {}) => send(method, params, sid);
  await sendS('Page.enable');
  await sendS('Network.enable');
  await sendS('Network.setExtraHTTPHeaders', { headers: { Cookie: cookieHeader } });
  await sendS('Emulation.setDeviceMetricsOverride', {
    width: t.width,
    height: 900,
    deviceScaleFactor: 1,
    mobile: t.width < 700,
  });
  await sendS('Page.navigate', { url: t.url });
  await new Promise((r) => setTimeout(r, Number(process.env.SETTLE_MS ?? '5000')));
  // A THEME IS A STATE, NOT A DECORATION: the same box can pass in one theme and fail in another if
  // a border, a focus ring or a scrollbar changes the geometry, so the arm is named in the output.
  if (process.env.THEME) {
    await sendS('Runtime.evaluate', {
      returnByValue: true,
      expression: `(() => { try { localStorage.setItem('pharmaos-theme', ${JSON.stringify(process.env.THEME)}); } catch (e) {} document.documentElement.setAttribute('data-theme', ${JSON.stringify(process.env.THEME)}); document.documentElement.classList.toggle('dark', ${JSON.stringify(process.env.THEME)} === 'dark'); return document.documentElement.getAttribute('data-theme'); })()`,
    });
    await new Promise((r) => setTimeout(r, 700));
  }
  const res = await sendS('Runtime.evaluate', {
    returnByValue: true,
    awaitPromise: true,
    expression: MEASURE,
  });
  let data;
  try {
    data = JSON.parse(res.result.result.value);
  } catch {
    console.log(
      `  ${t.url} @${t.width}: MEASURE FAILED - ${JSON.stringify(res.result).slice(0, 240)}`,
    );
    failed += 1;
    ws.close();
    chrome.kill();
    continue;
  }
  const by = (v) => data.findings.filter((f) => f.verdict === v);
  const bad = [...by('outside'), ...by('clipped'), ...by('past-doc')];
  const themeLabel = process.env.THEME ? ' ' + process.env.THEME : '';
  console.log(
    `  ${t.url} @${t.width}${themeLabel} [${commit}]: ${data.facts} facts - ${bad.length} lost (${by('outside').length} outside, ${by('clipped').length} clipped, ${by('past-doc').length} past-doc), ${by('reachable').length} reachable by scroll, ${by('sr-only').length} screen-reader-only; doc ${data.doc.w}x${data.doc.h} in ${data.doc.viewportW}px`,
  );
  if (data.bottom) {
    const b = data.bottom;
    console.log(
      `     last row ends ${b.rowBottomBefore}px, document ${b.docH}px (${b.pastBy > 0 ? '+' + b.pastBy + 'px past' : 'inside'}), scroller ${b.scroller ? b.scroller.tag + ' ' + b.scroller.clientH + '/' + b.scroller.scrollH + ' ' + b.scroller.overflowY : 'none'}, after scrolling to the end the row is ${b.visibleAfterScroll ? 'VISIBLE' : 'NOT VISIBLE'} (top ${b.afterScroll.top}, bottom ${b.afterScroll.bottom} in ${b.afterScroll.viewportH}px)`,
    );
  }
  for (const f of bad.slice(0, 10))
    console.log(
      `     ${f.verdict.toUpperCase()} ${f.tag} "${f.label}" ${f.w}x${f.h} at ${f.left}..${f.right}, ends ${f.bottom}px`,
    );
  if (bad.length || (data.bottom && !data.bottom.visibleAfterScroll)) failed += 1;
  ws.close();
  chrome.kill();
}
if (failed) {
  console.log(`FAIL ${failed} arm(s) lose a fact`);
  process.exit(1);
}
console.log(
  'PASS every fact stays inside its box, and the last row is visible at the bottom of the scroll',
);
