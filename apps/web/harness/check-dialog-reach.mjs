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
import { FACE_EXPR, faceSentence, requireProductFace } from './font-guard.mjs';
import { spawn } from 'node:child_process';
import { readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { checkBundleFresh } from './bundle-fresh.mjs';
import { dirname, join, relative, resolve } from 'node:path';

let faceChecked = false;
let faceLine = '';
const HERE = dirname(fileURLToPath(import.meta.url));
const APP = resolve(HERE, '..');
const DIST = process.env.HARNESS_DIST || '/tmp/harness/dist';
const CHROME = process.env.CHROME || '/usr/bin/google-chrome-stable';
const WIDTHS = [320, 390];
const BAR = '[data-dialog-actions]';
const declared = JSON.parse(readFileSync(join(HERE, 'dialogs.json'), 'utf8')).dialogs;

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
    out.push({ file: relative(APP, f), line, tag: m[1] });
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
  const panel = document.querySelector('[role="dialog"]');
  if (!panel) return JSON.stringify({ ...pageInfo, missing: document.body.getAttribute('data-open-missing'), done: document.body.getAttribute('data-open-done') });
  const pr = panel.getBoundingClientRect();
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

// THE FIRST PARAMETER IS THE URL, NOT THE SESSION. It was named `target` and used as both, so every self-test
// fixture navigated to the session id and measured about:blank - the self-test's own first run, failing for its
// own reason. The session is the third parameter and defaults to the one target this run opens.
const measure = async (url, width, session = S) => {
  await send(
    'Emulation.setDeviceMetricsOverride',
    { width, height: 844, deviceScaleFactor: 1, mobile: width < 500 },
    session,
  );
  await send('Page.navigate', { url }, session);
  await wait(4200);
  if (!faceChecked) {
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
  chrome.kill('SIGKILL');
  console.log(
    bad === 0
      ? `self-test PASS  ${Object.keys(fixtures).length} fixture(s), all four arms`
      : `self-test FAIL  ${bad} of ${Object.keys(fixtures).length}`,
  );
  process.exit(bad === 0 ? 0 : 1);
}

let pass = 0;
let fail = 0;
let notRun = 0;
console.log(
  `dialog reach: ${declared.length} declared dialog(s), ${callSites} Modal call site(s) in apps/web/src, action bar = ${BAR}`,
);
// THE RATCHET THE NOTE PROMISED. `undeclared` may only fall: more than the baseline fails and names the new
// ones, fewer fails as a stale baseline that must be lowered in the same commit, equal passes. A hard zero
// would turn the tip red with work nobody can do tonight, and a red gate that cannot be closed gets bypassed -
// which teaches the fleet that red is survivable.
const BASELINE_FILE = join(HERE, 'dialog-reach.baseline.json');
const baseline = JSON.parse(readFileSync(BASELINE_FILE, 'utf8'));
const undeclared = callSites - declared.length;
// THE BASELINE CARRIES THE LIST, NOT ONLY THE COUNT. On 24 Dec the baseline said "69 undeclared" and the tree
// said 73, and this file could print all 73 and name none of them: the four new call sites had to be found by
// diffing the 2026-12-20 tree against HEAD in git. A ratchet that can only say "four more than before" is a
// number, not a population. `files` holds the call sites per file, so a rise names the file that gained one -
// the same shape as the ruff and type ratchets, which compare per file for the same reason.
const byFile = callSiteList.reduce((acc, s) => {
  acc[s.file] = (acc[s.file] ?? 0) + 1;
  return acc;
}, {});
const baselineFiles = baseline.files ?? {};
const roseFiles = Object.entries(byFile).filter(([file, n]) => n > (baselineFiles[file] ?? 0));
const fellFiles = Object.entries(byFile).filter(([file, n]) => n < (baselineFiles[file] ?? 0));
console.log(
  `  ${callSites} call site(s), ${declared.length} declared, ${undeclared} undeclared; baseline allows ${baseline.undeclared}. ` +
    'Every call site is listed below - a declared dialog is one of these, and matching them automatically would ' +
    'be a guess about which entry owns which site.',
);
for (const site of callSiteList) console.log(`  ${site.file}:${site.line} <${site.tag}>`);
if (undeclared > baseline.undeclared || roseFiles.length > 0) {
  console.error(
    `\n✖ ${undeclared} undeclared call site(s), baseline allows ${baseline.undeclared}. ${undeclared - baseline.undeclared} new ` +
      'dialog(s) appeared without a reach assertion. Declare each one in dialogs.json or the ratchet goes up - and ' +
      'it may not go up.',
  );
  for (const [file, n] of roseFiles) {
    console.error(
      `    ${file}: ${n} call site(s), baseline ${baselineFiles[file] ?? 0} - ${n - (baselineFiles[file] ?? 0)} new`,
    );
  }
  process.exit(1);
}
if (undeclared < baseline.undeclared) {
  console.error(
    `\n✖ STALE  ${undeclared} undeclared call site(s), baseline says ${baseline.undeclared}. Lower it to ${undeclared} in the ` +
      'same commit as the dialogs you declared: a baseline that only ever holds is a budget nobody is spending down.',
  );
  for (const [file, n] of fellFiles) {
    console.error(`    ${file}: ${n} call site(s), baseline ${baselineFiles[file] ?? 0}`);
  }
  process.exit(3);
}

for (const d of declared) {
  for (const width of WIDTHS) {
    const data = await measure(
      `file://${DIST}/page.html?theme=light&page=${d.page}&dialog=${encodeURIComponent(d.open)}${d.state ? '&' + d.state : ''}`,
      width,
    );
    const v = verdictOf(data);
    // ASKED FOR ONE PAGE AND GOT ANOTHER. The fallback is the home page, so a wrong name and a wrong page are
    // the same defect seen twice; the row refuses either rather than scoring a screen nobody declared.
    if (v.verdict !== 'NOT RUN' && data.renderedPage && data.renderedPage !== d.page) {
      v.verdict = 'NOT RUN';
      v.why = `asked for page "${d.page}", the harness rendered "${data.renderedPage}" - a row that cannot say which page it measured cannot certify a dialog on it`;
    }
    if (v.verdict === 'PASS') pass++;
    else if (v.verdict === 'FAIL') fail++;
    else notRun++;
    const panel = data.panel
      ? `panel ${data.panel.top}-${data.panel.bottom} of ${data.vh}, bar ${data.bar ? `${v.actions} action(s)` : 'undeclared'}, ${v.others} field-level control(s) not scored`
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
// ONE VERDICT, PRINTED AND RETURNED. A PASS with nothing measured is the two-valued-verdict defect: a stale dist
// gives "0 measured" and a log reader sees green while nothing was checked.
const overall = fail > 0 ? 'FAIL' : pass === 0 ? 'NOT RUN' : 'PASS';
console.log(
  `${overall}  ${pass} passed, ${fail} failed, ${notRun} not run of ${rows} row(s) over ${declared.length} declared dialog(s) and ${WIDTHS.length} width(s), ${callSites} call sites - ${faceLine}`,
);
process.exit(overall === 'PASS' ? 0 : overall === 'FAIL' ? 1 : 2);
