// Icon-side gate: every icon-and-label pair must declare where its icon sits,
// and the declared side must be where it renders. Arabic makes this a real
// defect and not a preference: the inline start is the right edge, so an icon
// written after its label lands on the wrong side and the pair reads backwards.
//
// Two ways it fails, and both are counted:
//   1. a pair declares a side and renders the other one - always a failure;
//   2. a pair declares nothing - a failure once the ratchet for the page and
//      width is reached, so the list can only fall.
// A pair that declares nothing is not a pass: it is a control nobody has
//
// AN EXCLUSION HAS TO ACTUALLY EXCLUDE, AND A REFUSAL HAS TO ACTUALLY REFUSE. `settings@390` was
// declared excluded and stayed red for another pass, because the declaration only bypassed the
// nothing-measured counter and the state floor below it still failed the row. A declaration the code
// does not read is a comment; when you add one, run the gate and watch the row it was meant to clear.
//
// That happened twice, so it is a pattern rather than an incident: the second time was a chrome-only
// row, which is a separate branch in this file and had never consulted the exclusions at all. ANYTHING
// THAT CAN BE DECLARED HAS TO BE ABLE TO STOP SOMETHING, OR IT IS A COMMENT - and every branch that
// can fail a row is a place a declaration has to be read.
// decided about yet, and the decision is what makes the rendering checkable.
//
// Coverage is reported, not assumed. A page/width row where no pair renders is
// printed as NOT MEASURED: the shell collapses its navigation at narrow widths, so
// the same page can have ten pairs at 1440 and none at 390 without anything being
// wrong. A row that only counts chrome pairs is labelled, because the page body
// was not measured there either.
//
// Usage: node harness/check-icons.mjs [page...] [--widths 1440,390] [--update]
// Defaults: every page the shell entry can render, at both widths. ICON_CHECK_PLANT=1
// appends one pair that declares leading and paints trailing, so the gate can be
// seen going red for the reason it exists.
import { requireProductFace } from './font-guard.mjs';
import { spawn } from 'node:child_process';
import { assertFreshBundle } from './bundle-fresh.mjs';
import { ledger } from './not-measured.mjs';

assertFreshBundle();
import { existsSync, readFileSync, writeFileSync } from 'node:fs';

import { ICON_ORDER_EXPR } from './probes.mjs';
import { measuredOn } from './measured-on.mjs';
import { attachFetch } from './net.mjs';

let faceChecked = false;
let faceLine = '';
const RATCHET_FILE = 'harness/icon-order.ratchet.json';

const argv = process.argv.slice(2);
const update = argv.includes('--update');
const widthArg = argv.indexOf('--widths');
const widths = (widthArg === -1 ? '1440,390' : argv[widthArg + 1]).split(',').map((n) => n.trim());
const pages = argv.filter((a, i) => !a.startsWith('--') && (widthArg === -1 || i !== widthArg + 1));
// The pages the harness entry can render inside the real shell. A page the entry
// does not know would render nothing, and a sweep over nothing reads as a pass.
const PAGES = pages.length ? pages : ['home', 'pos', 'catalog', 'settings', 'design'];

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// The states this gate reaches, per page. One state per page is a sample of the default
// screen: a popover, a dialog or a drawer carries icon-and-label pairs the page does not,
// and nothing here looked at them. `min` is a floor - a state that measures nothing prints
// NOT MEASURED rather than a green row, and a state that measures less than its floor is a
// finding, because the next step is zero while the row still reads as a pass.
const STATES = {
  pos: [
    { name: 'cart', suffix: '&cart=1', min: 3 },
    {
      name: 'results',
      suffix:
        '&cart=1&type=%5Bdata-pos-scan%5D%7C%D8%A8%D8%A7%D8%B1%D8%A7%D8%B3%D9%8A%D8%AA%D8%A7%D9%85%D9%88%D9%84',
      min: 3,
    },
    {
      name: 'alternatives',
      suffix: '&cart=1&click=%5Bdata-pos-alternatives-open%5D',
      min: 3,
    },
  ],
};

// A page with no icon pair at a width is a fact the row already prints as NOT MEASURED, not
// a regression: a floor there would fail a page for having nothing to show. Floors go only on
// states whose content was counted.
const statesFor = (page) => STATES[page] ?? [{ name: 'default', suffix: '', min: 0 }];

async function measure(page, W, H, state = { suffix: '', name: 'default' }) {
  const PORT = 9350 + Math.floor(Math.random() * 40);
  const chrome = spawn(
    process.env.CHROME ?? '/usr/bin/google-chrome-stable',
    [
      '--headless=new',
      '--no-sandbox',
      '--disable-gpu',
      '--disable-dev-shm-usage',
      `--remote-debugging-port=${PORT}`,
      `--window-size=${W},${H}`,
      // The POS screen is reviewed with a sale on it, so the sweep asks for the
      // same screen the round captures: an empty sale is a different page.
      `file:///tmp/harness/dist/page.html?theme=light&page=${page}${state.suffix}`,
    ],
    { stdio: 'ignore' },
  );
  let ws;
  let id = 0;
  const pending = new Map();
  const send = (method, params = {}) =>
    new Promise((resolve) => {
      const mine = ++id;
      pending.set(mine, resolve);
      ws.send(JSON.stringify({ id: mine, method, params }));
    });

  for (let i = 0; i < 60; i += 1) {
    try {
      const list = await (await attachFetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const target = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
      if (target) {
        ws = new WebSocket(target.webSocketDebuggerUrl);
        break;
      }
    } catch {
      // chrome is not listening yet; keep polling until the deadline
    }
    await sleep(250);
  }
  if (!ws) {
    chrome.kill();
    return { error: 'no chrome target' };
  }
  await new Promise((r) => ws.addEventListener('open', r));
  ws.addEventListener('message', (event) => {
    const message = JSON.parse(event.data);
    if (message.id && pending.has(message.id)) {
      pending.get(message.id)(message.result);
      pending.delete(message.id);
    }
  });
  await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', {
    width: Number(W),
    height: Number(H),
    deviceScaleFactor: 1,
    mobile: false,
  });
  await sleep(1800);
  // THE FACE COMES BEFORE ANY TEXT IS JUDGED. Both gates here decide a verdict from what a glyph looks
  // like, and a glyph from a fallback face is a different glyph.
  if (!faceChecked) {
    const faceEvaluate = async (expression) => {
      const r = await send('Runtime.evaluate', {
        expression,
        returnByValue: true,
        awaitPromise: true,
      });
      return r?.result?.value ?? r?.result?.result?.value ?? '';
    };
    faceLine = await requireProductFace(faceEvaluate, 'icons');
    faceChecked = true;
  }

  // A negative control, so the check can be proved to fire: ICON_CHECK_PLANT=1
  // appends one pair that declares its icon leading and paints it trailing. A
  // check that finds zero because it is broken is worse than no check.
  if (process.env.ICON_CHECK_PLANT === '1' || process.env.ICON_CHECK_PLANT === 'undeclared') {
    const plantSlot =
      process.env.ICON_CHECK_PLANT === 'undeclared'
        ? ''
        : 'a.setAttribute("data-icon-slot", "start");';
    await send('Runtime.evaluate', {
      expression: `(() => {
        const a = document.createElement('a');
        ${plantSlot}
        a.style.cssText = 'display:flex;align-items:center;gap:8px;width:200px';
        a.innerHTML = '<span data-icon-slot-label>عنصر تحكم مقلوب</span><svg width="16" height="16"></svg>';
        document.body.appendChild(a);
      })()`,
    });
    await sleep(200);
  }

  // In a right-to-left document the inline start is the RIGHT edge. The check
  // asks where the icon's centre is relative to the label's, so it does not care
  // how the pair was built - only where it painted.
  // The label is measured from its text, not from a wrapper: a control may put
  // its words in a span, in a bare text node, or in both. Comparing the icon's
  // centre with the label text's own box is what "the icon sits before its
  // label" means on screen, and it does not care how the markup was written.
  const EXPR = ICON_ORDER_EXPR;

  const result = await send('Runtime.evaluate', { expression: EXPR, returnByValue: true });
  chrome.kill();
  if (!result.result?.value) return { error: 'no measurement' };
  return JSON.parse(result.result.value);
}

const ratchet = existsSync(RATCHET_FILE) ? JSON.parse(readFileSync(RATCHET_FILE, 'utf8')) : {};
const next = {};
let failures = 0;
// THE THIRD STATE, COUNTED SEPARATELY FROM THE OTHER TWO. A row whose browser never attached is NOT
// MEASURED, not red: the register has three states and a gate that could not run must never print as
// either of the others.
let unattachedRows = 0;
const unattachedRowNames = [];
let totalPairs = 0;
let totalUndeclared = 0;
// Rows where the gate counted nothing, so a green result there is not evidence
// about icon sides. Reported separately because "0 pairs, 0 wrong" and "0 pairs,
// nothing to be wrong" print the same number and mean opposite things.
// A row that measured nothing refuses the gate; a row may be excluded only by a declaration here.
// A DECLARATION IS A CLAIM A READER CAN ARGUE WITH, AND IT COVERS THE FLOOR TOO. A row below its floor
// either has pairs to measure, or says why the floor does not apply at that width and what a reader should
// conclude instead. The floor is part of the same rule as the empty row: a number quietly lowered is not a
// measurement, and a pair invented to satisfy a floor is not a screen. The waiver below is read by the
// floor check and applies ONLY to a row declared here, so a declaration cannot silence a row that did
// measure something and came out wrong.
const EXCLUSIONS = new Map([
  [
    'pos/cart:390',
    'the POS body at 390 renders no icon-and-label pair, and the shell collapses its navigation into one ' +
      'menu button there, so a floor of three measures a surface this screen does not have at that width; ' +
      'what a reader should conclude is that icon sides in the POS body are UNMEASURED at 390, not that ' +
      'they are right',
  ],
  [
    'pos/results:390',
    'the POS body at 390 renders no icon-and-label pair, and the shell collapses its navigation into one ' +
      'menu button there, so a floor of three measures a surface this screen does not have at that width; ' +
      'what a reader should conclude is that icon sides in the POS body are UNMEASURED at 390, not that ' +
      'they are right',
  ],
  [
    'pos/cart:1440',
    'the POS body renders no icon-and-label pair at 1440 because its controls are text buttons with no ' +
      "icon, so this row measures the shell's chrome and nothing of the screen; what a reader should " +
      'conclude is that icon sides in the POS body are UNMEASURED at 1440, not that they are right. ' +
      'WHETHER THOSE BODY CONTROLS SHOULD CARRY ICONS AT ALL IS AN OPEN DESIGN QUESTION for the POS ' +
      'rounds and the judges to score: if the answer is yes these rows become measurable by ' +
      'construction and this declaration comes out, and if the answer is no it is the permanent ' +
      'correct state',
  ],
  [
    'pos/results:1440',
    'the POS body renders no icon-and-label pair at 1440 because its controls are text buttons with no ' +
      "icon, so this row measures the shell's chrome and nothing of the screen; what a reader should " +
      'conclude is that icon sides in the POS body are UNMEASURED at 1440, not that they are right. ' +
      'WHETHER THOSE BODY CONTROLS SHOULD CARRY ICONS AT ALL IS AN OPEN DESIGN QUESTION for the POS ' +
      'rounds and the judges to score: if the answer is yes these rows become measurable by ' +
      'construction and this declaration comes out, and if the answer is no it is the permanent ' +
      'correct state',
  ],
  [
    'pos/alternatives:1440',
    'the POS body renders no icon-and-label pair at 1440 because its controls are text buttons with no ' +
      "icon, so this row measures the shell's chrome and nothing of the screen; what a reader should " +
      'conclude is that icon sides in the POS body are UNMEASURED at 1440, not that they are right. ' +
      'WHETHER THOSE BODY CONTROLS SHOULD CARRY ICONS AT ALL IS AN OPEN DESIGN QUESTION for the POS ' +
      'rounds and the judges to score: if the answer is yes these rows become measurable by ' +
      'construction and this declaration comes out, and if the answer is no it is the permanent ' +
      'correct state',
  ],
  [
    'pos/alternatives:390',
    'the POS body at 390 renders no icon-and-label pair, and the shell collapses its navigation into one ' +
      'menu button there, so a floor of three measures a surface this screen does not have at that width; ' +
      'what a reader should conclude is that icon sides in the POS body are UNMEASURED at 390, not that ' +
      'they are right',
  ],
]);
const unmeasured = ledger(EXCLUSIONS, 'page-state-width');
let emptyRows = 0;
// THE ROWS THEMSELVES, NOT ONLY HOW MANY. A count of rows that measured nothing tells a reader the
// gate is red and refuses to say which screen; the names are the work.
const emptyRowNames = [];
const chromeOnlyRowNames = [];
console.log(measuredOn('icons'));
let excludedRows = 0;
let chromeOnlyRows = 0;
let floorWaivedRows = 0;

for (const page of PAGES) {
  for (const W of widths) {
    for (const state of statesFor(page)) {
      const data = await measure(page, W, 900, state);
      if (data.error) {
        console.log(`${page} at ${W}px: ${data.error}`);
        // A BROWSER THAT DID NOT ATTACH IS NOT A FAILING PAGE. This counted every error as a failure, so a
        // cold runner whose chrome never opened its DevTools port produced a red about icon sides on a page
        // nothing had looked at - the same shape check-capture-mode and check-contrast-rendered were fixed
        // for on 29 Dec 2026 (commit 2cc4cc8), arriving here by the other branch. "no chrome target" is an
        // environment fact; "no measurement" means the page rendered and the probe read nothing, which is a
        // finding about the page. They are counted apart, and an unattached row makes this gate NOT MEASURED
        // rather than red - unless something else is genuinely red, which outranks it.
        if (data.error === 'no chrome target') {
          unattachedRows += 1;
          unattachedRowNames.push(`${page} at ${W}px`);
        } else {
          failures += 1;
        }
        continue;
      }
      // The default state keeps its existing ratchet key so the recorded tolerances stay
      // attached to the row they were chosen for; a new state starts at zero tolerated.
      const key =
        state.name === 'default' || state.name === 'cart'
          ? `${page}@${W}`
          : `${page}/${state.name}@${W}`;
      const wrong = data.declaredStart.length + data.declaredEnd.length;
      const allowed = ratchet[key] ?? 0;
      const undeclared = data.undeclared.length;
      next[key] = Math.min(allowed, undeclared);
      totalPairs += data.pairs;
      totalUndeclared += undeclared;
      // Where the pairs came from, because it changes what the row proves: at 390 the
      // shell collapses its navigation into one menu button, so a page whose only
      // pairs are chrome reports zero and has been measured on nothing.
      const chrome = data.all.filter((row) => row.inHeader).length;
      const body = data.pairs - chrome;
      const rowKey = `${page}/${state.name}:${W}`;
      const declaredWhy = unmeasured.excluded(rowKey) ? EXCLUSIONS.get(rowKey) : null;
      const belowFloor = Boolean(state.min) && data.pairs < state.min;
      // ONLY A DECLARED ROW MAY HAVE ITS FLOOR WAIVED, and the waiver is printed with the row so a reader
      // sees the number that was not met and the reason it does not apply, in the same breath.
      const floorWaived = belowFloor && declaredWhy !== null;
      console.log(
        `${page}/${state.name} at ${W}px, direction ${data.rtl ? 'rtl' : 'ltr'}, pairs ${data.pairs} (chrome ${chrome}, body ${body})` +
          (state.min
            ? ` (floor ${state.min}${
                belowFloor ? ` - BELOW FLOOR${floorWaived ? ', waived by declaration' : ''}` : ''
              })`
            : ''),
      );
      if (belowFloor) {
        if (floorWaived) floorWaivedRows += 1;
        else failures += 1;
      }
      if (data.pairs === 0 && declaredWhy !== null) {
        excludedRows += 1;
        console.log(`  excluded by declaration: ${declaredWhy}`);
      } else if (data.pairs === 0) {
        emptyRows += 1;
        emptyRowNames.push(`${page}/${state.name} @${W}`);
        console.log(
          '  NOT MEASURED at this width: no icon-and-label pair renders here, so this row says nothing about icon sides',
        );
      } else if (body === 0 && declaredWhy !== null) {
        // THE THIRD BRANCH THAT CAN FAIL A ROW HAS TO READ THE DECLARATION TOO. The chrome-only row was
        // declared and stayed red, which is the same defect this file's header records twice: a branch that
        // can fail a row but does not consult the exclusion list turns a declaration into a comment.
        excludedRows += 1;
        console.log(`  excluded by declaration: ${declaredWhy}`);
      } else if (body === 0) {
        chromeOnlyRows += 1;
        chromeOnlyRowNames.push(`${page}/${state.name} @${W}`);
        console.log(
          '  chrome only: every pair here is in the header or nav, so the page body was not measured',
        );
      }
      console.log(`  declared leading, rendered trailing: ${data.declaredStart.length}`);
      for (const row of data.declaredStart.slice(0, 10)) console.log(`    ${row.text}`);
      console.log(`  declared trailing, rendered leading: ${data.declaredEnd.length}`);
      for (const row of data.declaredEnd.slice(0, 10)) console.log(`    ${row.text}`);
      console.log(`  no declared side: ${undeclared} (ratchet ${allowed})`);
      for (const row of data.undeclared.slice(0, 12)) console.log(`    ${row.text}`);
      if (wrong > 0) failures += 1;
      if (undeclared > allowed) failures += 1;
      if (argv.includes('--list')) {
        for (const row of data.all)
          console.log(
            `    [${row.inHeader ? 'chrome' : 'body'}] ${row.text} icon ${row.iconAtStart ? 'start' : 'trailing'} declared ${row.declared ?? 'none'}`,
          );
      }
    }
  }
}

if (update) {
  writeFileSync(RATCHET_FILE, `${JSON.stringify(next, null, 2)}\n`);
  console.log(`ratchet written to ${RATCHET_FILE}`);
}

console.log(
  `pairs checked ${totalPairs}, pairs with no declared side ${totalUndeclared}, rows excluded by declaration ${excludedRows}, floors waived by declaration ${floorWaivedRows} - ${faceLine}`,
);
unmeasured.print();
if (emptyRows > 0 || chromeOnlyRows > 0) {
  // A ROW THAT MEASURES NOTHING IS NOT A PASS AND NOT SILENCE. It must either measure something or be
  // declared with the reason it cannot - and until it is, the gate says which row and why it is red, in
  // a FAIL line the register can read. It used to print a count and exit 1, so the register recorded
  // "exited 1 ... WITHOUT A REASON - it printed no FAIL line" and nobody could start.
  console.log(
    `FAIL  ${emptyRows + chromeOnlyRows} page/width row(s) measured nothing: ${emptyRows} where no pair rendered, ${chromeOnlyRows} where every pair was chrome`,
  );
  for (const row of emptyRowNames) console.log(`  no pair rendered: ${row}`);
  for (const row of chromeOnlyRowNames) console.log(`  every pair was chrome: ${row}`);
  console.log(
    "  declare each row in the gate's exclusion list with its reason, or make it measure something: an undeclared empty row is a screen nobody has looked at",
  );
}
// NOT MEASURED IS ITS OWN EXIT CODE, AND IT OUTRANKS NOTHING. A red row is a finding about the tree and
// exits 1; rows that measured nothing are red unless declared; and a run in which the browser never attached
// (or in which not one pair was measured at all) has not looked, so it exits 78 - the register's NOT
// MEASURED - and names what it could not see. Before this line, a sweep whose every row failed to attach
// printed "pairs checked 0" and exited 0, which is a gate reporting success over zero pixels.
if (unattachedRows > 0) {
  console.log(
    `NOT RUN  ${unattachedRows} row(s) could not attach to a browser: ${unattachedRowNames.join(', ')} - ` +
      'this gate measured no icon side there, and a missing browser is not a finding about the page (exit 78)',
  );
}
if (failures > 0 || emptyRows > 0 || chromeOnlyRows > 0) {
  process.exit(1);
}
if (unattachedRows > 0 || totalPairs === 0) {
  if (totalPairs === 0) {
    console.log(
      'NOT RUN  not one icon-and-label pair was measured: this run has no subject, which is not a pass (exit 78)',
    );
  }
  process.exit(78);
}
process.exit(0);
