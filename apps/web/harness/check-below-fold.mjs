// BELOW-FOLD GATE: a fact a screen promises to show, that the first viewport does not show.
//
// THE INSTANCE THIS EXISTS FOR. Home's counting row carries three tiles. At 1440 all three are inside the
// first viewport; at 390 the third sits at y=875 in an 844 viewport; at 320 it sits at y=885. All three
// EXIST in the DOM at every width, none is hidden, none is unpainted - measured, with rects. So "three tiles
// at 1440, two at 390, one at 320" was a sentence about the viewport, and it read as a missing control. Two
// lanes chased the wrong mechanism for it. The fact was not missing; it was 41 pixels below a fold nobody
// had declared.
//
// ONE QUESTION, ONE GATE. A control that is hidden and a control that is off-screen are the same user-facing
// fact - you cannot see this without doing something - and the difference between them is the REASON, not the
// verdict. So a fact that is not inside the first viewport at a width where it is declared must say why it is
// not, on the element itself:
//
//   data-below-fold="scroll"      the page is meant to be scrolled to reach it
//   data-below-fold="secondary"   genuinely not first-viewport material
//   data-below-fold="never"       must always be visible - so outside the viewport is a failure by definition
//
// No declaration is a failure too: an undeclared fact below the fold is a fact nobody decided about.
//
// THE POPULATION IS DECLARED FACTS, NOT EVERY ELEMENT. A long list or a wide table that is meant to scroll is
// check-x-scroll's business; this gate is about what a screen promises to show. So the subject set comes from
// harness/below-fold.json - page, selector, the widths it is declared for, and the fact it carries - and the
// file is the work: adding a screen means naming its facts.
//
// IT RUNS PER DECLARED WIDTH, not per page. A fact that is first-viewport at 1440 and below the fold at 390 is
// the normal case and it needs a decision, not a pass.
//
// Usage: node harness/check-below-fold.mjs [--widths 320,390,1440] [--pages home] [--self-test]

import { requireProductFace } from './font-guard.mjs';
import { spawn } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { attachFetch } from './net.mjs';

let faceChecked = false;
let faceLine = '';
const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = argv.indexOf(flag);
  return at === -1 ? fallback : argv[at + 1];
};
const DIST = process.env.HARNESS_DIST || '/tmp/harness/dist';
const CHROME = process.env.CHROME || '/usr/bin/google-chrome-stable';
const PORT = Number(process.env.FOLD_PORT || 9447);
const BOOK = new URL('./below-fold.json', import.meta.url);
const book = JSON.parse(readFileSync(BOOK, 'utf8'));
const REASONS = new Set(['scroll', 'secondary', 'never']);

const widthFilter = value('--widths')?.split(',').map(Number);
const pageFilter = value('--pages')
  ?.split(',')
  .map((p) => p.trim());

const FACTS = (book.facts ?? []).filter(
  (f) =>
    (!pageFilter || pageFilter.includes(f.page)) &&
    (!widthFilter || widthFilter.some((w) => f.widths.includes(w))),
);
if (!FACTS.length) {
  console.error(
    'NOT RUN  harness/below-fold.json declares no fact for this selection, so "every fact is inside the first ' +
      'viewport" would mean nothing. Name the facts a screen promises to show, then run this again.',
  );
  process.exit(2);
}

// A FACT IS MEASURED BY THE SAME RULE IN THE PAGE AND IN THE SELF-TEST.
const EXPR = (selector) => `(() => {
  const els = [...document.querySelectorAll(${JSON.stringify(selector)})];
  if (!els.length) return JSON.stringify({ found: 0, reason: null, rect: null });
  const el = els[0];
  const r = el.getBoundingClientRect();
  const cs = getComputedStyle(el);
  return JSON.stringify({
    found: els.length,
    reason: el.getAttribute('data-below-fold'),
    hidden: cs.display === 'none' || cs.visibility === 'hidden' || Number(cs.opacity) === 0,
    rect: { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) },
    text: (el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 40),
  });
})()`;

// THE VERDICT IS A PURE FUNCTION OF WHAT WAS MEASURED.
export function foldVerdict(measured, viewportHeight) {
  if (!measured.found)
    return { verdict: 'MISSING', why: 'the selector matches nothing on the page' };
  const { rect, reason } = measured;
  const inside = rect.y >= 0 && rect.y + rect.h <= viewportHeight;
  if (reason && !REASONS.has(reason))
    return {
      verdict: 'FAIL',
      why: `data-below-fold="${reason}" is not one of ${[...REASONS].join(', ')}`,
    };
  if (inside) {
    // A DECLARATION THAT IT IS BELOW THE FOLD AND IS NOT IS A STALE DECLARATION, and a stale declaration is
    // how a list of exceptions stops being read.
    if (reason === 'scroll' || reason === 'secondary')
      return {
        verdict: 'STALE',
        why: `declares "${reason}" but sits at y=${rect.y} inside a ${viewportHeight}px viewport`,
      };
    return { verdict: 'PASS', why: '' };
  }
  if (reason === 'scroll' || reason === 'secondary')
    return { verdict: 'PASS', why: `declared "${reason}": y=${rect.y} of ${viewportHeight}` };
  if (reason === 'never')
    return {
      verdict: 'FAIL',
      why: `declares "never" and sits at y=${rect.y} in a ${viewportHeight}px viewport`,
    };
  return {
    verdict: 'FAIL',
    why: `no data-below-fold declaration, and it sits at y=${rect.y}-${rect.y + rect.h} in a ${viewportHeight}px viewport`,
  };
}

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const chrome = spawn(CHROME, [
  '--headless=new',
  '--disable-gpu',
  '--no-sandbox',
  '--hide-scrollbars',
  `--user-data-dir=/tmp/chrome-fold-${process.pid}`,
  '--allow-file-access-from-files',
  `--remote-debugging-port=${PORT}`,
  'about:blank',
]);
chrome.stderr.on('data', () => {});
process.on('exit', () => chrome.kill('SIGKILL'));
const json = async (p) => (await attachFetch(`http://127.0.0.1:${PORT}${p}`)).json();
let wsUrl;
for (let i = 0; i < 80 && !wsUrl; i += 1) {
  try {
    const v = await json('/json/version');
    if (v.webSocketDebuggerUrl) wsUrl = v.webSocketDebuggerUrl;
  } catch {
    /* Chrome is not listening yet; the loop polls until it is. */
  }
  if (!wsUrl) await wait(250);
}
if (!wsUrl) {
  console.error('NOT RUN  chrome never answered, so no fact was measured');
  process.exit(2);
}
const sock = new WebSocket(wsUrl);
await new Promise((r) => sock.addEventListener('open', r, { once: true }));
let id = 0;
const pending = new Map();
sock.addEventListener('message', (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) {
    pending.get(m.id)(m);
    pending.delete(m.id);
  }
});
const send = (method, params = {}, sessionId) => {
  id += 1;
  const msg = { id, method, params };
  if (sessionId) msg.sessionId = sessionId;
  sock.send(JSON.stringify(msg));
  return new Promise((r) => pending.set(id, r));
};
const { result: target } = await send('Target.createTarget', { url: 'about:blank' });
const { result: attached } = await send('Target.attachToTarget', {
  targetId: target.targetId,
  flatten: true,
});
const S = attached.sessionId;
await send('Page.enable', {}, S);
await send('Runtime.enable', {}, S);

const HEIGHT = 844;
const measure = async (url, width, selector) => {
  await send(
    'Emulation.setDeviceMetricsOverride',
    { width, height: HEIGHT, deviceScaleFactor: 1, mobile: width < 500 },
    S,
  );
  await send('Page.navigate', { url }, S);
  await wait(3000);
  if (!faceChecked) {
    const evaluate = async (expression) => {
      const r = await send(
        'Runtime.evaluate',
        { expression, returnByValue: true, awaitPromise: true },
        S,
      );
      return r.result.result.value;
    };
    faceLine = await requireProductFace(evaluate, 'below-fold');
    faceChecked = true;
  }
  const ev = await send('Runtime.evaluate', { expression: EXPR(selector), returnByValue: true }, S);
  return JSON.parse(ev.result.result.value || '{}');
};

/* -------------------------------------------------------------------- self-test */
if (argv.includes('--self-test')) {
  const page = (inner) =>
    `<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>` +
    `<body style="margin:0">${inner}</body></html>`;
  const inside = page('<div id="f" style="height:40px">لوحة</div>');
  const belowUndeclared = page(
    `<div style="height:1200px"></div><div id="f" style="height:40px">لوحة</div>`,
  );
  const belowDeclared = page(
    `<div style="height:1200px"></div><div id="f" data-below-fold="secondary" style="height:40px">لوحة</div>`,
  );
  const neverBelow = page(
    `<div style="height:1200px"></div><div id="f" data-below-fold="never" style="height:40px">لوحة</div>`,
  );
  const runs = [
    ['inside the viewport', inside, 'PASS'],
    ['below the fold, undeclared', belowUndeclared, 'FAIL'],
    ['below the fold, declared secondary', belowDeclared, 'PASS'],
    ['declares never and is below the fold', neverBelow, 'FAIL'],
  ];
  let ok = true;
  const seen = [];
  for (const [label, html, want] of runs) {
    const m = await measure(`data:text/html;charset=utf-8,${encodeURIComponent(html)}`, 390, '#f');
    const v = foldVerdict(m, HEIGHT);
    seen.push(`${label} -> ${v.verdict}`);
    if (v.verdict !== want) {
      ok = false;
      console.error(`  self-test: ${label} gave ${v.verdict}, wanted ${want} (${v.why})`);
    }
  }
  console.log(`self-test: ${seen.join('; ')}`);
  chrome.kill('SIGKILL');
  if (!ok) {
    console.error(
      'SELF-TEST FAILED  a fact inside the viewport must pass, an undeclared one below the fold must fail, a ' +
        'declared one must pass, and one that declares "never" while below the fold must fail.',
    );
    process.exit(2);
  }
  console.log('SELF-TEST PASS  all four arms classify correctly');
  process.exit(0);
}

/* ----------------------------------------------------------------------- the run */
let pass = 0;
let fail = 0;
let stale = 0;
let missing = 0;
const rows = [];

for (const fact of FACTS) {
  for (const width of fact.widths) {
    if (widthFilter && !widthFilter.includes(width)) continue;
    const m = await measure(
      `file://${DIST}/page.html?theme=light&page=${encodeURIComponent(fact.page)}`,
      width,
      fact.selector,
    );
    const v = foldVerdict(m, HEIGHT);
    rows.push({ fact, width, v, m });
    if (v.verdict === 'PASS') pass += 1;
    else if (v.verdict === 'FAIL') fail += 1;
    else if (v.verdict === 'STALE') stale += 1;
    else missing += 1;
    console.log(
      `  ${fact.page} @${width} ${fact.name}: ${v.verdict}${v.why ? ` - ${v.why}` : ''}${m.text ? ` «${m.text}»` : ''}`,
    );
  }
}

chrome.kill('SIGKILL');
const overall = fail > 0 || missing > 0 ? 'FAIL' : stale > 0 ? 'STALE' : 'PASS';
console.log(
  `${overall}  ${pass} fact(s) inside the first viewport or declared, ${fail} undeclared or contradicting their own declaration, ${stale} stale declaration(s), ${missing} missing, of ${rows.length} fact/width row(s) - ${faceLine}`,
);
process.exit(overall === 'PASS' ? 0 : overall === 'STALE' ? 3 : 1);
