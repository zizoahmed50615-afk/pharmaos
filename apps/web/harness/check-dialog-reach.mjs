#!/usr/bin/env node
/**
 * A DIALOG'S ACTIONS MUST BE REACHABLE WHEN IT OPENS.
 *
 * THE DEFECT THIS WAS WRITTEN FROM, 2026-12-19: the inventory receive dialog at 390 - panel 717 tall, top 63,
 * bottom 781, viewport 844, and its three actions at y=979, 1056, 1056. Inside the viewport the panel was; the
 * buttons a person has to press were 135 to 212 pixels below it, outside the panel's own box, and the panel does
 * not scroll to them. Four instruments looked at that button and none of them asked whether a person could reach
 * it: the DOM clip check saw nothing overflowing its own box, the target-size check found a 44px control, the
 * contrast check measured a label it could see, and no capture could open the dialog at all.
 *
 * TWO ASSERTIONS, because they catch different things:
 *   inside-panel      the footer's rect must be inside the panel's rect - this catches a layout that put the
 *                     footer in the wrong container
 *   inside-viewport   the panel's actions must be on screen when it opens, before any scroll - this catches the
 *                     class, and the receive dialog is the specimen
 *
 * THREE OUTCOMES, as everywhere else in this harness:
 *   NOT RUN   the dialog did not open (data-open-missing says why) - it is not a pass and not a failure
 *   FAIL      an action is outside the panel or below the fold, and the four numbers are printed
 *   PASS      every action is inside both, and the same four numbers are printed
 *
 * PROVED TO FIRE, 2026-12-19, on f0ee4984 - on a real defect, not a plant. Run against the tree as it is:
 *
 *   «إلغاء» y=1056-1100 - outside the panel, below the viewport
 *   «استلام مخزون» y=1056-1100 (disabled) - outside the panel, below the viewport
 *   FAIL  2 dialog row(s) have an unreachable action (2 measured, 0 not run, 76 call sites)      exit 1
 *
 * That is the stores receive dialog still shipping with its actions 135-212px below the fold at 390, which is the
 * defect this file was written from; the fix belongs to the stores lane. The walk guard is proved from the other
 * side: pointed at a directory with no .tsx it prints NOT RUN and exits 2 instead of "0 unreachable of 0 dialogs".
 *
 * THE ACTIONS ARE THE DIALOG'S DECLARED ACTION BAR, NOT EVERY CONTROL IN THE PANEL. The first version scored
 * `panel.querySelectorAll('button, a[href], [role="button"]')` and, on a fixed tree, reported two unreachable
 * actions at both widths - a field-level «إضافة مورّد» that a person scrolls to as part of the form. The queue read
 * the DOM: the footer is `position: sticky; bottom: 0`, rect 576-756, and both real actions are on screen at
 * 593-637 and 688-732. A check that guesses the action bar by position is the same class of defect it exists to
 * catch, so the dialog declares it: `data-dialog-actions` on its footer, and this file reads only that container.
 *
 * THE MARKER IS A CONTRACT, AND ITS ABSENCE IS A VERDICT. A panel with controls and no declared bar is a FAIL -
 * that is the original defect's exact shape, because before the fix the three actions were in the body flow at
 * y=979/1056/1056 and no footer held them. A panel with no controls at all is NOT RUN: there is nothing to measure.
 *
 * THREE OUTCOMES, AND THE EXIT CODE COMES FROM THE SAME VARIABLE THAT PRINTS THEM. The first version printed
 * `PASS (0 measured, 2 not run)` on a stale dist while exiting 1 through a separate `measured > 0` in the exit
 * call: the log said pass and the machinery said fail. One verdict now, printed and returned.
 *
 * PROVED, 2026-12-19: `--self-test` drives four fixture pages through the same measurement and verdict - a declared
 * bar whose actions are on screen (PASS), a declared bar whose actions are below the fold (FAIL), a panel with
 * controls and no declared bar (FAIL, the original defect's shape), and a panel with neither (NOT RUN) - and
 * requires all four verdicts to be what the arm is for.
 *
 * BOTH ARMS, measured 2026-12-19 on 5365f155. Clean, on the product: the inventory lane put data-dialog-actions on
 * the receive dialog's footer (page.tsx:2165) and the same run prints
 *   PASS  2 passed, 0 failed, 0 not run of 2 row(s) over 1 declared dialog(s) and 2 width(s), 76 call sites
 * with each row reading "panel 63-781 of 844, bar 2 action(s), 1 field-level control(s) not scored". Finding, by
 * --self-test: four fixtures through the same measure/verdictOf - declared bar on screen (PASS), declared bar below
 * the fold (FAIL), controls with no declared bar (FAIL), neither (NOT RUN).
 *
 * AND A THIRD STATE THE PROVING FOUND: run against a STALE bundle the same tree reported "no [data-dialog-actions]
 * bar" on a page that declares one - a confident FAIL with the wrong cause. It calls checkBundleFresh before opening
 * a row and refuses with NOT RUN, exit 2, naming the comparison that refused. A bundle from different source is not
 * a verdict about this tree.
 */
import { requireProductFace } from './font-guard.mjs';
import { spawn } from 'node:child_process';
import { readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { checkBundleFresh } from './bundle-fresh.mjs';
import { assertJudged } from './judged.mjs';
import { dirname, join, relative, resolve } from 'node:path';

let faceChecked = false;
let faceLine = '';
const HERE = dirname(fileURLToPath(import.meta.url));
const APP = resolve(HERE, '..');
const DIST = process.env.HARNESS_DIST || '/tmp/harness/dist';

if (process.argv.includes('--self-test-ratchet')) {
  // THE FOUR CASES THE REWRITE HAS TO HOLD, the laundering case first - it is the one the counting version
  // passed and the one that made it worthless.
  const site = (file, line, attr) => ({
    file,
    line,
    tag: 'Modal',
    tagText: `<Modal ${attr || ''} open>`,
  });
  const decl = (name, file, attr) => ({ name, file, selector: `[${attr}]` });
  const base = [site('a.tsx', 1, 'data-dialog-a'), site('b.tsx', 1, 'data-dialog-b')];
  const baseDecls = [decl('a', 'a.tsx', 'data-dialog-a'), decl('b', 'b.tsx', 'data-dialog-b')];
  const cases = [
    {
      name: 'LAUNDERING: a new undeclared site plus an unrelated declaration elsewhere FAILS',
      sites: [...base, site('a.tsx', 9, '')],
      decls: [...baseDecls, decl('b2', 'b.tsx', 'data-dialog-b')],
      want: (r) => r.duplicateDeclarations.length === 1 && r.undeclared === 1,
      why: 'the unrelated declaration names a site that is already declared, so it is a duplicate, and the new site is still undeclared',
    },
    {
      name: 'declaring the site it actually is PASSES',
      sites: [...base, site('a.tsx', 9, 'data-dialog-a9')],
      decls: [...baseDecls, decl('a9', 'a.tsx', 'data-dialog-a9')],
      want: (r) =>
        r.undeclared === 0 && !r.staleDeclarations.length && !r.duplicateDeclarations.length,
      why: 'every site is named, nothing is stale, nothing is doubled',
    },
    {
      name: 'a declaration naming no call site FAILS as stale',
      sites: base,
      decls: [...baseDecls, decl('ghost', 'a.tsx', 'data-dialog-ghost')],
      want: (r) => r.staleDeclarations.length === 1,
      why: 'a name with no element is a dialog nobody measures',
    },
    {
      name: 'A RENAMED SITE IS NOT THE OLD NAME: data-dialog-a9 does not satisfy a declaration for data-dialog-a',
      sites: [site('a.tsx', 1, 'data-dialog-a9'), site('b.tsx', 1, 'data-dialog-b')],
      decls: [decl('a', 'a.tsx', 'data-dialog-a'), decl('b', 'b.tsx', 'data-dialog-b')],
      want: (r) => r.staleDeclarations.length === 1 && r.undeclared === 1,
      why: 'a substring test passes this and loses the rename the check exists to catch',
    },
    {
      name: 'AND NOR IS A PREFIX: data-dialog-a-extra does not satisfy a declaration for data-dialog-a',
      sites: [site('a.tsx', 1, 'data-dialog-a-extra'), site('b.tsx', 1, 'data-dialog-b')],
      decls: [decl('a', 'a.tsx', 'data-dialog-a'), decl('b', 'b.tsx', 'data-dialog-b')],
      want: (r) => r.staleDeclarations.length === 1 && r.undeclared === 1,
      why: 'the same hole from the other side: a longer name that starts with the declared one',
    },
    {
      name: 'a rising file with no declaration FAILS',
      sites: [...base, site('a.tsx', 9, '')],
      decls: baseDecls,
      want: (r) => r.undeclared === 1 && !r.staleDeclarations.length,
      why: 'the count rises by exactly one and nothing names it',
    },
  ];
  let bad = 0;
  for (const c of cases) {
    const r = matchDeclarations(c.sites, c.decls);
    const ok = c.want(r);
    if (!ok) bad++;
    console.log(
      `${ok ? 'PASS' : 'FAIL'}  ${c.name} - undeclared ${r.undeclared}, stale ${r.staleDeclarations.length}, ` +
        `duplicate ${r.duplicateDeclarations.length} (${c.why})`,
    );
  }
  console.log(
    bad === 0
      ? `self-test-ratchet PASS  ${cases.length} case(s)`
      : `self-test-ratchet FAIL  ${bad} of ${cases.length}`,
  );
  process.exit(bad === 0 ? 0 : 1);
}
const CHROME = process.env.CHROME || '/usr/bin/google-chrome-stable';
const WIDTHS = [320, 390];
const BAR = '[data-dialog-actions]';
const declared = JSON.parse(readFileSync(join(HERE, 'dialogs.json'), 'utf8')).dialogs;

// THE ROWS THIS GATE DECLARES OUT OF SCOPE, each with the reason printed beside it. EMPTY ON PURPOSE: no row
// here has been shown to be unreachable for a reason that is about the screen rather than about the probe, and
// an empty table is the honest state. Adding an entry is a claim that needs the finding in its sentence -
// "the trigger [data-pos-price-changed] does not exist on this screen at this width" - not just a note that
// the probe found nothing to click.
const DECLARED_SCOPES = {};

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    const st = statSync(p);
    if (st.isDirectory()) {
      if (name === 'node_modules' || name === '.next') continue;
      walk(p, out);
    } else if (name.endsWith('.tsx') && !name.includes('.test.')) out.push(p);
  }
  return out;
}
const sourceFiles = walk(join(APP, 'src'));
// AN EMPTY WALK IS NOT A CLEAN RESULT. The pass line counts call sites, so a moved src or a wrong APP would
// print "0 unreachable of 0 dialogs" and exit 0 - check-field-association's defect with a browser in front of it.
if (!sourceFiles.length) {
  console.error(
    `NOT RUN  the walk over ${join(APP, 'src')} found no .tsx file, so "no unreachable dialog" would mean nothing`,
  );
  process.exit(2);
}
// A BUNDLE FROM DIFFERENT SOURCE IS NOT A VERDICT ABOUT THIS TREE. Run against a stale dist this gate reported
// "no [data-dialog-actions] bar" on a page that declares one - a confident FAIL with the wrong cause, which is the
// same defect as a confident PASS with no measurement. The bundle is checked against the source before a single
// row is opened; a stale one is NOT RUN, and it says which comparison refused.
const FRESH = process.argv.includes('--self-test')
  ? { ok: true }
  : checkBundleFresh({ root: resolve(APP, '../..'), out: DIST });
if (!FRESH.ok) {
  console.error(
    `NOT RUN  the bundle in ${DIST} is not of this source (${FRESH.reason}), so no dialog was measured. ` +
      `The fingerprint covers ${FRESH.coverage?.files ?? '?'} file(s), ${FRESH.coverage?.harness ?? '?'} under ` +
      'apps/web/harness. Rebuild it, then run this again.',
  );
  process.exit(2);
}

// EVERY CALL SITE, BY NAME, NOT ONLY COUNTED. `dialogs.json`'s note promises a refusal when the declared count is
// smaller than the call sites, and for as long as this gate has existed it printed the two numbers and compared
// them nowhere - so it reported PASS on 7 declared of 76 call sites, 9% of the product. A count is not a list,
// and a lane looking for its own dialog in "69 remaining" learns nothing.
const callSiteList = sourceFiles.flatMap((f) => {
  const text = readFileSync(f, 'utf8');
  const out = [];
  for (const m of text.matchAll(/<(Modal|ConfirmDialog)\b/g)) {
    const line = text.slice(0, m.index).split('\n').length;
    // THE OPENING TAG'S OWN TEXT, so a declaration can be matched to the element it names. Bounded at the
    // next `>` - a JSX opening tag ends there - and whitespace-collapsed so an attribute split across lines
    // still reads as one string.
    const close = text.indexOf('>', m.index);
    const tagText = text.slice(m.index, close === -1 ? m.index + 400 : close).replace(/\s+/g, ' ');
    out.push({ file: relative(APP, f), line, tag: m[1], tagText });
  }
  return out;
});
const callSites = callSiteList.length;

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

const MEASURE = `(() => {
  // WHICH PAGE THIS ROW ACTUALLY MEASURED. The page parameter falls back to home for a name the PAGES map does not
  // have, so a declared dialog on a page with no key opened its trigger on the HOME page, matched nothing,
  // and was reported NOT RUN as "no visible, enabled trigger matched" - a verdict about a selector, on a
  // screen the dialog is not on. render.mjs and check:target-size already refuse this; this row did not.
  const pageInfo = {
    renderedPage: document.documentElement.dataset.harnessPage ?? null,
    pageMissing: document.documentElement.dataset.harnessPageMissing ?? null,
  };
  // THE PANEL TO SCORE IS THE ONE THE LAST STEP PRODUCED, AND THE HARNESS MARKS IT. Document order is not
  // stacking order - the below-cost confirm is mounted before the sheet it answers - so neither "the first
  // [role="dialog"]" nor "the last one" is the panel the row asked about. data-open-panel is set by the opener
  // on the element that appeared after its last click; the fallback keeps the rows that open no panel working.
  const panels = document.querySelectorAll('[role="dialog"]');
  const panel = document.querySelector('[data-open-panel]') ?? (panels.length ? panels[panels.length - 1] : null);
  const missing = document.body.getAttribute('data-open-missing');
  if (!panel) return JSON.stringify({ ...pageInfo, missing, done: document.body.getAttribute('data-open-done') });
  const pr = panel.getBoundingClientRect();
  // A PANEL BEHIND ANOTHER PANEL IS NOT ON SCREEN. The below-cost confirm is mounted under the payment sheet -
  // its DOM node exists, its bar exists, and the cashier sees the sheet (frame at 390, 2026-12-28, 2.5s and 7s
  // after the commit). A row that scores it is a green row about a dialog nobody can reach, which is the thing
  // this harness exists to prevent. The test is the browser's own hit test at the panel's centre.
  const hit = document.elementFromPoint(
    Math.round(pr.left + pr.width / 2),
    Math.round(pr.top + pr.height / 2),
  );
  const coveredBy =
    hit && !panel.contains(hit)
      ? (
          hit.closest('[role="dialog"]')?.querySelector('[role="heading"], h1, h2, h3')?.textContent ??
          hit.tagName
        )
          .trim()
          .replace(/\\s+/g, ' ')
          .slice(0, 40)
      : null;
  const read = (root) => [...root.querySelectorAll('button, a[href], [role="button"]')].map((el) => {
    const r = el.getBoundingClientRect();
    return { label: (el.textContent || '').trim().slice(0, 24), top: Math.round(r.top), bottom: Math.round(r.bottom), disabled: !!el.disabled };
  });
  const bar = panel.querySelector('${BAR}');
  const all = read(panel);
  const inBar = bar ? read(bar) : [];
  return JSON.stringify({
    ...pageInfo,
    panel: { top: Math.round(pr.top), bottom: Math.round(pr.bottom), h: Math.round(pr.height) },
    bar: bar ? { top: Math.round(bar.getBoundingClientRect().top), bottom: Math.round(bar.getBoundingClientRect().bottom), controls: inBar } : null,
    others: bar ? all.filter((a) => !inBar.some((b) => b.label === a.label && b.top === a.top)) : all,
    vh: innerHeight,
    coveredBy,
    missing,
    // WHICH PANEL, AND HOW FAR IT WAS TO GET THERE. A row that walks steps has to say which panel it finally
    // scored, or a green row is only "a dialog is on screen somewhere" - and the panel a two-step row reaches is
    // the one the second step produced, not whichever dialog happened to be mounted first.
    panelText: (
      panel.querySelector('[role="heading"], h1, h2, h3')?.textContent ??
      panel.textContent ??
      ''
    ).trim().replace(/\\s+/g, ' ').slice(0, 60),
    steps: (() => {
      const done = document.body.getAttribute('data-open-done');
      if (!done) return null;
      const m = done.match(/\\|(\\d+)step$/);
      return m ? Number(m[1]) : done.endsWith('|1') ? 1 : null;
    })(),
  });
})()`;

// THE VERDICT IS A PURE FUNCTION OF WHAT WAS MEASURED. Both the real run and --self-test go through it, so a
// fixture that proves the arms and a live page that uses them cannot disagree about what a verdict means.
export function verdictOf(data) {
  // A FALLBACK IS NOT THE PAGE THE DIALOG IS DECLARED ON. Two ways to get here: the page name has no key in
  // the PAGES map at all, or the harness rendered some other page for the request. Both are NOT RUN with the
  // page named, because a row that measured home and reported a selector is a wrong answer, not a measurement.
  if (data.pageMissing)
    return {
      verdict: 'NOT RUN',
      why: `the harness has no page called "${data.pageMissing}" - it rendered the fallback, so this row measured a screen the dialog is not on`,
      actions: 0,
      others: 0,
    };
  if (!data.panel)
    return {
      verdict: 'NOT RUN',
      why: data.missing ?? 'the dialog did not open',
      actions: 0,
      others: 0,
    };
  // A PANEL ON SCREEN IS NOT THE PANEL THE ROW DECLARED. When a step cannot find its control the harness records
  // which step and which control; a panel left open by an earlier step then let the row PASS on a dialog it was
  // never asked about - measured 2026-12-28, when the three POS rows passed on the payment sheet while step 2
  // could not find the sheet's commit. There was something to judge here and the row judged the wrong panel, so
  // this is a FAIL that names the step, not a NOT RUN.
  if (data.coveredBy)
    return {
      verdict: 'FAIL',
      why: `the panel the row scored is behind «${data.coveredBy}» at its own centre - it is in the DOM and not on screen`,
      actions: 0,
      others: 0,
    };
  if (data.missing)
    return {
      verdict: 'FAIL',
      why: `the row did not reach the panel it declares - ${data.missing}`,
      actions: 0,
      others: 0,
    };
  const below = (a) => a.bottom > data.vh + 1 || a.top < 0;
  const outside = (a) => a.top < data.panel.top - 1 || a.bottom > data.panel.bottom + 1;
  if (!data.bar) {
    if (!data.others.length)
      return {
        verdict: 'NOT RUN',
        why: 'the panel has no control and no declared action bar',
        actions: 0,
        others: 0,
      };
    // THE ORIGINAL DEFECT'S SHAPE: controls in the body flow, no footer holding them.
    return {
      verdict: 'FAIL',
      why: 'no [data-dialog-actions] bar, and the panel has controls',
      actions: 0,
      others: data.others.length,
      offenders: data.others.filter((a) => outside(a) || below(a)).length
        ? data.others.filter((a) => outside(a) || below(a))
        : data.others,
    };
  }
  if (!data.bar.controls.length)
    return {
      verdict: 'NOT RUN',
      why: 'the declared action bar holds no control',
      actions: 0,
      others: data.others.length,
    };
  const bad = data.bar.controls.filter((a) => outside(a) || below(a));
  return {
    verdict: bad.length ? 'FAIL' : 'PASS',
    why: bad.length ? `${bad.length} declared action(s) unreachable` : '',
    actions: data.bar.controls.length,
    others: data.others.length,
    offenders: bad,
  };
}

const chrome = spawn(CHROME, [
  '--headless=new',
  '--disable-gpu',
  '--no-sandbox',
  '--hide-scrollbars',
  `--user-data-dir=/tmp/chrome-dialog-${process.pid}`,
  '--allow-file-access-from-files',
  '--remote-debugging-port=9441',
  'about:blank',
]);
chrome.stderr.on('data', () => {});
process.on('exit', () => chrome.kill('SIGKILL'));

const j = async (p) => (await fetch('http://127.0.0.1:9441' + p)).json();
let url;
for (let i = 0; i < 80 && !url; i++) {
  try {
    const v = await j('/json/version');
    if (v.webSocketDebuggerUrl) url = v.webSocketDebuggerUrl;
  } catch {
    /* Chrome is not listening yet; the loop polls until it is. */
  }
  if (!url) await wait(250);
}
if (!url) {
  console.error('NOT RUN  chrome never answered on 9441, so no dialog was measured');
  process.exit(2);
}
const wsock = new WebSocket(url);
await new Promise((r) => wsock.addEventListener('open', r, { once: true }));
let id = 0;
const pend = new Map();
wsock.addEventListener('message', (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pend.has(m.id)) {
    pend.get(m.id)(m);
    pend.delete(m.id);
  }
});
const send = (method, params = {}, sessionId) => {
  id++;
  const msg = { id, method, params };
  if (sessionId) msg.sessionId = sessionId;
  wsock.send(JSON.stringify(msg));
  return new Promise((r) => pend.set(id, r));
};
const { result: tgt } = await send('Target.createTarget', { url: 'about:blank' });
const { result: att } = await send('Target.attachToTarget', {
  targetId: tgt.targetId,
  flatten: true,
});
const S = att.sessionId;
await send('Page.enable', {}, S);
await send('Runtime.enable', {}, S);

// THE ROW'S STEP LIST TRAVELS AS JSON, AND A SINGLE SELECTOR TRAVELS EXACTLY AS IT ALWAYS DID. An array passed
// through encodeURIComponent becomes "a,b", which the harness reads as one comma-separated CSS selector list -
// and the first match of that list is the control in the cart. On 2026-12-28 that made every POS row click pay,
// stop at the sheet, and report the panel it had opened on the way. Pure, so --self-test can prove both arms.
export const openParam = (open) =>
  encodeURIComponent(typeof open === 'string' ? open : JSON.stringify(open));

// THE FIRST PARAMETER IS THE URL, NOT THE SESSION. It was named `target` and used as both, so every self-test
// fixture navigated to the session id and measured about:blank - the self-test's own first run, failing for its
// own reason. The session is the third parameter and defaults to the one target this run opens.
const measure = async (url, width, session = S) => {
  await send(
    'Emulation.setDeviceMetricsOverride',
    { width, height: 844, deviceScaleFactor: 1, mobile: width < 500 },
    session,
  );
  // EVERY ROW STARTS FROM THE DEVICE'S MEMORY CLEARED. The POS page remembers a sale attempt that outlived the
  // tab (lib/sale-attempt.ts) in local storage, and a row that presses pay and commits writes one; the next row
  // then opened on a blocked pay control and scored the "sale attempt unresolved" dialog instead of its own.
  // Measured 2026-12-28: below-cost@320 reached the sheet, @390 inherited the attempt and its pay control was
  // disabled. A row that inherits the previous row's device state is not measuring its own state.
  await send(
    'Storage.clearDataForOrigin',
    { origin: 'file://', storageTypes: 'local_storage' },
    session,
  );
  await send('Page.navigate', { url }, session);
  await wait(4200);
  // THE ROW IS MEASURED WHEN ITS OPENER HAS FINISHED, NOT WHEN THE CLOCK SAYS SO. The opener polls up to 10s for
  // each step's control; measuring at 4.2s caught it mid-poll, when the harness had neither found the control nor
  // given up, so a row that was about to say "no visible, enabled trigger matched" reported "the dialog did not
  // open (no panel)" - a verdict about a measurement that had not happened (2026-12-28, the purchases rows on
  // the plan tab). data-open-done and data-open-missing are the opener's own two endings.
  for (let i = 0; i < 32; i += 1) {
    const settled = await send(
      'Runtime.evaluate',
      {
        expression:
          "document.body.hasAttribute('data-open-done') || document.body.hasAttribute('data-open-missing')",
        returnByValue: true,
      },
      session,
    );
    if (settled.result.result.value === true) break;
    await wait(250);
  }
  // THE FACE CHECK IS ABOUT THE PRODUCT, AND THE FIXTURES ARE NOT THE PRODUCT. It refuses a page that is not set
  // in Noto Naskh Arabic, which is right for every real row and wrong for a synthetic fixture: run here it
  // stopped --self-test at its first fixture, so the arms below could not run at all and the gate's own proof
  // was dead. Same shape as the bundle-fresh check above, and for the same reason.
  const SELF_TEST = process.argv.includes('--self-test');
  if (!faceChecked && !SELF_TEST) {
    const evaluate = async (expression) => {
      const r = await send(
        'Runtime.evaluate',
        { expression, returnByValue: true, awaitPromise: true },
        session,
      );
      return r.result.result.value;
    };
    faceLine = await requireProductFace(evaluate, 'dialog-reach');
    faceChecked = true;
  }
  if (SELF_TEST && !faceLine) faceLine = 'self-test: the product face is not measured on a fixture';
  const ev = await send('Runtime.evaluate', { expression: MEASURE, returnByValue: true }, session);
  return JSON.parse(ev.result.result.value || '{}');
};

/* ---------------------------------------------------------------- self-test */
if (process.argv.includes('--self-test')) {
  const page = (inner) => `<!doctype html><html dir="rtl" lang="ar"><body style="margin:0">
<div style="height:600px">body</div>
<div role="dialog" style="position:fixed;top:60px;left:0;right:0;height:500px;background:#fff">${inner}</div>
</body></html>`;
  const bar =
    () => `<div data-dialog-actions style="position:absolute;bottom:0;left:0;right:0;display:flex;gap:8px">
    <button>إلغاء</button><button>استلام</button></div>`;
  const fixtures = {
    pass: page(`<button style="margin-top:10px">إضافة مورّد</button>${bar()}`),
    fail: page(
      `<button style="margin-top:10px">إضافة مورّد</button><div data-dialog-actions style="position:absolute;top:520px"><button>إلغاء</button></div>`,
    ),
    undeclared: page(
      `<button style="margin-top:900px">إلغاء</button><button style="margin-top:905px">استلام</button>`,
    ),
    empty: page(`<p>لا شيء هنا</p>`),
  };
  const want = { pass: 'PASS', fail: 'FAIL', undeclared: 'FAIL', empty: 'NOT RUN' };
  let bad = 0;
  for (const [name, html] of Object.entries(fixtures)) {
    const f = `/tmp/dialog-fixture-${name}-${process.pid}.html`;
    writeFileSync(f, html);
    const data = await measure('file://' + f, 390);
    const got = verdictOf(data);
    const ok = got.verdict === want[name];
    if (!ok) bad++;
    console.log(
      `  ${ok ? 'ok  ' : 'FAIL'} ${name}: expected ${want[name]}, got ${got.verdict} - ${got.why || 'reachable'}`,
    );
  }
  // ---- the arms for the four defects fixed on 2026-12-28 -------------------------------------------------
  // Each one is paired with the behaviour it replaced, because an arm whose old behaviour also passes proves
  // nothing. The control is the defect itself, run in the same process against the same fixture.
  const arm = (name, ok, detail) => {
    if (!ok) bad++;
    console.log(`  ${ok ? 'ok  ' : 'FAIL'} ${name}: ${detail}`);
  };

  // (a) the step list travelled as one comma-separated selector list.
  {
    const list = ['[data-pos-pay]', '[data-dialog-actions] button[type=submit]'];
    const round = (encoded) => {
      try {
        const v = JSON.parse(decodeURIComponent(encoded));
        return Array.isArray(v) && v.length === 2 ? v : null;
      } catch {
        return null;
      }
    };
    const now = round(openParam(list));
    const control = round(encodeURIComponent(list)); // the defect: JS stringifies the array to "a,b"
    arm(
      'open parameter',
      now && control === null,
      `a list now round-trips to ${now?.length} step(s); the old encoding round-trips to ${control === null ? 'nothing (a comma list)' : 'a list, so the arm cannot fail'}`,
    );
    const single = '[data-pos-pay]';
    arm(
      'single selector unchanged',
      decodeURIComponent(openParam(single)) === single,
      `a string still travels as itself (${decodeURIComponent(openParam(single))})`,
    );
  }

  // (b) the sheet underneath was scored instead of the refusal on top.
  {
    const stacked = `<!doctype html><html dir="rtl" lang="ar"><body style="margin:0">
<div role="dialog" style="position:fixed;top:20px;left:0;right:0;height:200px;background:#fff"><h2>الدفع</h2>
<div data-dialog-actions style="position:absolute;bottom:0;left:0;right:0"><button>إتمام البيع</button></div></div>
<div role="dialog" style="position:fixed;top:300px;left:0;right:0;height:200px;background:#fff"><h2>صنف أقل من تكلفته</h2>
<div data-dialog-actions style="position:absolute;bottom:0;left:0;right:0"><button>رجوع</button></div></div>
</body></html>`;
    const f = `/tmp/dialog-fixture-stacked-${process.pid}.html`;
    writeFileSync(f, stacked);
    const data = await measure('file://' + f, 390);
    arm(
      'topmost panel',
      data.panelText === 'صنف أقل من تكلفته',
      `scored «${data.panelText}»; the first panel on the page is «الدفع»`,
    );
  }

  // (c) a panel left open by step 1 made a row pass after step 2 could not find its control.
  {
    const f = `/tmp/dialog-fixture-missing-${process.pid}.html`;
    writeFileSync(
      f,
      `<!doctype html><html dir="rtl" lang="ar"><body style="margin:0" data-open-missing="dialog=[a] -> [b]: step 2/2 ([b]): no visible, enabled trigger matched">
<div role="dialog" style="position:fixed;top:60px;left:0;right:0;height:400px;background:#fff"><h2>الدفع</h2>
<div data-dialog-actions style="position:absolute;bottom:0;left:0;right:0"><button>إتمام البيع</button></div></div>
</body></html>`,
    );
    const data = await measure('file://' + f, 390);
    const withMissing = verdictOf(data);
    const control = verdictOf({ ...data, missing: null });
    arm(
      'unwalked steps',
      withMissing.verdict === 'FAIL' && control.verdict === 'PASS',
      `with the harness's own missing-step note the row is ${withMissing.verdict} (${withMissing.why}); without it the same panel is ${control.verdict}, which is the green this arm removes`,
    );
  }

  // (d) a row inherited the previous row's device state.
  {
    const setter = `/tmp/dialog-fixture-store-${process.pid}.html`;
    const reader = `/tmp/dialog-fixture-read-${process.pid}.html`;
    writeFileSync(
      setter,
      `<!doctype html><html dir="rtl" lang="ar"><body style="margin:0"><script>localStorage.setItem('probe','left-by-the-previous-row')</script>
<div role="dialog" style="position:fixed;top:60px;left:0;right:0;height:400px;background:#fff"><h2>الدفع</h2>
<div data-dialog-actions style="position:absolute;bottom:0;left:0;right:0"><button>إتمام البيع</button></div></div>
</body></html>`,
    );
    writeFileSync(
      reader,
      `<!doctype html><html dir="rtl" lang="ar"><body style="margin:0"><div role="dialog" style="position:fixed;top:60px;left:0;right:0;height:400px;background:#fff">
<h2 id="h">الدفع</h2><div data-dialog-actions style="position:absolute;bottom:0;left:0;right:0"><button>إتمام البيع</button></div></div>
<script>document.getElementById('h').textContent = 'الدفع ' + (localStorage.getItem('probe') ?? 'clean')</script>
</body></html>`,
    );
    await measure('file://' + setter, 390);
    const persisted = await send(
      'Runtime.evaluate',
      { expression: "localStorage.getItem('probe')", returnByValue: true },
      S,
    );
    const control = persisted.result.result.value;
    const data = await measure('file://' + reader, 390);
    arm(
      'device state between rows',
      control === 'left-by-the-previous-row' && /clean$/.test(data.panelText ?? ''),
      `the previous row's key survives navigation in this browser (${control === 'left-by-the-previous-row' ? 'yes' : 'no, so this arm cannot fail'}) and the next row starts ${/clean$/.test(data.panelText ?? '') ? 'clean' : `with it: «${data.panelText}»`}`,
    );
  }

  chrome.kill('SIGKILL');
  console.log(
    bad === 0
      ? `self-test PASS  ${Object.keys(fixtures).length} verdict fixture(s) and 5 arm(s)`
      : `self-test FAIL  ${bad} of ${Object.keys(fixtures).length + 5}`,
  );
  process.exit(bad === 0 ? 0 : 1);
}

let pass = 0;
const judgedRows = [];
let fail = 0;
let notRun = 0;
console.log(
  `dialog reach: ${declared.length} declared dialog(s), ${callSites} Modal call site(s) in apps/web/src, action bar = ${BAR}`,
);
// THE RATCHET THE NOTE PROMISED. `undeclared` may only fall: more than the baseline fails and names the new
// ones, fewer fails as a stale baseline that must be lowered in the same commit, equal passes. A hard zero
// would turn the tip red with work nobody can do tonight, and a red gate that cannot be closed gets bypassed -
// which teaches the fleet that red is survivable.
/* THE MATCHER, AS A PURE FUNCTION OF TWO LISTS. A call site is declared when a dialogs.json entry names its
   file and a selector that appears in that element's own opening tag; a declaration naming no call site is
   stale; two declarations naming one site is a duplicate. */
/* THE ATTRIBUTE NAMES ON ONE OPENING TAG, AS A SET. `includes` was the first version and it is a substring
   test: a declaration for [data-dialog-a] was satisfied by a site carrying data-dialog-a9 or
   data-dialog-a-extra, so renaming a site's attribute from data-dialog-receive to data-dialog-receive-v2 and
   forgetting dialogs.json left the declaration matching the renamed site - the stale case this check exists to
   catch, defeated by appending to a name. A name is a token or it is not a name. */
function attributeNames(tagText) {
  return new Set(
    [...tagText.matchAll(/(?:^|\s)([A-Za-z_][\w:.-]*)(?==|\s|\/?>|$)/g)].map((m) => m[1]),
  );
}

function matchDeclarations(sites, declarations) {
  const declaredSites = [];
  const used = new Set();
  const staleDeclarations = [];
  const duplicateDeclarations = [];
  for (const d of declarations) {
    const attr = (d.selector || '').replace(/^\[|\]$/g, '');
    const site = sites.find(
      (x) => x.file === d.file && attr && attributeNames(x.tagText).has(attr),
    );
    if (!site) {
      staleDeclarations.push(d);
      continue;
    }
    if (used.has(site)) {
      duplicateDeclarations.push({ name: d.name, site });
      continue;
    }
    used.add(site);
    declaredSites.push({ name: d.name, site });
  }
  return {
    declaredSites,
    staleDeclarations,
    duplicateDeclarations,
    undeclared: sites.length - declaredSites.length,
  };
}

const BASELINE_FILE = join(HERE, 'dialog-reach.baseline.json');
const baseline = JSON.parse(readFileSync(BASELINE_FILE, 'utf8'));
// THE BASELINE CARRIES THE LIST, NOT ONLY THE COUNT. On 24 Dec the baseline said "69 undeclared" and the tree
// said 73, and this file could print all 73 and name none of them: the four new call sites had to be found by
// diffing the 2026-12-20 tree against HEAD in git. A ratchet that can only say "four more than before" is a
// number, not a population. `files` holds the call sites per file, so a rise names the file that gained one -
// the same shape as the ruff and type ratchets, which compare per file for the same reason.
// A RISE PER FILE IS A FAILURE UNLESS A DECLARATION PAID FOR IT. This block used to fail on any per-file
// rise at all, and the baseline's own note promises the opposite: "a declared dialog spends no debt". The
// two cannot both be true - a new dialog is a new call site, so a per-file map that counts every call site
// makes declaring one a red, and the only way to satisfy it is never to declare anything. The debt is the
// UNDECLARED count; a new call site that arrives with its declaration is measured, not owed. So a rise is
// unaccounted only by the amount the declarations did not grow by, and an undeclared addition still fails on
// the total before this is consulted.
// A CALL SITE IS DECLARED WHEN A dialogs.json ENTRY NAMES ITS FILE AND ITS SELECTOR. The counting rule that
// stood here could be paid off by a declaration anywhere: a new undeclared site in one file plus one
// unrelated declaration in another returned unaccounted = 0 and both checks passed. Two numbers that can
// cancel are not a check; a name that has to match is. The count stays as a summary - a reader wants to know
// how much debt is left - but it no longer decides.
const { undeclared, staleDeclarations, duplicateDeclarations, declaredSites } = matchDeclarations(
  callSiteList,
  declared,
);
console.log(
  `  ${callSites} call site(s), ${declared.length} declared, ${undeclared} undeclared ` +
    `(${declaredSites.length} named by a declaration); baseline records ${baseline.undeclared}.`,
);
for (const site of callSiteList) {
  const named = declaredSites.find((d) => d.site === site);
  console.log(`  ${site.file}:${site.line} <${site.tag}>${named ? ` = ${named.name}` : ''}`);
}
if (staleDeclarations.length) {
  console.error(
    `\n\u2716 STALE  ${staleDeclarations.length} declaration(s) name a call site that is not there: ` +
      staleDeclarations
        .map((d) => `${d.name} (${d.file} ${d.selector || 'no selector'})`)
        .join(', ') +
      '. A declaration that names nothing is a dialog nobody is measuring, and it is how a rename becomes a silent gap.',
  );
  process.exit(1);
}
if (duplicateDeclarations.length) {
  console.error(
    `\n\u2716 DUPLICATE  ${duplicateDeclarations.length} call site(s) are named by more than one declaration: ` +
      duplicateDeclarations.map((d) => `${d.site.file}:${d.site.line}`).join(', ') +
      '. One call site, one declaration: a second name for the same element pays for nothing.',
  );
  process.exit(1);
}
if (undeclared > baseline.undeclared) {
  console.error(
    `\n\u2716 ${undeclared} undeclared call site(s), baseline records ${baseline.undeclared} - ` +
      `${undeclared - baseline.undeclared} new dialog(s) appeared with no declaration naming them. Declare each ` +
      'one in dialogs.json with its file and a selector, or the ratchet goes up - and it may not go up.',
  );
  process.exit(1);
}
if (undeclared < baseline.undeclared) {
  console.error(
    `\n\u2716 STALE  ${undeclared} undeclared call site(s), baseline says ${baseline.undeclared}. Lower it to ` +
      `${undeclared} in the same commit as the dialogs you declared: a baseline that only ever holds is a budget ` +
      'nobody is spending down.',
  );
  process.exit(3);
}

// DIALOG_ONLY=substring runs the rows whose dialog name matches, for the minute after a fix when the whole
// sweep is 144 seconds and one row is the question. IT IS NOT A VERDICT: a partial run prints PARTIAL and
// exits 4, so a filtered green can never be quoted as the gate's own.
const ONLY = process.env.DIALOG_ONLY;
const rowsToRun = ONLY
  ? declared.filter((d) => `${d.page}/${d.name}`.includes(ONLY) || d.name.includes(ONLY))
  : declared;
if (ONLY) {
  console.log(
    `PARTIAL RUN  DIALOG_ONLY=${ONLY} - ${rowsToRun.length} of ${declared.length} declared dialog(s). This is not the gate's verdict; the full sweep is.`,
  );
}
for (const d of rowsToRun) {
  for (const width of WIDTHS) {
    const data = await measure(
      `file://${DIST}/page.html?theme=light&page=${d.page}&dialog=${openParam(d.open)}${d.state ? '&' + d.state : ''}`,
      width,
    );
    const v = verdictOf(data);
    // ASKED FOR ONE PAGE AND GOT ANOTHER. The fallback is the home page, so a wrong name and a wrong page are
    // the same defect seen twice; the row refuses either rather than scoring a screen nobody declared.
    if (v.verdict !== 'NOT RUN' && data.renderedPage && data.renderedPage !== d.page) {
      v.verdict = 'NOT RUN';
      v.why = `asked for page "${d.page}", the harness rendered "${data.renderedPage}" - a row that cannot say which page it measured cannot certify a dialog on it`;
    }
    // THE PANEL THE ROW ENDS ON IS PART OF THE ROW. "reached in 2 steps" is a claim about steps, not about the
    // dialog: on 2026-12-28 all six POS rows came back PASS and every one of them had scored the payment sheet,
    // which the row had opened on its way to the dialog it exists for. A row now names the heading it should end
    // on; scoring a different panel is a FAIL that says which it got, and a row that names no panel cannot
    // certify one.
    if (v.verdict !== 'NOT RUN' && !d.panel) {
      v.verdict = 'NOT RUN';
      v.why =
        'the row does not name the panel it should end on, so a panel on screen proves nothing';
    } else if (
      v.verdict !== 'NOT RUN' &&
      data.panelText &&
      data.panelText !== d.panel &&
      // A TITLE THAT CARRIES ITS SUBJECT IS STILL THE DECLARED PANEL. The lot-trace panel titles itself
      // «أين ذهبت وحدات هذه التشغيلة — LOT-2291»: the lot number is part of the title by design (one token,
      // never split), and the declaration names the panel, not the fixture's lot. So a rendered title that is
      // the declared title followed by the product's own separator and one identifier matches - and the row
      // prints what it matched with, so the identifier is visible rather than absorbed.
      !new RegExp(`^${d.panel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')} — \\S+$`).test(data.panelText)
    ) {
      v.verdict = 'FAIL';
      v.why = `scored the panel «${data.panelText}», and this row declares «${d.panel}»`;
    }
    if (v.verdict === 'PASS') pass++;
    else if (v.verdict === 'FAIL') fail++;
    else notRun++;
    // EVERY DECLARED ROW GOES INTO THE RECORD, judged or not, so the shared predicate can decide the verdict
    // instead of this gate deciding it by counting. A NOT RUN row carries no scope here: `why` says what the
    // probe saw, and the finding behind it - the trigger does not exist on this screen at this width - is not
    // the same sentence as "this row is out of scope". Until a row has a declared scope it refuses.
    judgedRows.push({
      id: `${d.name}@${width}`,
      verdict: v.verdict === 'PASS' ? 'pass' : v.verdict === 'FAIL' ? 'fail' : 'not-run',
      scope: DECLARED_SCOPES[`${d.name}@${width}`],
    });
    const panel = data.panel
      ? `panel «${data.panelText}» ${data.panel.top}-${data.panel.bottom} of ${data.vh}, bar ${data.bar ? `${v.actions} action(s)` : 'undeclared'}, ${v.others} field-level control(s) not scored, reached in ${data.steps ?? '?'} step(s)`
      : 'no panel';
    console.log(
      `  ${d.name} @${width}: ${v.verdict} - ${v.why || 'every declared action is inside the panel and the viewport'} (${panel})`,
    );
    for (const a of v.offenders ?? [])
      console.log(`      «${a.label}» y=${a.top}-${a.bottom}${a.disabled ? ' (disabled)' : ''}`);
  }
}

chrome.kill('SIGKILL');
const rows = declared.length * WIDTHS.length;
// ONE VERDICT, PRINTED AND RETURNED, AND NOW IT COMES FROM THE SHARED PREDICATE. This gate used to decide by
// counting: `fail > 0 ? FAIL : pass === 0 ? NOT RUN : PASS`, which printed PASS over 14 unjudged rows while
// check:bidi refused on the same fact. assertJudged is the one rule both use, and it refuses a declared row
// that was neither judged nor scoped out with a reason.
const judged = assertJudged({ gate: 'check:dialog-reach', rows: judgedRows });
console.log(judged.line);
const overall = judged.ok ? 'PASS' : fail > 0 ? 'FAIL' : 'NOT JUDGED';
console.log(
  `${overall}  ${pass} passed, ${fail} failed, ${notRun} not run of ${rows} row(s) over ${declared.length} declared dialog(s) and ${WIDTHS.length} width(s), ${callSites} call sites - ${faceLine}`,
);
process.exit(overall === 'PASS' ? 0 : overall === 'FAIL' ? 1 : 2);
