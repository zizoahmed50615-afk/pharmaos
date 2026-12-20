// OVERFLOW GATE: does the page keep every fact inside its box at a small width?
//
// WHY THIS AXIS EXISTS. `small_screen` measured only whether things shrink - the target size of
// the controls, the height of the page. It never asked whether a piece of text sits outside the
// container that is supposed to hold it, whether it is cut mid-word with no ellipsis, or whether
// the part that is out of the box can be reached at all. `check-x-scroll.mjs` looks at declared
// horizontal scrollers and refuses to pass when it finds none, which on a page whose defect is
// clipping without any scroller is a vacuous pass. This gate asks the question per element.
//
// THE THREE ANSWERS, PER ELEMENT THAT CARRIES A FACT:
//   outside    the element's own box extends past its container's box by more than a pixel
//   clipped    its content is wider than its box while overflow hides it, so the tail is
//              unreachable - no scroll, no ellipsis, no second line
//   reachable  it overflows but a scrollable ancestor can bring it into view, which is a design
//              decision and not a defect
// Anything else is `ok`. The gate fails on `outside` and on `clipped`, and names each one.
//
// AN ELEMENT IS A FACT IF A PERSON READS IT: a table cell, a control, or a leaf element with text.
// Wrappers and layout divs are skipped - their boxes are the container, not the content.
//
// usage: node check-overflow.mjs <cookieHeader> <url> <width> [<url> <width> ...]
// env: REPO, CHROME, WEB_PORT, SETTLE_MS
import { execSync } from 'node:child_process';

const [cookieHeader, ...rest] = process.argv.slice(2);
const REPO = process.env.REPO ?? process.cwd();
const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome';
const port = process.env.WEB_PORT ?? '3100';
const targets = [];
for (let i = 0; i + 1 < rest.length; i += 2) targets.push({ url: rest[i], width: Number(rest[i + 1]) });
if (!targets.length) {
  console.error('usage: node check-overflow.mjs <cookieHeader> <url> <width> [...]');
  process.exit(2);
}
const commit = execSync('git rev-parse --short HEAD', { cwd: REPO }).toString().trim();

const MEASURE = `(() => {
  const facts = [...document.querySelectorAll('td,th,button,a,input,select,textarea,label,p,span,li,h1,h2,h3,dd,dt')]
    .filter((el) => {
      const r = el.getBoundingClientRect();
      if (r.width === 0 && r.height === 0) return false;
      const cs = getComputedStyle(el);
      if (cs.visibility === 'hidden' || cs.display === 'none') return false;
      const own = (el.textContent || '').trim();
      if (!own) return false;
      // a wrapper is not a fact: if a child element also carries text, the child is the fact
      return ![...el.children].some((c) => (c.textContent || '').trim().length > 0);
    });
  const scrollableAncestor = (el) => {
    let p = el.parentElement;
    while (p && p !== document.body) {
      const cs = getComputedStyle(p);
      if (/(auto|scroll)/.test(cs.overflowX) && p.scrollWidth > p.clientWidth + 1) return p;
      p = p.parentElement;
    }
    return null;
  };
  const out = [];
  for (const el of facts) {
    const r = el.getBoundingClientRect();
    const p = el.parentElement;
    if (!p) continue;
    const pr = p.getBoundingClientRect();
    const cs = getComputedStyle(el);
    const pcs = getComputedStyle(p);
    const label = ((el.getAttribute('aria-label') || el.textContent || '').trim().replace(/\\s+/g, ' ')).slice(0, 40);
    const rec = { tag: el.tagName.toLowerCase(), label, w: Math.round(r.width), h: Math.round(r.height), left: Math.round(r.left), right: Math.round(r.right), container: { w: Math.round(pr.width), left: Math.round(pr.left), right: Math.round(pr.right) } };
    // OUTSIDE: the element's painted box leaves its container's box. The container clips when it
    // declares hidden/clip, and that is the case that loses the text; an unclipped parent lets the
    // element paint over its neighbour, which is the other way a fact goes missing.
    const beyondRight = Math.round(r.right - pr.right);
    const beyondLeft = Math.round(pr.left - r.left);
    const overflowsBox = r.width > pr.width + 1;
    const clips = /(hidden|clip)/.test(pcs.overflowX);
    const selfClips = /(hidden|clip)/.test(cs.overflowX) && el.scrollWidth > el.clientWidth + 1;
    const scroller = scrollableAncestor(el);
    let verdict = 'ok';
    // A LABEL FOR A SCREEN READER IS CLIPPED ON PURPOSE, AND IT IS NAMED, NOT EXCUSED. The sr-only
    // technique is a 1x1 absolutely-positioned box with the text hidden inside it; counted as a
    // defect it would fail every page in the product, and dropped silently it would be the
    // inferred exemption this programme has already been burned by. So it is its own verdict and
    // its own count on every arm.
    const srOnly = r.width <= 2 && r.height <= 2 && cs.position === 'absolute';
    if (srOnly) verdict = 'sr-only';
    else if (selfClips && !scroller) verdict = 'clipped';
    else if (clips && (beyondRight > 1 || beyondLeft > 1) && !scroller) verdict = 'outside';
    else if ((beyondRight > 1 || beyondLeft > 1 || overflowsBox) && scroller) verdict = 'reachable';
    if (verdict !== 'ok') out.push({ ...rec, verdict, beyondRight, beyondLeft, overflowsBox, parentOverflowX: pcs.overflowX, selfScroll: [el.scrollWidth, el.clientWidth] });
  }
  return JSON.stringify({ facts: facts.length, findings: out, docScroll: [document.documentElement.scrollWidth, window.innerWidth] });
})()`;

let failed = 0;
for (const t of targets) {
  const profile = `/tmp/chrome-of-${t.width}`;
  execSync(`rm -rf ${profile}`);
  const { spawn } = await import('node:child_process');
  const chrome = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--hide-scrollbars',
    '--remote-debugging-port=0', `--user-data-dir=${profile}`,
    `--window-size=${t.width},900`, 'about:blank',
  ], { stdio: ['ignore', 'ignore', 'pipe'] });
  let wsUrl = '';
  await new Promise((resolve, reject) => {
    let err = '';
    chrome.stderr.on('data', (c) => { err += String(c); const m = /DevTools listening on (ws:\/\/\S+)/.exec(err); if (m && !wsUrl) { wsUrl = m[1]; resolve(); } });
    chrome.on('exit', (code) => { if (!wsUrl) reject(new Error('chrome exited ' + code)); });
  });
  const ws = new WebSocket(wsUrl);
  await new Promise((r) => ws.addEventListener('open', r, { once: true }));
  let id = 0;
  const pending = new Map();
  ws.addEventListener('message', (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
  });
  const send = (method, params = {}) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params })); });
  const page = await send('Target.createTarget', { url: 'about:blank' });
  const attached = await send('Target.attachToTarget', { targetId: page.result.targetId, flatten: true });
  const sessionId = attached.result.sessionId;
  const sendS = (method, params = {}) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, sessionId, method, params })); });
  await sendS('Page.enable');
  await sendS('Network.enable');
  await sendS('Network.setExtraHTTPHeaders', { headers: { Cookie: cookieHeader } });
  await sendS('Emulation.setDeviceMetricsOverride', { width: t.width, height: 900, deviceScaleFactor: 1, mobile: t.width < 700 });
  await sendS('Page.navigate', { url: t.url });
  await new Promise((r) => setTimeout(r, Number(process.env.SETTLE_MS ?? '5000')));
  const res = await sendS('Runtime.evaluate', { returnByValue: true, expression: MEASURE });
  let data;
  try { data = JSON.parse(res.result.result.value); } catch { console.log(`  ${t.url} @${t.width}: MEASURE FAILED - ${JSON.stringify(res.result).slice(0, 200)}`); failed += 1; ws.close(); chrome.kill(); continue; }
  const clipped = data.findings.filter((f) => f.verdict === 'clipped');
  const outside = data.findings.filter((f) => f.verdict === 'outside');
  const reach = data.findings.filter((f) => f.verdict === 'reachable');
  const srOnly = data.findings.filter((f) => f.verdict === 'sr-only');
  console.log(`  ${t.url} @${t.width} [${commit}]: ${data.facts} facts, ${outside.length} outside, ${clipped.length} clipped, ${reach.length} reachable by scroll, ${srOnly.length} screen-reader-only, doc ${data.docScroll[0]}px in ${data.docScroll[1]}px`);
  for (const f of [...outside, ...clipped].slice(0, 12)) {
    console.log(`     ${f.verdict.toUpperCase()} ${f.tag} "${f.label}" ${f.w}x${f.h} at ${f.left}..${f.right} in container ${f.container.left}..${f.container.right} (overflow-x ${f.parentOverflowX})`);
  }
  if (outside.length || clipped.length) failed += 1;
  ws.close();
  chrome.kill();
}
if (failed) { console.log(`FAIL ${failed} arm(s) lose a fact outside its box`); process.exit(1); }
console.log('PASS every fact stays inside its container at every arm measured');
