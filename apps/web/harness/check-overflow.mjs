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
// WHAT IT DOES NOT JUDGE, AND SAYS SO. A fact inside a CLOSED <details> is off screen until someone
// opens it, so the gate does not charge the page for it - but a choice nobody can see is a claim
// nobody can check. Every run prints the number, per page and width, and harness/overflow-excluded.
// baseline.json records how many each arm may skip: an arm that starts skipping more than it
// recorded fails, so a page cannot quietly hand facts to a disclosure to get them out of the gate.
// An OPEN disclosure is on screen and its facts are judged like any other.
//
// usage: node check-overflow.mjs <cookieHeader> <url> <width> [<url> <width> ...]
// env: REPO, CHROME, WEB_PORT, SETTLE_MS
import { execSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';

import { requireProductFace } from './font-guard.mjs';

// THE MODE FLAG IS NOT A COOKIE. The first version destructured the arguments and then looked for
// --harness inside what was left, so the flag was eaten as the cookie header and the mode never ran -
// measured here: "usage: node check-overflow.mjs <cookieHeader> ...", exit 2, on a command that had the
// flag in it. The flag is read before the destructuring and the positional list is empty in that mode.
const ARGS = process.argv.slice(2);
const HARNESS_MODE = ARGS.includes('--harness');
const cookieHeader = HARNESS_MODE ? '-' : ARGS[0];
const rest = HARNESS_MODE ? [] : ARGS.slice(1);
const REPO = process.env.REPO ?? process.cwd();
const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome';
const targets = [];
for (let i = 0; i + 1 < rest.length; i += 2)
  targets.push({ url: rest[i], width: Number(rest[i + 1]) });
// THE PLANT FLAG IS READ FROM THE RAW ARGUMENTS, like the harness flag: in harness mode the positional list is
// empty by construction, so looking for --plant inside it would have made `--harness --plant` a no-op - and the
// plant is how this gate is proved to be able to fail, so a no-op there is the worst of the two.
const PLANT_ONLY = ARGS.includes('--plant');
// --harness builds its own targets from the page book below, so it is a mode and not a missing argument.
if (!targets.length && !PLANT_ONLY && !HARNESS_MODE) {
  console.error(
    'usage: node check-overflow.mjs <cookieHeader> <url> <width> [...] | --plant | --harness [--widths 390,1440]',
  );
  process.exit(2);
}

// HARNESS MODE: THE SAME MEASUREMENT, ON THE PAGE THE OTHER RENDERED GATES MEASURE.
//
// This gate was written against the live app - a cookie header, a URL, a width - and the register runs it
// with no arguments, so its row could only ever print a usage line and exit 2. On 26 Dec 2026 that made the
// register refuse a pass over a row it could not run, which is the correct refusal in the wrong place: the
// check guards exactly the defect class the night was about (a fact that leaves its box and cannot be
// scrolled to), so it has to measure, not abstain.
//
// The subject is the harness page, the same bundle every other rendered gate reads, at the register's own
// widths. The page list is the page book's, so a route added to the product appears here without anyone
// remembering to add it, and a print-only page is excluded by the same rule the other sweeps use.
const HARNESS = HARNESS_MODE;
const widthArg = (() => {
  const i = process.argv.indexOf('--widths');
  return i === -1 ? '390,1440' : process.argv[i + 1];
})();
if (HARNESS) {
  const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
  if (!existsSync(`${OUT}/page.html`)) {
    console.error(
      `NOT RUN  no harness bundle at ${OUT}/page.html - run harness/render.mjs first. A missing bundle is not a page that keeps its facts inside its box`,
    );
    process.exit(78);
  }
  const book = JSON.parse(
    readFileSync(new URL('./target-size-pages.json', import.meta.url), 'utf8'),
  );
  const printOnly = new Set(book.print_only ?? []);
  const pages = [
    ...new Set([
      ...Object.values(book.mapping).filter((v) => typeof v === 'string'),
      ...(book.harness_only ?? []),
    ]),
  ].filter((p) => !printOnly.has(p));
  const widths = String(widthArg)
    .split(',')
    .map(Number)
    .filter((n) => Number.isFinite(n) && n > 0);
  if (!pages.length || !widths.length) {
    console.error(
      `NOT RUN  the harness page book gave ${pages.length} page(s) and --widths gave ${widths.length} width(s); nothing to measure`,
    );
    process.exit(78);
  }
  for (const page of pages) {
    for (const width of widths) {
      targets.push({
        url: `file://${OUT}/page.html?theme=light&page=${page}`,
        width,
        page,
      });
    }
  }
  console.log(
    `overflow harness plan: ${pages.length} page(s) x ${widths.length} width(s) = ${targets.length} arm(s), on the bundle at ${OUT}`,
  );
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
  // A CLOSED DISCLOSURE HIDES ITS CONTENT, SO THERE ARE NO PIXELS TO JUDGE. A <details> that is not open
  // still LAYS OUT its children in Chrome, and their boxes can extend past the document - so the first
  // harness run charged the licence page at 390 with a fact "past-doc" that sits inside a closed disclosure
  // the reader has not opened. The same rule the other rendered gates use applies here: not on screen, not
  // judged, and counted so the exclusion is visible rather than silent.
  let hiddenByDisclosure = 0;
  const facts = [...document.querySelectorAll('td,th,button,a,input,select,textarea,label,p,span,li,h1,h2,h3,dd,dt')]
    .filter((el) => {
      if (el.closest('details:not([open])')) {
        hiddenByDisclosure += 1;
        return false;
      }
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
  // THE LAST ROW THE READER CAN SEE, not the last row in the DOM: a closed disclosure lays its children out
  // and they can sit past the document, which is how the licence page at 390 got charged for a row inside a
  // disclosure nobody had opened.
  const visibleRow = (el) => !el.closest('details:not([open])');
  const rows = [...document.querySelectorAll('tbody tr')].filter(visibleRow);
  const lastRow = rows.length
    ? rows[rows.length - 1]
    : ([...document.querySelectorAll('main li, main article, [data-row]')].filter(visibleRow).pop() ?? null);
  let bottom = null;
  // A ZERO-RECT "ROW" IS NOT A ROW. The fallback selector picks the last main li/article/[data-row], and on
  // a page with no list it can pick an element that is not on screen at all - a zero-height, zero-width box.
  // The first harness run charged that as "NOT VISIBLE" on cashier @1440, which is a sentence about a
  // subject that is not there. hasSubject says whether there was a row to look at; the caller reports an arm
  // with no subject as NOT APPLICABLE rather than as a lost fact.
  if (lastRow) {
    const before = lastRow.getBoundingClientRect();
    // SCROLL THE WHOLE CHAIN, NOT THE NEAREST ANCESTOR. On a page inside a page - a 222px pane inside a
    // 5520px document - scrolling only the nearest scroller cannot bring a row at 5668 into a 900px
    // viewport, and the first harness run charged four arms for that: design and designStage at 390 and
    // 1440. Every scrollable ancestor is scrolled to its end here, innermost first, and the document last.
    // THE BROWSER KNOWS THE CHAIN. Setting scrollTop on each ancestor in turn overshot - the outer document
    // scrolled past the row the inner pane had just brought into view, and design/designStage then measured a
    // row at -4101px, which is a fact about my loop and not about the page. scrollIntoView walks the whole
    // chain itself, which is what a person's scroll does, so the question becomes "can the last row be
    // reached by scrolling?" rather than "can my loop place it?".
    lastRow.scrollIntoView({ block: 'end', inline: 'nearest' });
    if (before.width === 0 && before.height === 0) {
      return JSON.stringify({ facts: facts.length, hiddenByDisclosure, findings: out, bottom: { hasSubject: false }, doc: { w: docW, viewportW: window.innerWidth, h: docH } });
    }
    const sc = scrollableAncestor(lastRow, 'y');
    if (sc) sc.scrollTop = sc.scrollHeight;
    else window.scrollTo(0, document.documentElement.scrollHeight);
    await new Promise((r) => setTimeout(r, 350));
    const after = lastRow.getBoundingClientRect();
    bottom = {
      hasSubject: true,
      rowBottomBefore: Math.round(before.bottom + window.scrollY),
      docH,
      pastBy: Math.round(before.bottom + window.scrollY) - docH,
      scroller: sc ? { tag: sc.tagName.toLowerCase(), clientH: sc.clientHeight, scrollH: sc.scrollHeight, overflowY: getComputedStyle(sc).overflowY } : null,
      afterScroll: { top: Math.round(after.top), bottom: Math.round(after.bottom), viewportH: window.innerHeight },
      visibleAfterScroll: after.bottom <= window.innerHeight + 1 && after.bottom > 0,
    };
  }
  return JSON.stringify({ facts: facts.length, hiddenByDisclosure, findings: out, bottom, doc: { w: docW, viewportW: window.innerWidth, h: docH } });
})()`;

let failed = 0;
// the exclusion is a number in the output, not a note in a report
const excluded = [];
const measuredArms = [];
const pageOf = (url) => {
  try {
    return new URL(url).searchParams.get('page') ?? url;
  } catch {
    return url;
  }
};
if (PLANT_ONLY) {
  // The plant is defined above the measurement so a reader meets the assertion before the tool.
  process.exit(await runPlant());
}
let faceLine = '';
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
  // A HARNESS ARM CARRIES NO SESSION. '-' means "no cookie", which is the honest value for a file:// page
  // rather than a placeholder that would be sent as a header.
  if (cookieHeader && cookieHeader !== '-') {
    await sendS('Network.setExtraHTTPHeaders', { headers: { Cookie: cookieHeader } });
  }
  // THE VIEWPORT HEIGHT IS A CHOICE, SO IT IS NAMED. 900 was hardcoded; the register's own rendered gates use
  // 900 too, but a charge that depends on the height must be able to be re-measured at another one, or a
  // harness choice gets reported as a product defect. VIEWPORT_H exists so the question can be answered.
  await sendS('Emulation.setDeviceMetricsOverride', {
    width: t.width,
    height: Number(process.env.VIEWPORT_H ?? '900'),
    deviceScaleFactor: 1,
    mobile: t.width < 700,
  });
  await sendS('Page.navigate', { url: t.url });
  await new Promise((r) => setTimeout(r, Number(process.env.SETTLE_MS ?? '5000')));
  // THE FACE BEFORE THE FACTS. A box that keeps its text inside it in one face can lose it in another, so a
  // geometry verdict without a face is a number about an unknown machine - the same class as a verdict that
  // changes with the clock. This refuses (exit 78) rather than judging a fallback.
  if (!faceLine) {
    faceLine = await requireProductFace(async (expression) => {
      const r = await sendS('Runtime.evaluate', {
        expression,
        returnByValue: true,
        awaitPromise: true,
      });
      return r?.result?.result?.value;
    }, 'overflow');
  }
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
    `  ${t.url} @${t.width}${themeLabel} [${commit}]: ${data.facts} facts - ${bad.length} lost (${by('outside').length} outside, ${by('clipped').length} clipped, ${by('past-doc').length} past-doc), ${by('reachable').length} reachable by scroll, ${by('sr-only').length} screen-reader-only, ${data.hiddenByDisclosure ?? 0} inside a closed disclosure and not judged; doc ${data.doc.w}x${data.doc.h} in ${data.doc.viewportW}px`,
  );
  if (data.bottom?.hasSubject) {
    const b = data.bottom;
    console.log(
      `     last row ends ${b.rowBottomBefore}px, document ${b.docH}px (${b.pastBy > 0 ? '+' + b.pastBy + 'px past' : 'inside'}), scroller ${b.scroller ? b.scroller.tag + ' ' + b.scroller.clientH + '/' + b.scroller.scrollH + ' ' + b.scroller.overflowY : 'none'}, after scrolling to the end the row is ${b.visibleAfterScroll ? 'VISIBLE' : 'NOT VISIBLE'} (top ${b.afterScroll.top}, bottom ${b.afterScroll.bottom} in ${b.afterScroll.viewportH}px)`,
    );
  }
  for (const f of bad.slice(0, 10))
    console.log(
      `     ${f.verdict.toUpperCase()} ${f.tag} "${f.label}" ${f.w}x${f.h} at ${f.left}..${f.right}, ends ${f.bottom}px`,
    );
  if (data.bottom && data.bottom.hasSubject === false) {
    console.log(
      '     NOT APPLICABLE no row on this page to look at the bottom of; the arm measured the boxes above and says nothing about a list end',
    );
  }
  measuredArms.push(`${pageOf(t.url)}@${t.width}${themeLabel}`);
  if (data.hiddenByDisclosure)
    excluded.push({
      arm: `${pageOf(t.url)}@${t.width}${themeLabel}`,
      page: pageOf(t.url),
      width: t.width,
      count: data.hiddenByDisclosure,
    });
  if (bad.length || (data.bottom?.hasSubject && !data.bottom.visibleAfterScroll)) failed += 1;
  ws.close();
  chrome.kill();
}
const excludedTotal = excluded.reduce((n, e) => n + e.count, 0);
console.log(
  `excluded from judging: ${excludedTotal} fact(s) inside closed disclosures` +
    (excluded.length
      ? ` - ${excluded.map((e) => `${e.arm} ${e.count}`).join(', ')}`
      : ' - no page closed a disclosure over a fact this run (printed every run so a change is visible)') +
    '. A closed <details> is off screen until someone opens it, so its facts are not a charge against the page; an OPEN one is on screen and judged',
);
const BASELINE = new URL('./overflow-excluded.baseline.json', import.meta.url);
let exclusionBaseline = null;
try {
  exclusionBaseline = JSON.parse(readFileSync(BASELINE, 'utf8'));
} catch {
  exclusionBaseline = null;
}
if (!exclusionBaseline) {
  console.log(
    `FAIL no exclusion baseline at harness/overflow-excluded.baseline.json - how many facts an arm may skip is a number someone recorded, not one that appears on its own`,
  );
  failed += 1;
} else {
  const arms = exclusionBaseline.arms ?? {};
  for (const e of excluded) {
    const recorded = arms[e.arm];
    if (recorded === undefined) {
      console.log(
        `FAIL ${e.arm} skips ${e.count} fact(s) inside closed disclosures and the baseline does not name this arm - a page cannot start handing facts to a disclosure to get them out of the gate`,
      );
      failed += 1;
    } else if (e.count > recorded) {
      console.log(
        `FAIL ${e.arm} skips ${e.count} fact(s) inside closed disclosures, baseline ${recorded} - the exclusion grew; a disclosure may not swallow more facts than it did when the number was recorded`,
      );
      failed += 1;
    } else if (e.count < recorded) {
      console.log(
        `  ${e.arm} skips ${e.count} fact(s), baseline ${recorded} - it fell; re-take the baseline in the same commit`,
      );
    }
  }
  for (const [arm, recorded] of Object.entries(arms)) {
    // only an arm this run actually measured can be said to have fallen; an unmeasured arm is not a fact
    if (recorded > 0 && measuredArms.includes(arm) && !excluded.some((e) => e.arm === arm)) {
      console.log(
        `  ${arm} skipped ${recorded} fact(s) before, 0 now - it fell; re-take the baseline in the same commit`,
      );
    }
  }
}
// ZERO ARMS IS NOT A PASS. Every arm above can be skipped - a page that does not render, a browser that never
// attached - and the PASS line below is unconditional, so a run in which nothing was measured would print
// "every fact stays inside its box" over no facts at all. That is the same defect as a red record reading
// "red: none": a sentence asserting a state the run does not have. The register reads 78 as NOT MEASURED.
if (measuredArms.length === 0) {
  console.log(
    'NOT RUN  not one arm was measured on this run, so there is no page to say anything about (exit 78)',
  );
  process.exit(78);
}
if (failed) {
  console.log(`FAIL ${failed} arm(s) lose a fact`);
  process.exit(1);
}
console.log(
  `PASS every fact stays inside its box, and the last row is visible at the bottom of the scroll - ${faceLine}`,
);
