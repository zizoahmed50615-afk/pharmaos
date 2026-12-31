// Target-size gate: every control a person can hit is big enough to hit.
//
// THE RULE, with the reason, because a future reader who sees 44 and 32 with no explanation will collapse
// them to one number and be wrong in one direction or the other:
//   - below `sm` (the phone): 44x44. A thumb on a device someone holds.
//   - `sm` and up (the till): 32x32 minimum, 44 preferred for anything hit repeatedly. A pointer on a
//     desktop is not a thumb, and 44 everywhere turns a dense table into a scrolling one.
//   - under 32 at any width is a defect, whatever the viewport.
// WCAG 2.2 AA sets 24x24 as the pointer minimum and 44 as the touch figure. This product takes 32 at
// desktop because it is a till used for eight hours under time pressure.
//
// THE PREDICATE IS THE MEASUREMENT. A heading, a card or a table cell is not a pointer target, and a sweep
// that counts them teaches people to scroll past the report. The set is exactly: button, a[href], input,
// select, textarea, [role=button], [role=menuitem], [role=option], [tabindex], and a label bound to a
// control. Nothing else, however clickable it looks.
//
// THE UNIT IS THE COMPUTED BOX, NOT THE CLASS LIST. This gate exists because the tab strip carried
// `min-h-11` and then `md:min-h-0`: a static read said compliant, the box measured 19px, and it was on
// every page at every width. A check that reads class names would have passed it.
//
// THE PLANT. A gate that has only ever said "clean" cannot be told from a gate that is broken, so
// `--plant` injects a 20px button and a 44px twin. The 20px one must be flagged and the 44px one must not;
// if it is not caught the gate exits 2 rather than claiming a pass it cannot prove.
//
// PROVENANCE, because a floor calibrated against content is only true for that content:
//   fixtures  apps/web/harness/fixtures.ts  sha256 4e22dcf684e51c410c7f34939503161d86dbcea294431d23bcae24879ed2430e
//             (recompute with `sha256sum apps/web/harness/fixtures.ts`; if it changed, re-measure the
//              counts below before trusting a failure)
//   pages     the commit this gate landed in; every count below was measured on it at both widths
//   floors    measured on those two inputs. The two floors differ for the reason at the top, not by
//             accident.
//
// KNOWN REDS AT THE COMMIT THIS LANDED (a red gate may not report a NEW red without naming it):
//   inventory 21 under 44 at 390 (3 under 32), settings 9 under 44 (7 under 32), pos 2 under 44,
//   catalog 1, reports 1. These are the baseline this gate starts from; the list is the work, not a pass.
//
// Usage: node harness/check-target-size.mjs [--widths 390,1440] [--pages pos,catalog,...] [--plant]
//        node harness/check-target-size.mjs --write-baseline     (after a deliberate fix, same commit)
//
// THE VERDICT IS A RATCHET, NOT A PASS/FAIL ON ZERO. This gate reports 154 controls under the floor on the
// tree it landed on. A gate that is red from the day it exists teaches everyone to route around it, and a
// gate that cannot fail is the same failure in the other direction. So the count is declared once, with the
// sha it was measured at, and the gate compares against it: MORE than the baseline fails and names the new
// offenders, FEWER fails as a stale baseline that must be lowered in the same commit, and equal passes.
// A baseline with no sha is refused, because a number without provenance is how a defect becomes a policy.
import { requireProductFace } from './font-guard.mjs';
import { execSync, spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { assertFreshBundle } from './bundle-fresh.mjs';

import { emulateForPage } from './print-only.mjs';
import { printSections, requestedSection, sectionOfPage } from './sections.mjs';
import { attachFetch } from './net.mjs';

let faceChecked = false;
let faceLine = '';
const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
const gitValue = (args) => {
  try {
    return execSync(`git ${args}`, {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
    }).trim();
  } catch {
    return null;
  }
};
const runnerCommit = gitValue('rev-parse HEAD');
const runnerTree = gitValue('rev-parse HEAD^{tree}');
let bundleStampLine = 'harness bundle: not stamped (build.json missing)';
try {
  const stamp = JSON.parse(readFileSync(`${OUT}/build.json`, 'utf8'));
  const commit = stamp.commit ?? stamp.sourceCommit;
  const tree = stamp.tree ?? stamp.sourceTree;
  const dirty = stamp.dirty ?? stamp.sourceDirty;
  if (!commit || !tree) {
    bundleStampLine = 'harness bundle: not stamped (build.json has no Git commit/tree)';
  } else if (
    typeof stamp.renderVersion !== 'string' ||
    !stamp.renderVersion ||
    typeof dirty !== 'boolean' ||
    typeof stamp.builtAt !== 'string' ||
    !stamp.builtAt
  ) {
    bundleStampLine =
      'harness bundle: not stamped (build.json is missing renderVersion or build metadata)';
  } else {
    bundleStampLine = `harness bundle ${stamp.renderVersion} (${dirty ? 'dirty' : 'clean'}) built ${stamp.builtAt}`;
  }
} catch (error) {
  if (error.code !== 'ENOENT') {
    bundleStampLine = `harness bundle: not stamped (build.json unreadable: ${error.message})`;
  }
}
console.log(
  `gate runner: commit ${runnerCommit || 'unknown'} tree ${runnerTree || 'unknown'} | ${bundleStampLine}`,
);

assertFreshBundle();
if (!existsSync(`${OUT}/page.html`)) throw new Error('run render.mjs first to build the bundle');

const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = argv.indexOf(flag);
  return at === -1 ? fallback : argv[at + 1];
};
const WIDTHS = value('--widths', '390,1440').split(',').map(Number);
// A WIDTH OF ZERO IS NOT A NARROW SCREEN, AND IT MEASURED AS A CLEAN SWEEP. Measured 28 Dec 2026, run
// 52375716978: a workflow passed an empty --widths, Number('') became 0, and the gate swept 68 rows at a
// zero-pixel viewport, reported "68 page-state-width rows measured, 0 not measured, 0 control(s) under the
// floor", and wrote a baseline. Nothing about that run was a measurement of a screen: a viewport with no width
// has no layout, so every row's "0 under the floor" was a statement about an empty box. The refusal is here
// rather than in the caller because every caller can pass an empty flag, and the gate is what must not
// believe one.
if (!WIDTHS.length || WIDTHS.some((w) => !Number.isFinite(w) || w < 240)) {
  console.error(
    `\nREFUSING: --widths parsed to ${JSON.stringify(WIDTHS)}. A width is a viewport in pixels and the narrowest ` +
      'screen this product ships is 390; a zero or unparsable width measures an empty box and reports it as a ' +
      'clean sweep. Pass real widths: --widths 390,768,1024,1440',
  );
  process.exit(2);
}
// THE PAGE LIST IS DERIVED FROM THE ROUTE TREE, NOT HAND-WRITTEN.
//
// The hand-written list was twenty names, and four of them - prescriptions, shortages, purchases, trust - were
// not harness pages at all: ?page=<unknown> fell back to home, so this gate measured the home screen four times
// under four names and reported four clean rows. It also named no app-administration page, which is where the
// worst controls in the product are (the app-admin lane hit-tested /users by hand: 18 under 44 at 1440, 9 at
// 390). A hand-written population is a sample somebody chose, reported as the population.
//
// So: every route in src/app must appear in harness/target-size-pages.json, either mapped to the harness page
// that renders it or marked unreachable with a reason. A route that is in neither REFUSES the run, because a
// page the gate cannot see must say so rather than pass. The uncovered ones print in the verdict with their
// reasons and are never counted as clean.
const PAGES_FILE = new URL('./target-size-pages.json', import.meta.url);
const pageBook = JSON.parse(readFileSync(PAGES_FILE, 'utf8'));
const routeTree = [];
{
  const walkRoutes = (dir, prefix) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const full = `${dir}${entry.name}`;
      if (entry.isDirectory()) walkRoutes(`${full}/`, `${prefix}${entry.name}/`);
      else if (entry.name === 'page.tsx') {
        const route = `/${prefix.replace(/\(app\)\/?/g, '').replace(/\/$/, '')}`;
        routeTree.push(route === '/' ? '/' : route);
      }
    }
  };
  walkRoutes(new URL('../src/app/', import.meta.url).pathname, '');
}
const unlisted = routeTree.filter((route) => !(route in pageBook.mapping));
if (unlisted.length) {
  console.error(
    `\nREFUSING a verdict: ${unlisted.length} route(s) in src/app are not in ${PAGES_FILE.pathname}:\n  ` +
      `${unlisted.join('\n  ')}\n` +
      'A page this gate cannot see must say so rather than pass. Map each route to the harness page that renders ' +
      'it, or mark it unreachable with a reason, and the population is the product again.',
  );
  process.exit(2);
}
const derivedPages = Object.values(pageBook.mapping).filter((v) => typeof v === 'string');
const ALL_PAGES = [...new Set([...derivedPages, ...(pageBook.harness_only ?? [])])];
// A PAGE WHOSE CONTENT IS ON PAPER IS NOT ON SCREEN. receipt sits in harness_only, so every page sweep
// walked it, found nothing on the display and reported a pass - the exact failure harness/print-only.mjs
// was written for. The page list names the print-only pages now, each sweep subtracts them, and the run
// says so rather than counting an empty page as clean. render.mjs measures them under print emulation.
const PRINT_ONLY = new Set(pageBook.print_only ?? []);
const SWEEP_PAGES = ALL_PAGES.filter((page) => !PRINT_ONLY.has(page));
if (PRINT_ONLY.size) {
  console.log(
    `  print-only page(s) not swept here: ${[...PRINT_ONLY].join(', ')} - their content is not on the display; render.mjs measures them under print emulation`,
  );
}
// --pages HAS TO DO WHAT IT SAYS. It was documented in this file's own header, a lane ran --pages reports,pos
// against it, and the flag was silently ignored: the run measured all 23 pages until the command window killed
// it, and every page it never reached read as a page with nothing wrong. A run that stops early must not look
// like a run that finished, so an unknown name is refused and the plan is printed before any capture.
const requestedPages = value('--pages');
const unknownPages = requestedPages
  ? requestedPages
      .split(',')
      .map((p) => p.trim())
      .filter(Boolean)
      .filter((p) => !ALL_PAGES.includes(p))
  : [];
if (unknownPages.length) {
  console.error(
    `REFUSING: --pages named ${unknownPages.join(', ')}, which the harness does not have. Known: ${ALL_PAGES.join(', ')}`,
  );
  process.exit(2);
}
// PAGES IS THE POPULATION, MEASURED_PAGES IS THIS PASS. They were one variable, so a narrowed
// run wrote a baseline whose own `pages` field claimed a population it had never rendered - and
// the comparison against that baseline then concluded something about pages nobody had measured.
// A PRINT-ONLY PAGE IS NOT ON THE DISPLAY, SO IT IS NOT IN THE POPULATION. SWEEP_PAGES was computed at line 148
// and then never used: PAGES and MEASURED_PAGES both came from ALL_PAGES, so every sweep walked receipt and
// rxprint, found nothing (`.receipt-print` is display:none on a display) and printed "receipt: NOT MEASURED" -
// a page reported as unmeasured on every run because the subtraction that exists for it was dead code. The
// population is the sweepable pages; the print-only ones are named in the plan and measured by render.mjs under
// print emulation.
const PAGES = SWEEP_PAGES;
// A SECTION CUTS THIS SWEEP WITHOUT CHANGING IT: same widths, same pointers, same probe - only the
// page list. `--section sell` runs that section alone and prints its own line with its page and target
// counts and the sha it measured.
const SECTION = requestedSection(process.argv.slice(2));
const sectionPages = (pages) =>
  SECTION ? pages.filter((p) => sectionOfPage(p) === SECTION) : pages;
const MEASURED_PAGES = sectionPages(
  requestedPages
    ? SWEEP_PAGES.filter((p) =>
        requestedPages
          .split(',')
          .map((x) => x.trim())
          .includes(p),
      )
    : SWEEP_PAGES,
);
// A NAME THAT EXISTS BUT IS NOT ON THE DISPLAY SAYS SO. `--pages zreport` used to select nothing and report
// "an empty subject set", which reads as a typo; the page exists and is print-only, and the caller needs to know
// which of the two it hit.
const requestedPrintOnly = requestedPages
  ? requestedPages
      .split(',')
      .map((p) => p.trim())
      .filter((p) => PRINT_ONLY.has(p))
  : [];
if (MEASURED_PAGES.length === 0 && requestedPrintOnly.length) {
  console.error(
    `\nREFUSING: ${requestedPrintOnly.join(', ')} is print-only - its content is on paper, not on the display. ` +
      'render.mjs measures it under print emulation; a page sweep of it would find nothing and call that a pass.',
  );
  process.exit(2);
}
if (MEASURED_PAGES.length === 0) {
  console.error(
    'REFUSING: --pages selected no page at all - an empty subject set is not a clean tree',
  );
  process.exit(2);
}
const notCovered = Object.entries(pageBook.mapping)
  .filter(([, v]) => typeof v !== 'string')
  .map(([route, v]) => ({ route, reason: v.unreachable }));
const plant = argv.includes('--plant');
const writeBaseline = argv.includes('--write-baseline');
const BASELINE = new URL('./target-size.baseline.json', import.meta.url);

// THE FLOOR IS THE INPUT METHOD, NOT THE VIEWPORT WIDTH.
//
// It used to be `width < 640 ? 44 : 32`, and that proxy is wrong in one direction that matters: a finger on a
// 1440 tablet was measured against 32, a floor chosen for a mouse. A cheap touchscreen at 390 got the right
// floor by luck of its width. So the floor comes from the pointer - `pointer: coarse` is a finger, anything
// else is a mouse - and the mode is EMULATED AND VERIFIED rather than assumed.
//
// Measured 2026-12-19: setEmulatedMedia({features:[{name:'pointer',value:'coarse'}]}) is not honoured by this
// Chrome and both matchMedia queries read false; a touch-enabled browser reports (pointer: coarse) itself,
// which is why the coarse mode turns touch emulation on. `fine` is the default and is verified, not emulated.
// A mode the browser cannot produce is refused and its rows are not measured - a coarse row that is really a
// fine row is a floor the row did not earn.
const POINTER_MODES = (value('--pointers', 'default,coarse') || 'default,coarse').split(',');
// --explain prints every covered miss with the box that covered it. A count of covered misses is a number a
// lane cannot act on: 'covered by another element' does not say whether the covering thing is a modal that
// has to be dismissed, a sticky bar the page scrolls out from under, or a drawer somebody left open. The
// covering element, its class and where the control sat against it are the three facts that separate them.
const EXPLAIN = process.argv.includes('--explain');
// A NUMBER ABOUT A BOX IS NOT A PICTURE OF THE BOX. --shot writes the frame the measurement was taken from, so
// a fix that clears the floor can be looked at: three controls grew to 44px tonight and the arithmetic cannot
// say whether the row around them still reads as one line.
// NAMING A SHOT DIRECTORY IS ASKING FOR SHOTS. The frames were behind a --shot flag that no workflow
// passed, so HARNESS_SHOT_DIR pointed at a directory that stayed empty and an upload step reported "No
// files were found with the provided path" on the first run that tried it (52801224024, 30 Dec 2026). The
// flag is still honoured; the environment variable now counts as the same request, because a step that
// names where the pictures should go has already said it wants them.
const SHOT = process.argv.includes('--shot') || Boolean(process.env.HARNESS_SHOT_DIR);
const STATE_SUFFIX = value('--suffix', '');
// THE STATE DIMENSION: A PAGE IS NOT A SCREEN. This gate measured the screen a page OPENS on, for every page,
// at every width - so a control that only exists in the cart, in the fullscreen cart, in the search results or
// in the alternatives sheet was never measured at all, and the page it lives on was reported clean. check:bidi
// found the same hole from the other side: at 390 it refuses "pos/default and pos/cart measure identically",
// because on this gate's population the two really were the same screen.
//
// THE SUFFIXES ARE COPIED FROM check:bidi's OWN TABLE rather than invented, and that is deliberate: the two
// gates must open the same screen, or one of them is measuring a state the other never saw. The pairs are
// checked against check-bidi.mjs by test_target_size_states_match_bidi.py, so a suffix that changes there
// cannot drift here.
//
// THE REASON IS PART OF THE ROW. A state list without one is a list of names, and the next person cannot tell
// a state that was chosen from a state that was convenient. Fourteen states, in the order the parent set:
// the till's six, the exchange driver's two, the support screen's six.
const STATE_ROWS = [
  {
    page: 'pos',
    state: 'cart',
    suffix: '&cart=1',
    why: 'the cart is a different screen from the empty till: its own totals bar, its own line buttons',
  },
  {
    page: 'pos',
    state: 'customer',
    suffix: '&cart=1&open=customer',
    why: 'the customer sheet is the first thing a cashier opens on a cart, and its fields are the presses',
  },
  {
    page: 'pos',
    state: 'parked',
    suffix: '&cart=1&open=parked',
    why: 'a parked sale is what a till does between customers; its list is the press',
  },
  {
    page: 'pos',
    state: 'fullscreen',
    suffix: '&cart=1&open=fullscreen',
    why: 'the fullscreen cart hides the rail and moves every control; the row that proves it is a different screen',
  },
  {
    page: 'pos',
    state: 'results',
    suffix:
      '&cart=1&type=%5Bdata-pos-scan%5D%7C%D8%A8%D8%A7%D8%B1%D8%A7%D8%B3%D9%8A%D8%AA%D8%A7%D9%85%D9%88%D9%84',
    waitFor: '[data-pos-results]',
    why: 'the scan results panel arrives after a fetch, so it is a screen the resting page never shows',
  },
  {
    page: 'pos',
    state: 'alternatives',
    suffix: '&cart=1&open=alternatives',
    waitFor: '[data-pos-alternatives]',
    why: 'the alternatives sheet is the counter path for an out-of-stock line, and its list rows are the presses',
  },
  {
    page: 'exchange',
    state: 'figures',
    suffix: '&open=exchange',
    why: 'the exchange screen is driven open; its quantities and buttons do not exist on the returns tab it lands on',
  },
  {
    page: 'exchange',
    state: 'result',
    suffix: '&open=exchange-result',
    why: 'the exchange result is a second screen after submit, and its money figures are the thing a thumb reads',
  },
  {
    page: 'about',
    state: 'readonly',
    suffix: '&query=about-readonly',
    why: 'a read-only licence renders a different card and different actions from a licensed one',
  },
  {
    page: 'about',
    state: 'expiring',
    suffix: '&query=about-expiring',
    why: 'an expiring licence is the state that makes a support call; its actions are the presses',
  },
  {
    page: 'about',
    state: 'grace',
    suffix: '&query=about-grace',
    why: 'the grace state is the one a till sells through, and it draws its own banner over the content',
  },
  {
    page: 'about',
    state: 'mismatch',
    suffix: '&query=about-mismatch',
    why: 'a hardware mismatch adds a device block and its own actions to the same screen',
  },
  {
    page: 'about',
    state: 'read-failed',
    suffix: '&fail=/api/v1/license/status',
    why: 'a failed licence read is the state a support call arrives in, and it must still have pressable actions',
  },
  // THE RESTING SCREEN, NAMED AS THE STATE check:bidi SCORES. Its suffix is empty, so this row measures the
  // same screen as `about`'s default row - on purpose: check:bidi scores `about/licensed` as a state, and the
  // two gates must measure the same population or their numbers are about different screens. If it ever stops
  // measuring identically to the default row, one of the two is opening something the other is not.
  {
    page: 'about',
    state: 'licensed',
    suffix: '',
    why: 'the licensed device is what almost every till is, and check:bidi scores it as its own state',
  },
];
// THE TWO WIDTHS A STATE IS MEASURED AT. The state dimension is for the screens where the difference between
// states is a LAYOUT difference - 390 and 1440 are where that shows. The four widths the default rows keep are
// what catches a breakpoint regression, and a state multiplied across all four is 14 x 4 x 2 = 112 rows for a
// sweep that already takes nine minutes; the parent's lever, if CI time says so, is widths per state, not states.
const STATE_WIDTHS = [390, 1440];

// THE ROWS FOR ONE WIDTH: every page's resting screen, plus the declared states at the two widths where a
// state is a layout question. The row's own name is the unit of the ratchet, so a state that regresses cannot
// hide behind its page's total.
//
// DEFINED HERE, ABOVE THE PLAN THAT COUNTS IT. The first version of this sat beside the loop it feeds, and the
// plan's own row count called it before it existed: the sweep died with "Cannot access 'rowsFor' before
// initialization" on the line that prints the plan, which is the one line that is supposed to make a partial
// run visible. A definition and its first use have to be in that order even in a file that runs top to bottom.
const rowsFor = (width) => {
  const rows = MEASURED_PAGES.map((page) => ({ page, state: '', suffix: '', label: page }));
  if (!STATE_WIDTHS.includes(width)) return rows;
  for (const st of STATE_ROWS) {
    if (!MEASURED_PAGES.includes(st.page)) continue;
    rows.push({
      page: st.page,
      state: st.state,
      suffix: st.suffix,
      waitFor: st.waitFor,
      why: st.why,
      label: `${st.page}/${st.state}`,
    });
  }
  return rows;
};

// THE FLOOR IS THE POINTER, AND BOTH POINTERS ARE THE CUSTOMER'S MACHINE. 44 is a finger on a touchscreen till;
// 36 is a mouse on the same till with no touchscreen. The old default was 32 - a number from nowhere, applied to
// an arm whose pointer this Chrome did not even report ("pointer rule in effect: NONE"), so the 36 floor has
// never been enforced anywhere in this product. Chrome's own headless default is `pointer: none`; the launch
// flags below give it a mouse, which is what a desktop till has.
const floorFor = (pointer) => (pointer === 'coarse' ? 44 : 36);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PORT = 9600 + Math.floor(Math.random() * 60);
const chrome = spawn(
  process.env.CHROME ?? '/usr/bin/google-chrome-stable',
  [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    `--remote-debugging-port=${PORT}`,
    '--window-size=1440,1000',
    // A BROWSER WITH NO POINTER MEASURES A MACHINE NOBODY USES. Headless Chrome reports pointer: none and
    // hover: none, so the default arm matched neither pointer rule and fell to a floor of 32 that no product
    // rule ever chose. primaryPointerType 4 = fine, primaryHoverType 2 = hover: this is a desktop with a mouse.
    '--blink-settings=primaryPointerType=4,availablePointerTypes=4,primaryHoverType=2,availableHoverTypes=2',
    'about:blank',
  ],
  { stdio: 'ignore' },
);
let ws;
for (let i = 0; i < 90; i += 1) {
  try {
    const list = await (await attachFetch(`http://127.0.0.1:${PORT}/json/list`)).json();
    const target = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
    if (target) {
      ws = new WebSocket(target.webSocketDebuggerUrl);
      break;
    }
  } catch {
    /* chrome is not listening yet */
  }
  await sleep(200);
}
if (!ws) {
  chrome.kill();
  throw new Error('no chrome target');
}
let id = 0;
const pending = new Map();
const SHOT_DIR = process.env.HARNESS_SHOT_DIR ?? '/downloads/runs/gate-shots';
const send = (method, params = {}) =>
  new Promise((resolve) => {
    const mine = ++id;
    pending.set(mine, resolve);
    ws.send(JSON.stringify({ id: mine, method, params }));
  });
await new Promise((r) => ws.addEventListener('open', r));
ws.addEventListener('message', (event) => {
  const message = JSON.parse(event.data);
  if (message.id && pending.has(message.id)) {
    pending.get(message.id)(message.result);
    pending.delete(message.id);
  }
});
await send('Runtime.enable');
await send('Page.enable');

const PROBE = (floor, explain = false) => `(() => {
  // THE POPULATION WAS "BUTTONS AND LINKS", NOT "CONTROLS". A <summary> is focusable and pressable by the
  // browser, carries no tabindex attribute and is not a button, so the e-invoice backlog's «اعرض القائمة»
  // disclosure - 308x19 at 390 and 1246x19 at 1440 - was invisible to every run of this gate. The same hole
  // held [role=link], [role=tab], [role=switch], [role=checkbox] and contenteditable. A gate whose predicate is
  // narrower than its name reports a smaller number that reads like a bigger one.
  const SEL =
    'button, a[href], input, select, textarea, summary, [role="button"], [role="menuitem"], [role="option"], ' +
    '[role="link"], [role="tab"], [role="switch"], [role="checkbox"], [role="menuitemcheckbox"], [tabindex], ' +
    '[contenteditable="true"], [contenteditable=""]';
  const FLOOR = ${floor};
  // ONE DECIMAL IN EVERY REPORTED DIMENSION. The comparison is on the raw rect; the print was
  // Math.round, so a control measured at 43.984375x44 was reported as "44x44 under a floor of 44" -
  // a verdict that reads as its own contradiction, which is how a gate teaches everyone to ignore
  // it. The audit screen's four sort buttons were exactly that shape: three under the floor on
  // width, and every one of them printed as 44.
  const dim = (v) => Math.round(v * 10) / 10;
  const seen = new Set();
  const rows = [];
  const covered = [];
  const containers = [];
  const offscreen = [];
  // THE WHITESPACE COLLAPSE WAS WRITTEN WITH ONE BACKSLASH. This probe's source is a template literal, so the
  // single backslash reached the page as a regex matching the letter s, and every label this gate has ever
  // reported had runs of s replaced by spaces: plant row-small came back as plant row- mall, and an assertion
  // matching on a label was comparing two different strings. Found by the four-case edge plant on 2026-12-20,
  // which failed for a reason that had nothing to do with edges. The same bug is documented in check-bidi.mjs
  // from 2026-12-19; it recurred here because the lesson was written down in another file.
  const clipped = [];
  // THE ELEMENT BESIDE THE ROW. A clipped row is re-measured after scrolling to it, and a row that has lost its
  // element is a row that cannot be re-measured - so the element is kept here rather than looked up by label later,
  // where two controls can share one.
  const clippedEls = [];
  // A CONTROL INSIDE A CLOSED DISCLOSURE IS NOT ON SCREEN, AND IT IS NOT CLIPPED EITHER. Chrome 128+ renders a
  // closed <details> with content-visibility: hidden, so its descendants KEEP their layout boxes: the copy-tool
  // button on the licence card measures 49x44, nothing paints it, and the hit test finds the page behind it. The
  // arm called it covered - a fact about what is on top - when the fact is that this state does not show it at
  // all. Declared here, before the walk, because the walk classifies it first. Never counted as passing: the open
  // state is not one this gate walks.
  const hiddenInDisclosure = [];
  const add = (el, tag, opts) => {
    // A CHECKBOX INSIDE ITS LABEL IS ONE TARGET, AND THE ROW IS IT.
    // A 16px box is the glyph, not the pressed area: the label around it toggles it, the row takes the
    // product's own floor (min-h-11), and padding cannot make the box itself bigger - measured, a rule
    // that set padding: 8px on the input applied (box-sizing went to content-box) and the control still
    // reported 16x16, because a native checkbox ignores padding. So the count measures the thing a thumb
    // hits. A label bound to a DISABLED control is not a target either: it cannot act, so it cannot be
    // mis-pressed - which is also why the disabled controls themselves are skipped below.
    if (el.tagName === 'INPUT' && (el.type === 'checkbox' || el.type === 'radio')) {
      if (el.disabled) return;
      const implicit = el.closest('label');
      const bound = implicit && implicit.contains(el)
        ? implicit
        : el.id
          ? document.querySelector('label[for="' + CSS.escape(el.id) + '"]')
          : null;
      if (bound) {
        el = bound;
        tag = 'row';
      }
    }
    if (seen.has(el)) return;
    seen.add(el);
    if (el.closest('svg, script, style, [aria-hidden="true"]')) return;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || cs.opacity === '0') return;
    if (el.disabled) return;
    let b = el.getBoundingClientRect();
    // A ZERO BOX IS NOT ALWAYS "NOTHING TO MEASURE". An element that carries the box for nothing and holds
    // children that carry it is a CONTAINER, and the toast stack is the case that cost a lane a round: the
    // stack is \`display: contents\`, the node with \`role=status\` measures 0x0, the toasts are its children, and
    // an assertion on the container found nothing and read exactly like "no toast on screen". Dropping these
    // silently is how an instrument reports absence when what it means is "I looked at the wrong node". So a
    // container is counted and named, and the run says how many it passed through.
    if (!b.width || !b.height) {
      const carried = Array.from(el.children).filter((k) => {
        const r = k.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
      });
      if (carried.length) {
        containers.push({
          label: (el.getAttribute('aria-label') || el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 32),
          role: el.getAttribute('role') || el.tagName.toLowerCase(),
          children: carried.length,
        });
      }
      return;
    }
    // A CONTROL IN THE DOM IS NOT A CONTROL A THUMB CAN HIT. Two filters, both measured: the centre has to be
    // inside the viewport, and elementFromPoint at that centre has to land on this control or something it
    // contains. Off-screen and covered controls are COUNTED and printed rather than silently dropped, so a page
    // whose controls are all behind an overlay reads as that, not as a page with no defects. This is the count
    // the app-administration lane took by hand (52 in the DOM, 44 painted, 18 under 44 on /users at 1440).
    let cx = b.left + b.width / 2;
    let cy = b.top + b.height / 2;
    // THREE STATES, NOT TWO. The old test was one boolean, so a control whose top sat ABOVE the viewport fell
    // into the same bucket as one below the fold and was excluded from the verdict. The phone bell was anchored at
    // y=-12 in a 64px header on a document that cannot scroll: 32 of its 44 pixels visible, its centre outside the
    // viewport, and this gate counted it as below the fold, not counted, on every screen at 390 and 320. A clipped
    // control is a defect - it is reachable only partly, and where the document does not scroll the clipped part is
    // unreachable for good. Only a control ENTIRELY outside the viewport is legitimately out.
    // A CONTROL INSIDE A CLOSED DISCLOSURE IS NOT ON SCREEN, AND IT IS NOT CLIPPED, COVERED OR OFF-SCREEN EITHER.
    // Chrome 128+ renders a closed <details> with content-visibility: hidden, so its descendants KEEP their layout
    // boxes and nothing paints them. The licence card's copy-tool button measures 49x44 there, sits outside the
    // closed details' own box, and the hit test found the page behind it - so it was counted COVERED, a fact about
    // what is on top, when the fact is that this state does not show it at all. Classified here, before any
    // geometry that assumes the box is painted, and never counted as passing: the open state is not one this gate
    // walks.
    // THE SUMMARY IS THE ONE CONTROL A CLOSED DISCLOSURE SHOWS. closest() walks from the element itself, so the
    // <summary> of a closed <details> matched its own parent and was reported as hidden inside the disclosure it
    // opens - three of the thirteen in the first run of this arm. A summary is measured like any other control.
    const closedDetails = el.tagName === 'SUMMARY' ? null : el.closest('details:not([open])');
    if (closedDetails) {
      hiddenInDisclosure.push({
        label: (el.getAttribute('aria-label') || el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 32),
        w: dim(b.width),
        h: dim(b.height),
        min: dim(Math.min(b.width, b.height)),
        tag: tag || el.tagName.toLowerCase(),
        disclosure: (closedDetails.querySelector('summary')?.textContent ?? '')
          .replace(/\\s+/g, ' ')
          .trim()
          .slice(0, 40),
      });
      return;
    }
    let intersects = b.bottom > 0 && b.top < innerHeight && b.right > 0 && b.left < innerWidth;
    // A CONTROL BELOW THE FOLD IS IN SCOPE, AND IT WAS NOT. The population here was in-viewport controls only, so
    // every control further down the page was counted and dropped - 16 of them on the audit page at 390, including
    // the four sort buttons this gate was extended for. A gate that cannot see the defect it was written for
    // prints a number people trust and means nothing. So a control entirely outside the viewport is scrolled to
    // and measured there: one element at a time, because that needs no merging of passes and answers the question
    // the gate is actually asking - can a finger hit this when you get to it. Only a control that STILL has no box
    // in the viewport after being scrolled to stays in the offscreen bucket.
    let scrolledTo = false;
    if (!intersects) {
      el.scrollIntoView({ block: 'center', inline: 'nearest' });
      b = el.getBoundingClientRect();
      intersects = b.bottom > 0 && b.top < innerHeight && b.right > 0 && b.left < innerWidth;
      scrolledTo = intersects;
      // The hit test uses the centre, and the centre moved with the scroll.
      cx = b.left + b.width / 2;
      cy = b.top + b.height / 2;
    }
    const fullyIn = b.top >= 0 && b.left >= 0 && b.bottom <= innerHeight && b.right <= innerWidth;
    if (!intersects) {
      offscreen.push({
        label: (el.getAttribute('aria-label') || el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 32),
        w: dim(b.width),
        h: dim(b.height),
        under: Math.min(b.width, b.height) < FLOOR,
      });
      return;
    }
    if (!fullyIn) {
      const visibleH = Math.min(innerHeight, b.bottom) - Math.max(0, b.top);
      const visibleW = Math.min(innerWidth, b.right) - Math.max(0, b.left);
      clippedEls.push(el);
      clipped.push({
        label: (el.getAttribute('aria-label') || el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 32),
        w: dim(b.width),
        h: dim(b.height),
        min: dim(Math.min(b.width, b.height)),
        ok: false,
        clipped: true,
        top: Math.round(b.top),
        left: Math.round(b.left),
        visible:
          dim(visibleW) + 'x' + dim(visibleH) + ' of ' + dim(b.width) + 'x' + dim(b.height),
        tag: tag || el.tagName.toLowerCase(),
        cls: String(el.className || '').slice(0, 60),
      });
      return;
    }
    const hit = document.elementFromPoint(cx, cy);
    const hittable = Boolean(hit && (hit === el || el.contains(hit) || hit.contains(el)));
    if (!hittable) {
      // TWO REASONS, COUNTED SEPARATELY, because they are different facts about a page. "Covered by another
      // element" is a control a person cannot reach at this moment; "outside the viewport" is a control below the
      // fold, which is reachable by scrolling and is NOT a defect - but it is also not something a thumb can
      // miss-press on arrival, so it does not belong in the floor count either. A long gallery whose controls all
      // sit below the fold would otherwise read as a page with no controls at all.
      // A MISS UNDER A STICKY HEADER IS NOT THE SAME FACT AS A MISS UNDER A MODAL. The returns r6 filing had 16
      // unclassified misses at 390, and every one was a control whose own copy sits further down the page and
      // DOES take the hit (سليم misses at y=43 and lands at y=165 and y=288), because the state was scrolled past
      // where that control sits at rest. The classifier is mechanical: if the thing covering the centre is a
      // sticky or fixed box, and a control with the same label sits below that box and is hittable there, the
      // miss is 'covered-by-header' - a fact about the scroll position, not about the control.
      // THE THREE NAMES THE SCORER ALREADY USES, AND EACH ONE IS A DIFFERENT FACT ABOUT THE PERSON:
      //   covered-by-modal  something the screen put on top and expects to be dismissed - the control is behind
      //                     a decision, and the way to it is through that decision.
      //   covered-by-header a sticky or fixed bar sits over the control's own top edge at THIS scroll position.
      //                     The bar does not move; the control does, so scrolling moves it out from under - which
      //                     is why it is not a defect and not the same fact as a modal.
      //   covered-by-other  something else is on top that is neither of those, and nobody has classified it.
      // The header test used to REQUIRE a same-label copy further down the page that took the hit. That made a
      // control with no sibling unclassifiable, and it is the wrong dependency: the bar's geometry is the fact,
      // and the sibling is corroboration. So the band decides, and whether a landed copy exists is recorded
      // beside it for a reader to weigh.
      const labelText = (el.getAttribute('aria-label') || el.textContent || '').replace(/\\s+/g, ' ').trim();
      let reason = 'covered-by-other';
      const box = hit
        ? hit.closest('[role="dialog"], [aria-modal="true"], header, [class*="sticky"], [class*="fixed"], [class*="topbar"]')
        : null;
      let landedCopy = false;
      let bandTop = null;
      if (box) {
        const inner = box.getBoundingClientRect();
        const isModal = Boolean(box.closest('[role="dialog"], [aria-modal="true"]'));
        if (isModal) {
          reason = 'covered-by-modal';
        } else if (b.top >= inner.top - 1 && b.top < inner.bottom) {
          reason = 'covered-by-header';
          bandTop = Math.round(inner.top);
          landedCopy = Boolean(
            Array.from(document.querySelectorAll(SEL)).find((other) => {
              if (other === el || other.disabled) return false;
              const text = (other.getAttribute('aria-label') || other.textContent || '')
                .replace(/\\s+/g, ' ')
                .trim();
              if (!text || text !== labelText) return false;
              const rect = other.getBoundingClientRect();
              if (rect.top <= inner.bottom || rect.width === 0 || rect.height === 0) return false;
              const at = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
              return Boolean(at && (at === other || other.contains(at) || at.contains(other)));
            }),
          );
        }
      }
      // THE COVERING ELEMENT IS PART OF THE FINDING. A miss reported as 'covered-by-other' with no name for
      // what covered it is a number a lane cannot act on and a classifier nobody can check; the box, its class
      // and where the control sat against it are what tell a sticky bar apart from a modal, a tooltip and a
      // drawer that is genuinely on top.
      const boxRect = box ? box.getBoundingClientRect() : null;
      covered.push({
        label: labelText.slice(0, 32),
        w: dim(b.width),
        h: dim(b.height),
        under: Math.min(b.width, b.height) < FLOOR,
        reason,
        top: Math.round(b.top),
        cover: hit ? hit.tagName.toLowerCase() + (String(hit.className || '') ? '.' + String(hit.className).split(' ')[0] : '') : '',
        coverBox: box ? box.tagName.toLowerCase() + (String(box.className || '') ? '.' + String(box.className).split(' ')[0] : '') : '',
        coverBottom: boxRect ? Math.round(boxRect.bottom) : null,
        bandTop,
        landedCopy,
      });
      return;
    }
    // THE VERDICT AND THE PRINTED BOX ARE THE SAME NUMBER. ok compared the raw rect and the row printed
    // Math.round, so a 43.5px control was reported as "UNDER 44x44" - a printed box that contradicts its own
    // verdict, which is the defect this gate was fixed for once already. A half pixel is not a target a thumb
    // can miss and no padding can close it, because the layout is fractional; the floor is applied to the box
    // the person can see.
    const min = Math.round(Math.min(b.width, b.height));
    rows.push({
      tag: tag || el.tagName.toLowerCase(),
      acceptance: (opts && opts.acceptance) || null,
      w: dim(b.width),
      h: dim(b.height),
      min: Math.round(min),
      ok: min >= FLOOR,
      label: (el.getAttribute('aria-label') || el.textContent || el.getAttribute('placeholder') || '')
        .replace(/\\s+/g, ' ').trim().slice(0, 40),
      hook: Array.from(el.attributes).filter((a) => a.name.startsWith('data-')).map((a) => a.name).slice(0, 2).join(' '),
      cls: String(el.className || '').slice(0, 60),
    });
  };
  for (const el of document.querySelectorAll(SEL)) add(el);
  // A label bound to a control is a target too: tapping the word focuses the field, and a 22px-tall
  // label is a 22px target whatever the input under it measures.
  // LABEL ACCEPTANCE. A label bound to a field is not a press: the field it labels is the press, and the field's
  // own box is what must clear the floor. That sentence is the acceptance, and it is CONDITIONAL - it holds only
  // while the field is there, enabled, and clears the floor itself. So the arm checks the field before granting
  // it, and a label whose field is missing, disabled or under the floor is counted as a press instead of being
  // accepted by assumption. An inferred exemption is an exclusion: this one is measured, per label, on the box.
  for (const l of document.querySelectorAll('label[for]')) {
    const control = document.getElementById(l.getAttribute('for'));
    if (!control) continue;
    if (control.disabled) continue;
    const cr = control.getBoundingClientRect();
    const fieldClears = Math.min(cr.width, cr.height) >= FLOOR;
    add(l, 'label', {
      acceptance: fieldClears ? 'label: the field it labels is the press, and that field clears the floor' : null,
    });
  }
  // A CONTROL ACROSS THE FOLD IS NOT A CONTROL A THUMB CANNOT REACH. This arm exists for a control stuck behind a
  // fixed bar, or one wider than the viewport, where the hidden part is unreachable for good. It could not tell
  // that from a control that simply sits across the fold line at this scroll position, and its own comment says a
  // 72px row clipped by the fold is not a hard target - while counting it as a defect anyway. On 2026-12-20 the
  // coarse sweep reported 7 clipped, every one at or above the floor: four 44px controls in a toolbar, one 44px
  // button in the audit grid, and a 72px settings row, twice. So each clipped control is scrolled into view and
  // RE-MEASURED: fully visible after the scroll means it was reachable and is not a defect, still clipped means
  // the real thing. Two words, two populations, measured rather than inferred.
  const reachableByScroll = [];
  const stillClipped = [];
  const scroller = document.scrollingElement || document.documentElement;
  const restScroll = scroller ? scroller.scrollTop : 0;
  clipped.forEach((c, i) => {
    const el = clippedEls[i];
    if (!el || !el.isConnected) {
      stillClipped.push(c);
      return;
    }
    try {
      el.scrollIntoView({ block: 'center', inline: 'center' });
    } catch {
      /* an engine without options still scrolls with no argument */
      el.scrollIntoView();
    }
    const r = el.getBoundingClientRect();
    const nowIn = r.top >= 0 && r.left >= 0 && r.bottom <= innerHeight && r.right <= innerWidth;
    if (nowIn) {
      reachableByScroll.push({ ...c, reachable: true });
    } else {
      stillClipped.push({
        ...c,
        afterScroll: dim(r.width) + 'x' + dim(r.height),
        top: Math.round(r.top),
        left: Math.round(r.left),
      });
    }
  });
  // The page is put back where it was, so a --shot taken after this pass is the frame the run measured.
  if (scroller) scroller.scrollTop = restScroll;
  return JSON.stringify({
    total: rows.length,
    // TWO POPULATIONS, TWO WORDS. A control under the floor and a control clipped by a viewport edge are both
    // defects and they are not the same defect: merging them made this gate print "1 under 32" beside a 49x44
    // button, because the count and the printed line came from one list that held both. Each carries its kind.
    // THREE KINDS, THREE WORDS. A press under the floor, a label under the floor whose field carries the press,
    // and a control cut by a viewport edge are three different facts about a screen and they were one number.
    offenders: [
      ...rows
        .filter((r) => !r.ok)
        .map((r) => ({ ...r, kind: r.acceptance ? 'label' : 'small' })),
      ...stillClipped.map((c) => ({ ...c, kind: 'clipped' })),
    ],
    clipped: stillClipped.length,
    reachableByScroll: reachableByScroll.length,
    reachableSample: reachableByScroll.slice(0, 5),
    // THE LABELS, COMPLETE, so a plant can find its own control without depending on a sample's ordering.
    reachableLabels: reachableByScroll.map((r) => r.label),
    hiddenInDisclosure: hiddenInDisclosure.length,
    hiddenSample: hiddenInDisclosure.slice(0, 5),
    hiddenLabels: hiddenInDisclosure.map((r) => r.label),
    covered: covered.length,
    coveredUnder: covered.filter((c) => c.under).length,
    coveredSticky: covered.filter((c) => c.reason === 'covered-by-header').length,
    coveredModal: covered.filter((c) => c.reason === 'covered-by-modal').length,
    coveredOther: covered.filter((c) => c.reason === 'covered-by-other').length,
    coveredLandedCopy: covered.filter((c) => c.reason === 'covered-by-header' && c.landedCopy).length,
    containers: containers.length,
    containerSample: containers.slice(0, 5),
    coveredSample: covered.slice(0, 5),
    coveredAll: ${explain ? 'covered' : 'null'},
    offscreen: offscreen.length,
    offscreenUnder: offscreen.filter((c) => c.under).length,
    renderedPage: document.documentElement.dataset.harnessPage ?? null,
    renderedPageMissing: document.documentElement.dataset.harnessPageMissing ?? null,
  });
})()`;

// THE CLASSIFIER'S OWN PLANT, because a bucket nobody has watched fill is a word rather than a measurement.
// Four controls, one of each kind the classifier names: under a fixed bar's band, behind a dialog, under a
// plain element, and one in the clear. Every coordinate is inside a 390x844 viewport, because the plant runs
// at the first width - at 420 and 600 across, three of the four were off-screen and reported absent, which
// is a plant that fails for the layout rather than for the classifier. The first three must be classified and the fourth must not be - a
// classifier that only ever says "covered-by-header" would pass the first three and lie about the page.
const COVER_PLANT = `(() => {
  const mk = (id, css) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.setAttribute('data-plant', id);
    b.textContent = 'plant ' + id;
    b.style.cssText = 'position:fixed;padding:0;border:0;background:#0ff;' + css;
    document.body.appendChild(b);
    return b;
  };
  // 1. under a fixed bar: the button's own top edge is inside the bar's band
  const bar = document.createElement('header');
  bar.style.cssText = 'position:fixed;top:0;inset-inline-start:0;width:100%;height:120px;background:#000;z-index:2147483000';
  document.body.appendChild(bar);
  mk('under-bar', 'top:60px;inset-inline-start:20px;width:60px;height:60px;z-index:2147482000');
  // 2. behind a dialog
  const dlg = document.createElement('div');
  dlg.setAttribute('role', 'dialog');
  dlg.setAttribute('aria-modal', 'true');
  dlg.style.cssText = 'position:fixed;top:200px;inset-inline-start:20px;width:220px;height:140px;background:#111;z-index:2147482500';
  document.body.appendChild(dlg);
  mk('behind-dialog', 'top:230px;inset-inline-start:40px;width:60px;height:60px;z-index:2147482000');
  // 3. under a plain element that is neither
  const plain = document.createElement('div');
  plain.style.cssText = 'position:fixed;top:400px;inset-inline-start:20px;width:200px;height:120px;background:#333;z-index:2147482500';
  document.body.appendChild(plain);
  mk('under-plain', 'top:430px;inset-inline-start:40px;width:60px;height:60px;z-index:2147482000');
  // 4. in the clear
  mk('in-the-clear', 'top:600px;inset-inline-start:20px;width:60px;height:60px;z-index:2147482000');
  return true;
})()`;

const PLANT = `(() => {
  const mk = (h, id, top = '40%') => {
    const b = document.createElement('button');
    b.type = 'button';
    b.setAttribute('data-plant', id);
    b.textContent = 'plant ' + id;
    // THE PLANT SITS WHERE NOTHING COVERS IT. At the top inline-start corner it was covered by the POS
    // screen's own chrome, so the 20px button was not hittable, the plant reported "too-small flagged 0",
    // and the gate refused its own verdict on a screen it had measured correctly. The centre of the
    // viewport is over content on every page and over nothing that can cover a z-index this high.
    b.style.cssText = 'position:fixed;top:' + top + ';inset-inline-start:45%;z-index:2147483647;width:' + h + 'px;height:' + h + 'px;padding:0;border:0;background:#f0f';
    document.body.appendChild(b);
    return b;
  };
  // THE TWO SIZES DO NOT SHARE A CORNER ANY MORE. They did - 20px and its 44px twin at the same top and the same
  // inline-start - so the larger was appended second, painted over the smaller, and the 20px button's centre was
  // covered by its own twin. The probe counted it as covered rather than under the floor, the plant reported
  // "too-small flagged 0", and a plant that fails for its own layout proves nothing about the gate. Two corners,
  // far enough apart that neither can cover the other at any width.
  mk(20, 'too-small', '22%');
  mk(44, 'compliant', '34%');
  // THE ROW RULE, BOTH DIRECTIONS. A 16px checkbox inside a 44px label must NOT be flagged (the row is
  // the target), and the same box inside a 22px label must be - otherwise the rule would be a way to
  // silence every checkbox in the product rather than a statement about where the pressed area is.
  const mkRow = (h, id) => {
    const l = document.createElement('label');
    l.style.cssText =
      'position:fixed;top:' + (h + 20) + 'px;inset-inline-start:60%;z-index:2147483647;display:flex;align-items:center;height:' + h + 'px;background:#ff0;margin:0;padding:0';
    l.textContent = 'plant ' + id;
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.style.cssText = 'width:16px;height:16px;margin:0;padding:0';
    l.appendChild(cb);
    document.body.appendChild(l);
    return l;
  };
  mkRow(44, 'row-compliant');
  mkRow(22, 'row-small');
  // THE CLIPPED ARM'S PLANT, IN BOTH DIRECTIONS. The re-check that turned seven "clipped" controls into
  // "reachable" can also excuse a real one, so it is measured against two controls it must classify differently.
  //   clip-wider is wider than the viewport and fixed: no scroll can ever make it fully visible, so it must come
  //              back CLIPPED.
  //   clip-fold  straddles the fold in the document flow, with scrollable content under it: it must come back
  //              REACHABLE, not clipped.
  // Without both, "reachable" is a word that only ever excuses, and the gate would be unable to fail on the arm
  // it exists for.
  const wide = document.createElement('button');
  wide.type = 'button';
  wide.setAttribute('data-plant', 'clip-wider');
  wide.textContent = 'plant clip-wider';
  wide.style.cssText =
    'position:fixed;top:55%;inset-inline-start:0;z-index:2147483647;height:44px;padding:0;border:0;background:#0ff;width:' +
    (innerWidth + 200) + 'px';
  document.body.appendChild(wide);
  const spacer = document.createElement('div');
  spacer.style.cssText = 'height:' + (innerHeight + 600) + 'px';
  document.body.appendChild(spacer);
  // THE DISCLOSURE ARM'S PLANT, BOTH DIRECTIONS. A closed <details> keeps its children's layout boxes and paints
  // none of them, so a control inside one is neither small nor clipped - it is not on screen in this state. The
  // arm must say HIDDEN for the closed one and must still MEASURE the open one, or "hidden" becomes a way to
  // lose a real 20px button. Two 20px buttons, one behind each kind of disclosure:
  //   in-closed  must come back HIDDEN and must NOT appear as an offender;
  //   in-open    must appear as a small offender and must NOT be called hidden.
  const mkDisclosure = (open, id, top) => {
    const d = document.createElement('details');
    if (open) d.open = true;
    d.style.cssText = 'position:fixed;top:' + top + ';inset-inline-start:0;z-index:2147483647;background:#eee';
    const summary = document.createElement('summary');
    summary.textContent = 'plant summary ' + id;
    // The summary is a control too, and a bare one is 18px tall: at the floor it stays out of the plant's
    // assertion list, which is about the buttons inside the disclosure and not about the disclosure's own row.
    summary.style.cssText = 'min-height:44px;display:flex;align-items:center';
    const b = document.createElement('button');
    b.type = 'button';
    b.setAttribute('data-plant', id);
    b.textContent = 'plant ' + id;
    b.style.cssText = 'width:20px;height:20px;padding:0;border:0;background:#0f0';
    d.appendChild(summary);
    d.appendChild(b);
    document.body.appendChild(d);
    return b;
  };
  mkDisclosure(false, 'in-closed', '66%');
  mkDisclosure(true, 'in-open', '74%');
  const fold = document.createElement('button');
  fold.type = 'button';
  fold.setAttribute('data-plant', 'clip-fold');
  fold.textContent = 'plant clip-fold';
  fold.style.cssText =
    'position:absolute;top:' + (innerHeight - 10) + 'px;inset-inline-start:0;z-index:2147483647;height:44px;width:200px;padding:0;border:0;background:#0f0';
  document.body.appendChild(fold);
})()`;

const openPage = async (page, width, pointer = 'default', suffix = '', waitFor = null) => {
  if (pointer === 'coarse') {
    await send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 1 });
  }
  const height = width < 500 ? 844 : 1000;
  await send('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: 1,
    mobile: width < 500,
  });
  await emulateForPage(send, page);
  // A PAGE IS NOT A STATE. The default navigation renders whatever tab the screen opens on - for reports
  // that is the inventory tab - so a gate that only ever opens the default measured one of sixteen declared
  // states and reported the page clean. `--suffix` reaches a declared state the same way check-bidi's state map
  // does; the reports tablet arm's three 36px controls live in `&tab=sales`, which this gate had never opened.
  const stateUrl = `${STATE_SUFFIX}${suffix}`;
  await send('Page.navigate', {
    url: `file://${OUT}/page.html?theme=light&page=${page}${stateUrl}`,
  });
  await sleep(1700);
  // A DRIVEN STATE WAITS FOR ITS OWN ENDING, NOT FOR A DURATION. check:bidi learned this the expensive way: a
  // fixed wait is shorter than a driver that types, searches, picks and opens, so both exchange rows measured
  // the tab it landed on and reported the state as identical to its neighbour. The harness sets data-open-done
  // when a driver finished and data-open-missing when it could not; a state that never arrives is NOT MEASURED
  // here rather than measured as the resting screen.
  // THE WAIT IS MEASURED, NOT ESTIMATED. A state that never arrives costs a missing measurement AND twelve
  // seconds of wall clock, and the register's ceiling is a budget of seconds: the two costs are printed
  // separately because the first is a defect and the second is what breaks the ceiling.
  const stateWaitStart = Date.now();
  if (/[?&](open|type|click)=/.test(stateUrl)) {
    let ended = false;
    for (let i = 0; i < 240; i += 1) {
      const seen = await send('Runtime.evaluate', {
        expression:
          "document.body.getAttribute('data-open-done') !== null || document.body.getAttribute('data-open-missing') !== null",
        returnByValue: true,
      });
      if (seen?.result?.value === true) {
        ended = true;
        break;
      }
      await sleep(50);
    }
    const missing = await send('Runtime.evaluate', {
      expression: "document.body.getAttribute('data-open-missing')",
      returnByValue: true,
    });
    if (!ended || missing?.result?.value) {
      return {
        __stateMissing: `the driver did not finish${missing?.result?.value ? ` (${missing.result.value})` : ' (no handshake within 12s)'}`,
        __stateMissingMs: Date.now() - stateWaitStart,
      };
    }
  }
  // AND WHEN THE STATE NAMES ITS OWN OBSERVABLE, THAT IS WHAT IS WAITED FOR: a panel that arrives from a fetch
  // after the driver's last action is not on screen when the driver says it is done.
  if (waitFor) {
    let arrived = false;
    for (let i = 0; i < 240; i += 1) {
      const seen = await send('Runtime.evaluate', {
        expression: `!!document.querySelector(${JSON.stringify(waitFor)})`,
        returnByValue: true,
      });
      if (seen?.result?.value === true) {
        arrived = true;
        break;
      }
      await sleep(50);
    }
    if (!arrived) {
      return {
        __stateMissing: `waited for ${waitFor} and it never rendered`,
        __stateMissingMs: Date.now() - stateWaitStart,
      };
    }
  }
  // THE FRAME IS TAKEN WHERE THE MEASUREMENT IS TAKEN: same page, same width, same pointer mode, after load. A
  // capture requested before the page settled came back empty and printed nothing, which is why the failure is
  // loud here - a silent skip is a shot a reader believes exists.
  if (SHOT) {
    const shot = await send('Page.captureScreenshot', { format: 'png', fromSurface: true });
    if (!shot?.data) {
      console.log('  shot: FAILED - the browser returned no image for this page');
    } else {
      mkdirSync(SHOT_DIR, { recursive: true });
      const file = `${SHOT_DIR}/${page}-${width}-${pointer}-light.png`;
      writeFileSync(file, Buffer.from(shot.data, 'base64'));
      console.log(`  shot: ${file}`);
    }
  }
  const result = await send('Runtime.evaluate', {
    expression: PROBE(floorFor(pointer), EXPLAIN),
    returnByValue: true,
  });
  // A PROBE THAT ANSWERED NOTHING MUST SAY SO, NOT THROW. `JSON.parse(undefined)` inside this function crashed
  // the whole check on 2026-12-19 when it ran while another process was rebuilding the same bundle: the page
  // had not finished loading, the probe returned no value, and the failure surfaced as a TypeError inside
  // openPage rather than as "this page was not measured". The caller turns a null into a NOT-MEASURED row, so
  // the check reports what it could not see instead of dying with a stack trace.
  if (typeof result?.result?.value !== 'string') return null;
  // THE FACE COMES BEFORE THE WIDTH SWEEP, AND ONLY ONCE THE PAGE HAS PROVED IT ANSWERED. The first attempt
  // at this sat right after the navigation wait and ran before the page had painted: the guard correctly
  // refused and the gate could not run at all. Here the probe above has already returned a string, which is
  // the page saying it is up.
  if (!faceChecked) {
    const evaluate = async (expression) => {
      // THIS GATE'S send() RESOLVES WITH THE CDP result, NOT THE WHOLE MESSAGE, so the value is at
      // result.value here and at result.result.value in the gates that keep the envelope. Both are read
      // rather than one being assumed - the first version assumed the envelope and the guard refused a
      // page that had answered perfectly.
      const r = await send('Runtime.evaluate', {
        expression,
        returnByValue: true,
        awaitPromise: true,
      });
      return r?.result?.value ?? r?.result?.result?.value ?? '';
    };
    faceLine = await requireProductFace(evaluate, 'target-size');
    faceChecked = true;
  }
  try {
    return JSON.parse(result.result.value);
  } catch {
    return null;
  }
};

let unmeasured = 0;
let offenders = 0;
let clippedCount = 0;
// NOT FULLY VISIBLE AT REST IS NOT THE SAME FACT AS UNREACHABLE. See the re-check in the probe: a control that
// became fully visible once scrolled to is reachable and is not a defect, and it gets its own word here so the
// clipped number means what it says.
let reachableCount = 0;
// A CONTROL INSIDE A CLOSED DISCLOSURE: not on screen in this state, and not a size or an edge defect either.
// Counted and printed so it can never be read as passing - the state it lives in is not one this gate walks.
let hiddenCount = 0;
let labelCount = 0;
let measuredRows = 0;
// WHAT THE CEILING IS SPENT ON, SPLIT: a state that never arrived is a missing row AND a wait, and the two
// belong in different columns of the reader's head - one is a defect to fix, the other is seconds the register
// has to pay for while it is unfixed.
let stateWaitMs = 0;
let statesNeverArrived = 0;
// THE PLAN, BEFORE ANY CAPTURE. A run that is killed at the command window cannot print a summary, so the only
// thing that makes partial output visibly partial is stating up front how many rows there are: 23 pages x 2
// widths x 2 pointer modes is 92, and a log that stops after 40 of them is not a clean result for the other 52.
// THE BRANCH AND THE COMMIT, IN THE SAME SENTENCE AS THE ROW COUNT. Three numbers were reported tonight as
// if they contradicted each other - 63 over seven pages, 115 over seventeen, and "roles at zero" - and all
// three were true of three different trees. A count with no branch in the sentence is a count a reader has to
// guess the meaning of, and the guess is wrong whenever a fix is sitting on an unmerged branch.
// THE GATE PRINTS ITS OWN ELAPSED TIME. The register's per-gate ceiling is 900 seconds and this is the gate
// that would reach it first as states are added, so the number has to come from the run rather than from a
// stopwatch beside it: a duration measured by hand is a guess about the instrument.
const startedAt = Date.now();
const planCommit = execSync('git rev-parse --short HEAD', { encoding: 'utf8' }).trim();
const planBranch = execSync('git rev-parse --abbrev-ref HEAD', { encoding: 'utf8' }).trim();
const planDirty = execSync('git status --porcelain', { encoding: 'utf8' }).trim().length > 0;
// THE PLAN COUNTS WHAT WILL ACTUALLY BE MEASURED, states included: the first version said 23 pages x 4 widths x
// 2 pointers and could not be checked against the log it preceded, because the loop it described was a
// different loop. Rows are counted from the same function the loop uses.
const rowCount = WIDTHS.reduce((n, width) => n + rowsFor(width).length, 0) * POINTER_MODES.length;
// THE ROW POPULATION, AS THE BASELINE MUST CARRY IT. It used to be the page list, because a row was a page; a
// row can now be a state, so the set the baseline is compared against has to be the set of row names or a state
// row would be measured and never compared.
const ROW_LABELS = [
  ...new Set(WIDTHS.flatMap((width) => rowsFor(width).map((r) => r.label))),
].sort();
// THE LABELS THIS RUN COVERS, which is what the baseline records and therefore what it must be compared
// with. A full run covers ROW_LABELS exactly; a narrowed one covers fewer, and the refusal below names both
// numbers so the difference is the sentence rather than a mystery.
const thisRowLabels = [
  ...new Set(WIDTHS.flatMap((width) => rowsFor(width).map((r) => r.label))),
].sort();
console.log(
  `target size plan: ${PAGES.length} page(s), ${STATE_ROWS.length} declared state(s) at ${STATE_WIDTHS.join('/')}px, ${WIDTHS.length} width(s) x ${POINTER_MODES.length} pointer mode(s) = ${rowCount} row(s) to measure, on ${planBranch} at ${planCommit}${planDirty ? '+dirty' : ''}`,
);
// REFUSED BEFORE THE SWEEP, NOT AFTER IT. The write step refuses a dirty tree, and a refusal that arrives after
// ninety-two rows have been measured wastes the one thing the run costs: the time it takes to measure them.
if (writeBaseline && planDirty) {
  console.error(
    '\nREFUSING to write a baseline: the working tree has uncommitted changes, so the sha this file would carry ' +
      'does not contain the code that was measured. Commit first, then measure.',
  );
  process.exit(2);
}
const refusedModes = [];
const worst = [];
// PER PAGE, because a total can hold still while one screen regresses and another improves. A ratchet
// that only compares totals is a ratchet a swap can satisfy, and the per-page numbers have until now
// lived on a branch rather than on the tip.
const perPage = new Map();
// LABELS GET THEIR OWN MAP. They are accepted rather than fixed - the field beside them is the press - so they
// must never be summed into the number the ratchet moves. See the note where `offenders` is accumulated.
const perPageLabels = new Map();
const measuredPages = new Set();

if (process.argv.includes('--plant-covered')) {
  // THE CLASSIFIER'S PLANT RUNS ON A PAGE WITH NOTHING ON IT, so the only things being classified are the
  // four it planted. A page's own chrome would put its own covered controls in the same list and the
  // assertion could not tell which row was which.
  const width = WIDTHS[0];
  await openPage(value('--plant-page', 'home'), width);
  await send('Runtime.evaluate', { expression: COVER_PLANT, returnByValue: true });
  await sleep(200);
  const result = await send('Runtime.evaluate', {
    expression: PROBE(floorFor('default'), true),
    returnByValue: true,
  });
  const data = JSON.parse(result.result.value);
  const all = data.coveredAll ?? [];
  const reason = (id) => (all.find((c) => c.label === 'plant ' + id) ?? {}).reason ?? 'absent';
  const bar = reason('under-bar');
  const dlg = reason('behind-dialog');
  const plain = reason('under-plain');
  const clear = reason('in-the-clear');
  const ok =
    bar === 'covered-by-header' &&
    dlg === 'covered-by-modal' &&
    plain === 'covered-by-other' &&
    clear === 'absent';
  console.log(
    `target size: classifier plant ${ok ? 'caught' : 'NOT CAUGHT'} - under a fixed bar ${bar}, behind a dialog ${dlg}, under a plain element ${plain}, in the clear ${clear}`,
  );
  process.exit(ok ? 0 : 1);
}

for (const pointer of POINTER_MODES) {
  if (pointer === 'coarse') {
    await send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 1 });
  }
  const media =
    pointer === 'coarse'
      ? await send('Runtime.evaluate', {
          expression: `matchMedia('(pointer: coarse)').matches`,
          returnByValue: true,
        })
      : { result: { value: true } };
  if (media?.result?.value !== true) {
    console.error(
      `\nREFUSING the pointer:${pointer} rows: the browser reports matchMedia('(pointer: ${pointer})') as false ` +
        'after emulation, so every row here would measure the default input and carry a floor it did not earn.',
    );
    refusedModes.push(pointer);
    continue;
  }
  for (const width of WIDTHS) {
    const floor = floorFor(pointer);
    // THE INSTRUMENT STATE, BESIDE THE NUMBER. Measured 2026-12-19: the harness browser has NO pointer -
    // (pointer: coarse) false, (pointer: fine) false, (pointer: none) TRUE - so a default row is not a mouse
    // measurement, it is a no-pointer measurement, and a width of 390 is a VIEWPORT and not a touch device. Both
    // facts print here because a reader who takes "390, 8 under 44" as a phone verdict sends a lane to fix a control
    // that a real phone already raises. The coarse rows emulate touch and the media query is verified above, so they
    // are a finger's rule; the default rows are not a mouse's.
    const rule = await send('Runtime.evaluate', {
      expression: `JSON.stringify({ coarse: matchMedia('(pointer: coarse)').matches, fine: matchMedia('(pointer: fine)').matches, none: matchMedia('(pointer: none)').matches })`,
      returnByValue: true,
    });
    const ruleState = JSON.parse(rule?.result?.value ?? '{}');
    console.log(
      `\n${width}px VIEWPORT (not a device), ${pointer === 'coarse' ? 'pointer:coarse EMULATED and verified' : 'no touch emulation'}, pointer rule in effect: ${ruleState.coarse ? 'coarse (a finger)' : ruleState.fine ? 'fine (a mouse)' : 'NONE - this browser has no pointer, so no pointer:coarse rule matched and this row is not a mouse measurement either'}, floor ${floor}x${floor}${floor === 44 ? ' (a finger)' : ' (the floor for a pointer that is not coarse)'}`,
    );
    for (const row of rowsFor(width)) {
      // THE ROW'S NAME IS ITS OWN, NOT ITS PAGE'S. A state row that printed only `pos` would be indistinguishable
      // from the resting screen in the log, in the per-page table and in the ratchet.
      const page = row.page;
      const label = row.label;
      const data = await openPage(page, width, pointer, row.suffix, row.waitFor);
      if (!data) {
        unmeasured += 1;
        console.log(
          `  ${label}: NOT MEASURED - the probe returned no value (the page had not finished loading, or another process was rebuilding the bundle this check reads)`,
        );
        continue;
      }
      // THE PAGE THAT WAS ASKED FOR AND THE PAGE THAT RENDERED. ?page=<unknown> falls back to home, and four rows of
      // this gate were that fallback reported as four screens. A row that got another page is NOT MEASURED.
      if (data.__stateMissing) {
        unmeasured += 1;
        stateWaitMs += data.__stateMissingMs ?? 0;
        statesNeverArrived += 1;
        console.log(`  ${label}: NOT MEASURED - the state never arrived: ${data.__stateMissing}`);
        continue;
      }
      if (data.renderedPageMissing) {
        unmeasured += 1;
        console.log(
          `  ${label}: NOT MEASURED - the harness has no page called "${data.renderedPageMissing}" and rendered a fallback instead`,
        );
        continue;
      }
      if (data.renderedPage && data.renderedPage !== page) {
        unmeasured += 1;
        console.log(
          `  ${label}: NOT MEASURED - the harness rendered "${data.renderedPage}" for this request`,
        );
        continue;
      }
      if (data.total === 0) {
        // A page with no targets is not a pass. It is a page this gate did not look at, and it says so.
        unmeasured += 1;
        console.log(
          `  ${label}: NOT MEASURED - no element in the predicate set rendered at this width`,
        );
        continue;
      }
      measuredRows += 1;
      // THE COUNT AND THE PRINTED ROW MUST BE THE SAME POPULATION. They were one list with two kinds in it, so a
      // clipped 49x44 button was counted and printed as "under 32". Split here, and only `small` feeds the
      // ratchet: the baseline was measured before the clipped arm existed, so it counts what it measured.
      const all = [...data.offenders].sort((a, b) => (a.min ?? 0) - (b.min ?? 0));
      const bad = all.filter((o) => o.kind === 'small');
      const labelOnly = all.filter((o) => o.kind === 'label');
      const clippedOnly = all.filter((o) => o.kind === 'clipped');
      // A LABEL IS NOT A PRESS, IN THE HEADLINE NUMBER TOO. This counted presses and accepted labels together,
      // because the baseline it was compared against had been measured before the label arm had a word of its
      // own. That baseline is disqualified and is being rewritten from scratch, so the reason expired with it:
      // the number this gate prints as "under the floor" is presses, and the labels are their own number beside
      // it. The per-page line separated them while the summary did not - the same defect as one count over two
      // populations - and on the 2026-12-20 coarse run it would have written 28 phantom controls into the new
      // baseline, every one of them a word beside a field that already clears 44.
      offenders += bad.length;
      clippedCount += clippedOnly.length;
      reachableCount += data.reachableByScroll ?? 0;
      hiddenCount += data.hiddenInDisclosure ?? 0;
      labelCount += labelOnly.length;
      perPage.set(label, (perPage.get(page) ?? 0) + bad.length);
      perPageLabels.set(label, (perPageLabels.get(page) ?? 0) + labelOnly.length);
      measuredPages.add(label);
      console.log(
        `  ${label}: ${data.total} targets hittable in the viewport, ` +
          (labelOnly.length
            ? `${bad.length} press target(s) under ${floor}, ${labelOnly.length} label(s) under ${floor} (accepted: the field is the press)`
            : `${bad.length} under ${floor}`) +
          (data.covered
            ? `, ${data.covered} covered by another element (${data.coveredUnder} of them under ${floor}; ${data.coveredModal ?? 0} behind a modal, ${data.coveredSticky ?? 0} under a sticky header - ${data.coveredLandedCopy ?? 0} of those with a landed copy below the bar - and ${data.coveredOther ?? 0} unclassified)`
            : '') +
          (data.containers
            ? `, ${data.containers} zero-box element(s) in the predicate set are containers whose children carry the box (named in the sample: a probe that measures one of these reports absence)`
            : '') +
          (data.clipped ? `, ${data.clipped} clipped by a viewport edge (a defect, counted)` : '') +
          (data.offscreen
            ? `, ${data.offscreen} entirely outside the viewport (${data.offscreenUnder} under ${floor}, not counted)`
            : ''),
      );
      for (const b of bad) {
        // THE CLASS LIST, BECAUSE A FIX LIST NEEDS THE ELEMENT AND NOT ONLY ITS SIZE. "90x40 a «تصدير CSV»" sends a
        // reader looking for the control; the classes say whether it is the shared ExportLink or a local anchor,
        // which is the difference between one fix and four.
        console.log(
          `     UNDER ${b.w}x${b.h} ${b.tag}${b.hook ? '[' + b.hook + ']' : ''} «${b.label}»${b.cls ? ' cls=' + b.cls : ''}`,
        );
        worst.push({ page, width, ...b });
      }
      for (const l of labelOnly) {
        console.log(
          `     LABEL ${l.w}x${l.h} label «${l.label}» - the field it labels is the press, and that field clears ${floor}`,
        );
      }
      for (const c of clippedOnly) {
        console.log(
          `     CLIPPED ${c.w}x${c.h} ${c.tag}${c.hook ? '[' + c.hook + ']' : ''} «${c.label}» - still cut by a viewport edge after scrolling to it, not under the floor` +
            (c.afterScroll ? ` (${c.afterScroll} after the scroll)` : ''),
        );
      }
      for (const c of data.hiddenSample ?? []) {
        console.log(
          `     HIDDEN ${c.w}x${c.h} ${c.tag} «${c.label}» - inside the closed disclosure «${c.disclosure}»; not on screen in this state, not counted and not passing`,
        );
      }
      for (const c of data.reachableSample ?? []) {
        console.log(
          `     REACHABLE ${c.w}x${c.h} ${c.tag} «${c.label}» - across the fold at rest, fully visible once scrolled to; not counted`,
        );
      }
      if (EXPLAIN && Array.isArray(data.coveredAll)) {
        for (const c of data.coveredAll) {
          console.log(
            `     COVERED ${c.reason} ${c.w}x${c.h} «${c.label}» at top ${c.top}, cover ${c.cover || '(none)'}` +
              (c.coverBox ? ` inside ${c.coverBox} ending ${c.coverBottom}` : ''),
          );
        }
      }
    }
  }

  if (plant) {
    // The plant runs on the page it is pointed at, at the first width, and it must produce exactly one
    // finding: the 20px button, not the 44px twin.
    const width = WIDTHS[0];
    const page = value('--plant-page', 'pos');
    await openPage(page, width);
    await send('Runtime.evaluate', { expression: PLANT, returnByValue: true });
    await sleep(200);
    const result = await send('Runtime.evaluate', {
      expression: PROBE(floorFor(pointer)),
      returnByValue: true,
    });
    const data = JSON.parse(result.result.value);
    const tooSmall = data.offenders.filter((o) => o.label === 'plant too-small');
    const compliant = data.offenders.filter((o) => o.label === 'plant compliant');
    const rowCompliant = data.offenders.filter((o) => o.label === 'plant row-compliant');
    const rowSmall = data.offenders.filter((o) => o.label === 'plant row-small');
    const clipWider = data.offenders.filter((o) => o.label === 'plant clip-wider');
    const clipFoldReachable = (data.reachableLabels ?? []).includes('plant clip-fold');
    const hiddenClosed = (data.hiddenLabels ?? []).includes('plant in-closed');
    const openDetailsMeasured = data.offenders.some(
      (o) => o.label === 'plant in-open' && o.kind === 'small',
    );
    const closedNotCounted = !data.offenders.some((o) => o.label === 'plant in-closed');
    // ...and the summary that OPENS the closed one is not hidden by it: it is the only control that state shows.
    const summaryMeasured = !(data.hiddenLabels ?? []).includes('plant summary in-closed');
    if (
      tooSmall.length === 1 &&
      compliant.length === 0 &&
      rowCompliant.length === 0 &&
      rowSmall.length === 1 &&
      clipWider.length === 1 &&
      clipFoldReachable &&
      hiddenClosed &&
      openDetailsMeasured &&
      closedNotCounted &&
      summaryMeasured
    ) {
      console.log(
        `\nPLANT CAUGHT on ${page} at ${width}px: the 20px button was flagged, the 44px twin was not, a 16px box in a 44px row was not, the same box in a 22px row was, a control wider than the viewport stayed CLIPPED, one across the fold came back REACHABLE, a 20px button behind a closed disclosure came back HIDDEN and was not counted, and the same button behind an open one was measured and flagged`,
      );
    } else {
      chrome.kill();
      console.error(
        '  probe reported: ' +
          (data.offenders.map((o) => o.label + (o.clipped ? ' (clipped)' : '')).join(' | ') ||
            '(none)') +
          ` | total ${data.total}, offscreen ${data.offscreen}, covered ${data.covered}, clipped ${data.clipped}, reachable ${data.reachableByScroll}, reachableLabels ${JSON.stringify(data.reachableLabels)}`,
      );
      console.error(
        `\nPLANT NOT CAUGHT on ${page} at ${width}px: too-small flagged ${tooSmall.length} (want 1), compliant flagged ${compliant.length} (want 0), row-compliant flagged ${rowCompliant.length} (want 0), row-small flagged ${rowSmall.length} (want 1), clip-wider still clipped ${clipWider.length} (want 1), clip-fold reachable ${clipFoldReachable} (want true), in-closed hidden ${hiddenClosed} (want true), in-open measured ${openDetailsMeasured} (want true), in-closed not counted ${closedNotCounted} (want true), its summary measured ${summaryMeasured} (want true). The gate cannot prove it measures anything.`,
      );
      process.exit(2);
    }
  }
}

chrome.kill();
const elapsedSeconds = ((Date.now() - startedAt) / 1000).toFixed(1);
console.log(
  `\nelapsed: ${elapsedSeconds}s for ${rowCount} row(s) (${(elapsedSeconds / Math.max(rowCount, 1)).toFixed(2)} s/row) - of which ${(stateWaitMs / 1000).toFixed(1)}s was waiting for ${statesNeverArrived} state(s) that never arrived; the register's per-gate ceiling is 900s`,
);
console.log(
  `\n${measuredRows} page-state-width rows measured, ${unmeasured} not measured, ${offenders} control(s) under the floor - ${faceLine}`,
);
if (refusedModes.length) {
  console.log(
    `  ${refusedModes.length} pointer mode(s) refused: ${refusedModes.join(', ')} - those rows were not measured, ` +
      'and nothing here says they pass.',
  );
}
if (worst.length) {
  console.log(
    '  the floor is a rule, so every UNDER row above is a defect until it is fixed or the rule changes',
  );
}
if (labelCount) {
  console.log(
    `  ${labelCount} LABEL row(s) above: a label is not a press, and it is not in the floor number. The field it labels is the press, and that field ` +
      'clears the floor on its own box - checked per label, not assumed. A label whose field is missing, disabled ' +
      'or under the floor is counted as a press instead, so this line can never excuse a small control.',
  );
}
if (hiddenCount) {
  console.log(
    `  ${hiddenCount} HIDDEN control(s) above live inside a closed disclosure. They are not on screen in the state ` +
      'this run rendered, and this gate does not walk the open state, so nothing here says they pass. Opening the ' +
      'disclosure is a state, and a state the gate does not walk is a state nobody measured.',
  );
}
if (reachableCount) {
  console.log(
    `  ${reachableCount} REACHABLE control(s) above were not fully visible at rest and became fully visible once ` +
      'scrolled to. They are reachable and are NOT counted: a control across the fold is not a control a thumb ' +
      'cannot press. The test is a scroll and a second measurement, not a guess from the box.',
  );
}
if (clippedCount) {
  console.log(
    `  ${clippedCount} CLIPPED control(s) above: still cut by a viewport edge after scrolling to them. A different defect from a small target - ` +
      'a 72px row clipped by the fold is not a control that is hard to press - so it is counted separately and ' +
      'never folded into the floor number.',
  );
}
// THE POPULATION, NAMED. A gate that measures a sample and reports it as the product is the defect this list
// exists to make visible: every route with no harness page prints here with its reason, every run.
if (notCovered.length) {
  console.log(
    `\n  NOT COVERED: ${notCovered.length} route(s) in src/app that no harness page renders, so nothing here measures them:`,
  );
  for (const r of notCovered) console.log(`    ${r.route}: ${r.reason}`);
}
if (perPage.size) {
  const ranked = [...perPage.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  console.log(
    `\n  per page, across ${WIDTHS.length} width(s) and ${POINTER_MODES.length} pointer mode(s):`,
  );
  for (const [page, n] of ranked) {
    if (n === 0) continue;
    console.log(`    ${page}: ${n}`);
  }
  const clean = ranked.filter(([, n]) => n === 0).map(([page]) => page);
  if (clean.length) console.log(`    at zero: ${clean.join(', ')}`);
}

// The plant is a self-test of the instrument, not a verdict about the tree: it adds a control on purpose,
// so it is not compared against the baseline.
if (plant) process.exit(0);

const head = execSync('git rev-parse HEAD', { encoding: 'utf8' }).trim();

if (writeBaseline) {
  // A BASELINE FROM A DIRTY TREE RECORDS A SHA THAT DOES NOT CONTAIN THE CODE IT MEASURED. The file would name
  // a commit and describe a working tree, and every later comparison would be against a number nobody can
  // reproduce from that commit. Measured is not the same as reproducible, and a ratchet has to be both.
  if (planDirty) {
    console.error(
      '\nREFUSING to write a baseline: the working tree has uncommitted changes, so the sha this file would ' +
        'carry does not contain the code that was measured. Commit first, then measure.',
    );
    process.exit(2);
  }
  const body = {
    generated_by: 'node harness/check-target-size.mjs --write-baseline',
    measured_at_commit: head,
    measured_at_utc: new Date().toISOString(),
    command: `node harness/check-target-size.mjs --widths ${WIDTHS.join(',')} --pointers ${POINTER_MODES.join(',')}`,
    widths: WIDTHS,
    // `pages` keeps its name for the readers that already parse it, and now holds the ROW names - a page, or a
    // page/state. A file that still lists bare page names is a file measured before the state dimension existed,
    // and the sameSet refusal below says so by name rather than comparing two different populations.
    pages: ROW_LABELS,
    pointer_modes: POINTER_MODES,
    under_floor: offenders,
    // WHAT THE NUMBER IS MADE OF. `under_floor` is PRESSES: a target a thumb has to hit. `under_floor_labels_accepted`
    // is a separate population - a label whose field is the press - and it is recorded beside the ratchet rather
    // than inside it, because a label cannot be fixed and must not be able to make the ratchet look like it moved.
    under_floor_presses: offenders,
    under_floor_labels_accepted: labelCount,
    clipped_by_viewport_edge: clippedCount,
    measured_rows: measuredRows,
    per_page: Object.fromEntries(
      [...perPage.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])),
    ),
    per_page_labels: Object.fromEntries(
      [...perPageLabels.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])),
    ),
    note: 'A RATCHET: it may only go down. Raising it is a decision with a reason, written in the commit that raises it.',
  };
  writeFileSync(BASELINE, JSON.stringify(body, null, 2) + '\n', 'utf8');
  // THE FILE THIS GATE READS BACK HAS TO PASS THE REPOSITORY'S OWN FORMAT GATE. JSON.stringify expands the
  // short `widths` and `pointer_modes` arrays and prettier keeps them on one line, so a freshly written
  // baseline was an unformatted file the moment it was committed - and check-format.mjs now judges the commit
  // as well as the working tree, so it would name the baseline in the very commit that refreshed it. The
  // writer therefore formats what it wrote, with the same prettier the format gate runs, and refuses rather
  // than leaving a file the next gate will reject. Measured 30 Dec 2026: the d995308 baseline differed from
  // prettier's output in exactly those two arrays.
  const prettier = new URL('../../../node_modules/.bin/prettier', import.meta.url);
  const formatted = spawnSync(fileURLToPath(prettier), ['--write', fileURLToPath(BASELINE)], {
    encoding: 'utf8',
  });
  if (formatted.status !== 0) {
    console.error(
      '\nREFUSING to leave a baseline the format gate will reject: prettier could not run (' +
        `${formatted.error?.message ?? formatted.stderr?.trim() ?? 'no output'}). Run ` +
        '`npx prettier --write apps/web/harness/target-size.baseline.json` and commit the result with the baseline.',
    );
    process.exit(2);
  }
  console.log(`\nbaseline written: ${offenders} control(s) under the floor at ${head.slice(0, 9)}`);
  process.exit(0);
}

if (!existsSync(BASELINE)) {
  console.error(
    '\nREFUSING a verdict: there is no baseline (harness/target-size.baseline.json). A gate that reports every ' +
      'known defect red on its first run gets routed around. Run --write-baseline once, commit the file with the ' +
      'sha it was measured at, and the gate becomes a ratchet.',
  );
  process.exit(2);
}

const baseline = JSON.parse(readFileSync(BASELINE, 'utf8'));
// THE BASELINE CAN CARRY ITS OWN DISQUALIFICATION, and then the run says so before it says anything else. A
// ratchet file measured by a gate that has since been shown to count three populations as one cannot be a
// starting point: a comparison against it is a comparison against a number nobody can reproduce.
if (baseline._read_me_first) {
  console.log(`\nBASELINE DISQUALIFIED: ${baseline._read_me_first}`);
  console.log('  this run is a measurement, not a verdict against that file.');
}
if (!baseline.measured_at_commit) {
  console.error(
    '\nREFUSING a verdict: the baseline carries no measured_at_commit. A number without the sha it was measured ' +
      'at cannot be checked, and an uncheckable baseline is a policy rather than a measurement.',
  );
  process.exit(2);
}

// A DISQUALIFIED BASELINE GETS NO VERDICT. It was measured by a gate that has since been shown to count three
// populations as one, so a comparison against it would be a comparison against a number nobody can reproduce -
// and a "no new offenders" line from it would read as a pass. The run still measures and still prints every row;
// it just refuses to grade itself against a file that says it cannot be graded.
if (baseline._read_me_first) {
  console.log(
    `\nNO VERDICT: ${offenders} press target(s) under the floor, ${clippedCount} clipped, ${reachableCount} reachable-by-scroll, ${hiddenCount} hidden-in-disclosure, ${labelCount} label(s) accepted - measured ` +
      `on ${planBranch} at ${planCommit}, and that is all this run claims. The baseline is disqualified, so nothing ` +
      'here is called fixed and nothing is called a regression. Re-measure it with --write-baseline in one full run ' +
      'and write it in the same commit as the fixes.',
  );
  // 78, NOT 0: the register reads the exit code, and this run reached no verdict. A zero here is the
  // sentence and the code disagreeing, which is how a row that measured nothing gets counted green.
  process.exit(78);
}

// A NARROWED RUN CANNOT CONFIRM OR REFUTE A BASELINE. The baseline is measured over a page set and a width
// set; a caller may legitimately narrow both - the variance lane ran --widths 320,390,1440 --pages reports,pos
// to look at two screens - and the ratchet then compared 6 page-width rows against a baseline of 38 and
// reported "stale, measured 3". The number was about the caller's invocation and read as a verdict about the
// tip. The gate knows both populations, so it says so instead of concluding.
const baselinePages = Array.isArray(baseline.pages) ? baseline.pages : null;
const baselineWidths = Array.isArray(baseline.widths) ? baseline.widths : null;
// THE TWO POPULATIONS HAVE TO BE THE SAME ONE, AND THEY WERE NOT. `pages` in the baseline file holds the ROW
// labels - a page, or a page/state - because a state is a row of the ratchet (see the writer, which says so in
// its own comment). This comparison read it against PAGES, the 34 page NAMES, so a baseline of 48 rows could
// never match a sweep of 34 pages and the gate refused every default run: measured 29 Dec 2026, run 52392006234
// on 1fd945c3 printed "this run covered 34 page(s) ... the baseline was measured over 48 page(s)" after 587.8s
// of measuring 328 rows. The fix is to compare the population the baseline actually records, which also keeps
// a narrowed run refusing - a --pages pos run has a different row set, not a different page count.
const samePages =
  !baselinePages ||
  (baselinePages.length === ROW_LABELS.length &&
    ROW_LABELS.every((p) => baselinePages.includes(p)));
const sameWidths =
  !baselineWidths ||
  (baselineWidths.length === WIDTHS.length && WIDTHS.every((w) => baselineWidths.includes(w)));
if (!samePages || !sameWidths) {
  console.log(
    `\nNOT MEASURED against the baseline: this run covered ${thisRowLabels.length} row label(s) ` +
      `${thisRowLabels.length === ROW_LABELS.length ? '' : `of a population of ${ROW_LABELS.length} `}at ${WIDTHS.length} width(s), ` +
      `the baseline was measured over ${baselinePages?.length ?? '?'} row label(s) at ${baselineWidths?.length ?? '?'} width(s). ` +
      `A narrowed run cannot confirm or refute a baseline: ${offenders} control(s) under the floor here says ` +
      'nothing about the tip. Re-run with the default pages and widths to get a verdict.',
  );
  // 78, NOT 0. This sentence is the whole point: the run did not grade the tip, so it is NOT MEASURED and
  // the register must count it as such rather than as a green row with a caveat beside it.
  process.exit(78);
}

// A RUN WITH A DIFFERENT POPULATION CANNOT CONFIRM OR REFUTE THE BASELINE. The baseline is measured over a
// page list, a width list and a pointer-mode list; a caller may narrow any of them, and comparing a narrowed
// run against the full number reports a verdict about an invocation. The gate knows both populations, so it
// says so instead of concluding.
const sameSet = (a, b) =>
  !Array.isArray(b) || (a.length === b.length && a.every((x) => b.includes(x)));
if (
  !sameSet(ROW_LABELS, baseline.pages) ||
  !sameSet(WIDTHS, baseline.widths) ||
  !sameSet(POINTER_MODES, baseline.pointer_modes)
) {
  console.log(
    `\nNOT MEASURED against the baseline: this run covered ${MEASURED_PAGES.length} page(s) ` +
      `${MEASURED_PAGES.length === PAGES.length ? '' : `of a population of ${PAGES.length} `}at ${WIDTHS.length} width(s) ` +
      `and ${POINTER_MODES.length} pointer mode(s); the baseline was measured over ${baseline.pages?.length ?? '?'} ` +
      `page(s) at ${baseline.widths?.length ?? '?'} width(s) and ${baseline.pointer_modes?.length ?? '?'} mode(s). ` +
      `${offenders} control(s) under the floor here says nothing about the tip. Re-run with the baseline's population ` +
      'to get a verdict.',
  );
  // 78, NOT 0, for the same reason: a narrowed population is not a verdict about the baseline.
  process.exit(78);
}

if (offenders > baseline.under_floor) {
  const newOnes = offenders - baseline.under_floor;
  console.error(
    `\nFAIL: ${offenders} control(s) under the floor, baseline ${baseline.under_floor} (measured at ` +
      `${baseline.measured_at_commit.slice(0, 9)}). ${newOnes} NEW offender(s) - the ratchet does not go up.`,
  );
  process.exit(1);
}

if (offenders < baseline.under_floor) {
  console.error(
    `\nFAIL: the baseline is stale. Measured ${offenders}, baseline ${baseline.under_floor} at ` +
      `${baseline.measured_at_commit.slice(0, 9)}. The ratchet only goes down, so lower it in the SAME commit ` +
      'as the fix: node harness/check-target-size.mjs --write-baseline',
  );
  process.exit(1);
}

// PER PAGE, AND ONLY WHEN THE BASELINE HAS THE NUMBERS. A total that matches is not a pass if one screen
// gained offenders and another lost the same number: that is a swap, and the page that gained is a
// regression the total hides.
if (baseline.per_page) {
  const rose = [];
  const fell = [];
  const unseen = [];
  for (const [page, recorded] of Object.entries(baseline.per_page)) {
    if (!measuredPages.has(page)) {
      unseen.push(page);
      continue;
    }
    const now = perPage.get(page) ?? 0;
    if (now > recorded) rose.push({ page, recorded, now });
    if (now < recorded) fell.push({ page, recorded, now });
  }
  if (rose.length) {
    console.error('\nFAIL: the total matches but these page(s) went UP - a swap is not a pass:');
    for (const r of rose) console.error(`  ${r.page}: ${r.recorded} -> ${r.now}`);
    process.exit(1);
  }
  if (fell.length) {
    console.error(
      '\nFAIL: these page(s) went DOWN and the per-page ratchet was not lowered in this commit:',
    );
    for (const f of fell) console.error(`  ${f.page}: ${f.recorded} -> ${f.now}`);
    console.error('  Run: node harness/check-target-size.mjs --write-baseline');
    process.exit(1);
  }
  if (unseen.length) {
    console.log(
      `  per page: ${unseen.length} page(s) in the baseline were not measured in this run (${unseen.join(', ')}), so their rows say nothing here`,
    );
  }
  console.log(
    '  per page: every measured page is exactly at its recorded number, none up and none down',
  );
}

console.log(
  `\nOK: ${offenders} control(s) under the floor, exactly the baseline measured at ` +
    `${baseline.measured_at_commit.slice(0, 9)}. No new offenders, none fixed without the baseline moving.`,
);
if (baseline.burn_down_starts) {
  console.log(
    `  burn-down: this number is expected to fall from ${baseline.burn_down_starts} - by shape, not by page. ` +
      'A ratchet that holds a count forever is not stable, it is stuck.',
  );
}
// THE SECTIONS, AND THE TOTAL THAT SAYS WHAT IT COVERED. A full run prints one line per declared
// section; a --section run prints only its own. A declared section that measured no page is NOT RUN
// and the sweep fails, because a section that vanished is a hole and a hole reads as clean.
const sectionSha = head;
const sectionRows = [...measuredPages].map((page) => ({
  page,
  offenders: perPage.get(page) ?? 0,
}));
const sectionsGreen = SECTION
  ? (() => {
      const bucket = sectionRows.filter((r) => sectionOfPage(r.page) === SECTION);
      const bad = bucket.filter((r) => r.offenders > 0).length;
      console.log(
        `SECTION target-size ${SECTION}: ${bad === 0 ? 'PASS' : 'FAIL'} - ${bucket.length} page(s) measured, ${bad} with a finding, at ${sectionSha}`,
      );
      return bucket.length > 0 && bad === 0;
    })()
  : printSections({
      gate: 'target-size',
      rows: sectionRows,
      sha: sectionSha,
      verdict: 'PASS',
      unit: 'page',
    });
process.exit(sectionsGreen ? 0 : 1);
