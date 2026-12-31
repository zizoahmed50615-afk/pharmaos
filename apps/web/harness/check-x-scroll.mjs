// X-SCROLL GATE: a scroller that hides something a row needs is a defect; a scroller that is meant to
// scroll is a design. This gate names which, per element, instead of counting.
//
// WHY THIS AXIS EXISTS. Every instrument in this harness measured the page vertically. `clippedText` looks
// at `overflow: hidden` and `clip`; `scrollBoxes` looks at `overflow-y`. So a horizontal scroller was
// invisible to both, and the POS lane found one at 1024: a cart row scrolled inside an `overflow-x-auto`
// wrapper, with the medicine name, the quantity and the price off-screen while the row's tail - the chips
// and the serial - was what a person could read. The state's assertion passed at all three widths because
// it asked whether a scroller exists, not whether a row can be read.
//
// THE THREE STATES. A horizontal scroller is not a defect by itself:
//   fits          content is not wider than the box; nothing to see here
//   intended      content overflows and the element DECLARES that it is meant to scroll, with
//                 `data-hscroll="intended"` written on it by whoever decided so
//   hides         content overflows and no such declaration exists
// The verdict fails on `hides` and on nothing else.
//
// AN INFERRED EXEMPTION IS AN EXCLUSION. The first version of this gate excused anything that looked like it
// was meant to scroll - a table, a tab strip, four near-equal siblings - and on its first full run it excused
// a 640px data table inside a 508px column at 1024, at the width where the design says that table should have
// collapsed to cards. That WAS the defect, and the gate had a rule that made it invisible. An element's kind
// says nothing about whether it should scroll: a table at a width its own breakpoint says it collapsed at is
// exactly what this gate is for. So the exemption is declared, never inferred, and the cost of that rule is a
// red row until a person writes `data-hscroll="intended"` on the element that deserves it.
//
// RTL IS THE CASE THAT GETS GOT WRONG. In a right-to-left row the logical start is the RIGHT edge, so a
// scroller parked at its start hides the row's END (the chips), and a scroller parked at its end hides the
// row's START - the medicine name. An LTR-blinkered check reports the wrong end as hidden and a fix built
// on it moves the defect instead of closing it. So the hidden side is computed from each child's own rect
// against the scroller's client box, never from scroll arithmetic, and then labelled through the element's
// own `direction`: a child beyond the right edge is the logical START in RTL and the logical END in LTR.
//
// THE PLANT, BOTH WAYS. A gate that has only ever said "clean" cannot be told from a gate that is broken,
// so `--self-test` renders two fixtures: a cart-like row whose first cell sits outside the box (must be
// `hides`, and must name that cell as the logical start) and a table wider than its box (must be
// `intended`, and must not fail). If either is classified wrongly the gate exits 2 rather than claiming a
// pass it cannot prove.
//
// Usage: node harness/check-x-scroll.mjs [--widths 390,1440] [--pages pos,inventory,...] [--self-test]

import { spawn } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { measuredOn } from './measured-on.mjs';
import { printSections, requestedSection, sectionOfPage } from './sections.mjs';
import { requireProductFace } from './font-guard.mjs';
import { attachFetch } from './net.mjs';

const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = argv.indexOf(flag);
  return at === -1 ? fallback : argv[at + 1];
};
const WIDTHS = value('--widths', '390,1440')
  .split(',')
  .map(Number)
  .filter((n) => Number.isFinite(n) && n > 0);
const DIST = process.env.HARNESS_DIST || '/tmp/harness/dist';
// THE PAGE THIS MEASURES IS BUILT BY ANOTHER STEP, AND IT WAS NOT THERE. In CI on 22 Dec the
// bundle was rendered five steps after this gate ran, so it swept an empty path and printed no
// population sentence at all - which reads as a gate that forgot to say what it measured rather
// than a job that ran things in the wrong order. Exit 78 is what gate.mjs counts as COULD-NOT-RUN.
if (!existsSync(`${DIST}/page.html`)) {
  console.error(
    `NOT MEASURED  x-scroll: no harness bundle at ${DIST}/page.html. Nothing was measured, so this is not a pass - run render.mjs first.`,
  );
  process.exit(78);
}
const CHROME = process.env.CHROME || '/usr/bin/google-chrome-stable';
const PORT = Number(process.env.XSCROLL_PORT || 9443);

// THE POPULATION IS THE ROUTE TREE, NOT A HAND-WRITTEN LIST. The same file check:target-size derives its
// pages from, so the two gates cannot disagree about which screens exist.
const pageBook = JSON.parse(
  readFileSync(new URL('./target-size-pages.json', import.meta.url), 'utf8'),
);
const ALL_PAGES = [
  ...new Set([
    ...Object.values(pageBook.mapping).filter((v) => typeof v === 'string'),
    ...(pageBook.harness_only ?? []),
  ]),
];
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
const requested = value('--pages');
if (requested) {
  const unknown = requested
    .split(',')
    .map((p) => p.trim())
    .filter(Boolean)
    .filter((p) => !ALL_PAGES.includes(p));
  if (unknown.length) {
    console.error(
      `REFUSING: --pages named ${unknown.join(', ')}, which the harness does not have. Known: ${ALL_PAGES.join(', ')}`,
    );
    process.exit(2);
  }
}
const PAGES = requested
  ? SWEEP_PAGES.filter((p) =>
      requested
        .split(',')
        .map((x) => x.trim())
        .includes(p),
    )
  : SWEEP_PAGES;
// A SECTION IS A PART OF THE SAME SWEEP, NOT A DIFFERENT ONE: same renderer, same widths, same
// classifier - only the page list is cut. `--section shell` runs that section alone and prints its
// own line with its row count and the sha it measured, so a red names its section instead of a
// twelve-minute sweep.
const SECTION = requestedSection(argv);


// A STATE IS A PAGE PLUS ITS SELECTORS. The resting POS page has an empty cart, so the cart row the POS
// lane found at 1024 is not on it - a page-only sweep would report the defect's screen as clean. `--state`
// renders a declared state the same way render.mjs does: its own page, plus every selector it names as a
// query parameter. A state that cannot be found is refused rather than skipped.
const stateNames = argv
  .flatMap((a, i) => (a === '--state' ? [argv[i + 1]] : []))
  .filter(Boolean)
  .flatMap((v) => v.split(','))
  .map((v) => v.trim())
  .filter(Boolean);
const SELECTOR_KEYS = [
  'cart',
  'open',
  'error',
  'plant',
  'drawer',
  'tab',
  'query',
  'range',
  'role',
  'clicks',
  'ddi',
  'ddiDelay',
  'scroll',
  'hang',
];
// THE REGISTRY IS READ EVEN WHEN NO STATE WAS ASKED FOR. A page sweep renders each route's resting page and
// nothing else: not a tab, not a dialog, not a drawer. The supplier tab was never opened by any sweep in this
// programme, and a run that says nothing about the 169 declared states reads as though the pages WERE the
// states. So the registry is always loaded, and the run always says how much of it it rendered.
const { STATES } = await import('./states.mjs');
const stateTotal = Object.keys(STATES).length;
let stateRows = [];
if (stateNames.length) {
  const missing = stateNames.filter((n) => !STATES[n]);
  if (missing.length) {
    console.error(
      `REFUSING: --state named ${missing.join(', ')}, which harness/states does not declare.`,
    );
    process.exit(2);
  }
  stateRows = stateNames.map((n) => {
    const def = STATES[n];
    const qs = SELECTOR_KEYS.filter((k) => typeof def[k] === 'string' && def[k] !== '')
      .map((k) => `&${k}=${encodeURIComponent(def[k])}`)
      .join('');
    return { label: `state ${n}`, page: def.page, qs };
  });
}

// ------------------------------------------------------------------ measurement
const EXPR = `(() => {
  const pathOf = (el) => {
    const parts = [];
    for (let n = el; n && n.nodeType === 1 && parts.length < 6; n = n.parentElement) {
      let s = n.tagName.toLowerCase();
      if (n.id) { s += '#' + n.id; parts.unshift(s); break; }
      const cls = (n.getAttribute('class') || '').split(/\\s+/).filter(Boolean).slice(0, 2);
      if (cls.length) s += '.' + cls.join('.');
      const idx = n.parentElement ? [...n.parentElement.children].indexOf(n) : 0;
      parts.unshift(s + ':nth-child(' + (idx + 1) + ')');
    }
    return parts.join('>');
  };
  const ownText = (el) => [...el.childNodes]
    .filter((n) => n.nodeType === 3)
    .map((n) => n.textContent || '')
    .join(' ')
    .replace(/\\s+/g, ' ')
    .trim();
  const scrollers = [];
  const all = document.querySelectorAll('body *');
  for (let i = 0; i < all.length; i += 1) {
    const el = all[i];
    const cs = getComputedStyle(el);
    if (cs.overflowX !== 'auto' && cs.overflowX !== 'scroll') continue;
    const box = el.getBoundingClientRect();
    if (box.width <= 0 || box.height <= 0) continue;
    const overflows = el.scrollWidth > el.clientWidth + 1;
    // WHICH CHILDREN ARE UNREACHABLE, BY RECT. Not by scrollLeft: the arithmetic differs per direction and
    // per browser, and the question is not "how far has it scrolled" but "what can a person not see".
    // CHARGED ONCE, TO THE SCROLLER THAT OWNS THE OVERFLOW. A scroller nested inside a plain parent used to
    // be counted twice: once as its own row, and once as "1 cell whose own text is wider than its own box"
    // (and as children with text outside the box) on the parent. The second charge could not be cleared by
    // any declaration - the cell rule is read before the declaration rule - so a screen that scrolls
    // sideways on purpose inside a parent that does not scroll could never go green. That is the audit
    // sheet at 390: main is 390 of 390 and the sheet inside it is 340 of 1222. A descendant inside another
    // measured scroller is charged to that scroller, on its own row, where it must be declared or fail.
    const isMeasuredScroller = (node) => {
      const st = getComputedStyle(node);
      return st.overflowX === 'auto' || st.overflowX === 'scroll';
    };
    // A node that IS a scroller, or that sits inside one before reaching this element, owns its own
    // overflow: it is measured on its own row. This element is not charged for it.
    const ownedByInnerScroller = (node) => {
      if (isMeasuredScroller(node)) return true;
      let p = node.parentElement;
      while (p && p !== el) {
        if (isMeasuredScroller(p)) return true;
        p = p.parentElement;
      }
      return false;
    };
    const hidden = [];
    const kids = el.querySelectorAll('*');
    for (let k = 0; k < kids.length; k += 1) {
      const kid = kids[k];
      if (ownedByInnerScroller(kid)) continue;
      const text = ownText(kid);
      if (!text) continue;
      const r = kid.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) continue;
      const beyondRight = r.left >= box.right - 1;
      const beyondLeft = r.right <= box.left + 1;
      if (!beyondRight && !beyondLeft) continue;
      // LOGICAL SIDE, THROUGH THE ELEMENT'S OWN DIRECTION. RTL starts at the right edge, so a child past
      // the right edge is the row's START; in LTR the same child is the row's END.
      const rtl = cs.direction === 'rtl';
      const side = beyondRight === rtl ? 'logical-start' : 'logical-end';
      hidden.push({ text: text.slice(0, 60), side, path: pathOf(kid) });
    }
    let widest = null;
    for (let k = 0; k < el.children.length; k += 1) {
      const kid = el.children[k];
      const w = Math.round(kid.getBoundingClientRect().width);
      if (!widest || w > widest.width) {
        widest = { width: w, tag: kid.tagName.toLowerCase(), text: ownText(kid).slice(0, 40) };
      }
    }
    // A STRIP, NOT A ROW. Four sibling items of one kind are a strip only when they are NEAR-EQUAL in width -
    // a tab strip, a chip row, a column set. A cart row's cells are wildly unequal (a long medicine name
    // against a stepper against a price), so counting siblings alone would excuse exactly the row this gate
    // exists for. The ratio is measured here so the judgement can be read and argued with.
    // THE CELL-LEVEL RULE, AND IT IS THE ONE THE DEFECT NEEDED. A nowrap cell whose TEXT is wider than its
    // own box has no rect outside the scroller - the cell's box is the table's width - so a rect-only rule
    // reports "fits" while the text is painted outside and clipped. This is where the nowrap lives, so this
    // is what gets named. scrollWidth against clientWidth on the element that holds the text.
    const clippedCells = [];
    const cells = el.querySelectorAll('td, th, span, div, a, button, p, li');
    for (let c = 0; c < cells.length; c += 1) {
      const cell = cells[c];
      if (ownedByInnerScroller(cell)) continue;
      // A SCREEN-READER LABEL IS CLIPPED ON PURPOSE: a 1px box holding text nobody sees. clippedText already
      // excludes them by the same rule, and the first run of this arm charged four sr-only labels in the nav.
      if (cell.clientWidth <= 1 || cell.getBoundingClientRect().width <= 1) continue;
      if (cell.scrollWidth <= cell.clientWidth + 1) continue;
      const t = (cell.textContent || '').replace(/\\s+/g, ' ').trim();
      if (!t) continue;
      clippedCells.push({ path: pathOf(cell), text: t.slice(0, 60), clientWidth: cell.clientWidth, scrollWidth: cell.scrollWidth });
    }
    const tagWidths = {};
    for (let k = 0; k < el.children.length; k += 1) {
      const kid = el.children[k];
      const t = kid.tagName.toLowerCase();
      const w = Math.round(kid.getBoundingClientRect().width);
      (tagWidths[t] ||= []).push(w);
    }
    let strip = null;
    for (const [t, widths] of Object.entries(tagWidths)) {
      if (widths.length < 4) continue;
      const min = Math.min(...widths);
      const max = Math.max(...widths);
      if (min > 0 && max / min <= 1.5) strip = { tag: t, count: widths.length, minWidth: min, maxWidth: max };
    }
    scrollers.push({
      path: pathOf(el),
      direction: cs.direction,
      clientWidth: el.clientWidth,
      scrollWidth: el.scrollWidth,
      scrollLeft: Math.round(el.scrollLeft),
      overflows,
      hasTable: !!el.querySelector('table, thead'),
      role: el.getAttribute('role'),
      declared: el.getAttribute('data-hscroll'),
      childCount: el.children.length,
      clippedCells,
      clippedCellCount: clippedCells.length,
      strip,
      widest,
      hiddenCount: hidden.length,
      hidden,
    });
  }
  return JSON.stringify({ scrollers, pageMissing: document.documentElement.dataset.harnessPageMissing ?? null, renderedPage: document.documentElement.dataset.harnessPage ?? null });
})()`;

// THE VERDICT IS A PURE FUNCTION OF WHAT WAS MEASURED, and the self-test goes through the same one, so a
// fixture that proves the arms and a live page cannot disagree about what a classification means.
export function classify(s) {
  // THE CELL RULE COMES FIRST, AND IT IS INDEPENDENT OF THE SCROLLER'S OWN OVERFLOW. A cell whose text is wider
  // than the cell is a defect whether or not the scroller overflows: the scroller can be exactly as wide as its
  // content while a nowrap cell paints its text past its own box and clips it. This is the rule whose absence
  // made this gate PASS on the build where the cart defect existed.
  if (s.clippedCellCount)
    return {
      verdict: 'hides',
      why:
        `${s.clippedCellCount} cell(s) whose own text is wider than their own box (scroller ${s.clientWidth} of ${s.scrollWidth}px): ` +
        'the rects are all inside, and the text is painted outside and clipped',
      cells: s.clippedCells,
    };
  if (!s.overflows) return { verdict: 'fits', why: '' };
  // DECLARED, NOT INFERRED. Nothing about the element's kind earns an exemption; only a person saying so does.
  if (s.declared === 'intended')
    return { verdict: 'intended', why: 'declares data-hscroll="intended"' };
  if (!s.hiddenCount)
    return {
      verdict: 'fits',
      why: 'overflows its box and every child with text is inside it, with no cell text clipped',
    };
  const start = s.hidden.filter((h) => h.side === 'logical-start').length;
  const end = s.hidden.filter((h) => h.side === 'logical-end').length;
  const shape = s.hasTable
    ? 'a table'
    : s.role === 'tablist'
      ? 'a tab strip'
      : `${s.childCount} child(ren)`;
  return {
    verdict: 'hides',
    why:
      `${s.hiddenCount} child(ren) with text outside the box (${start} at the logical start, ${end} at the logical end) ` +
      `in ${shape}, and nothing declares it meant to scroll`,
  };
}

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

const chrome = spawn(CHROME, [
  '--headless=new',
  '--disable-gpu',
  '--no-sandbox',
  '--hide-scrollbars',
  `--user-data-dir=/tmp/chrome-xscroll-${process.pid}`,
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
  console.error('NOT RUN  chrome never answered, so no scroller was measured');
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

const measure = async (url, width) => {
  await send(
    'Emulation.setDeviceMetricsOverride',
    { width, height: 844, deviceScaleFactor: 1, mobile: width < 500 },
    S,
  );
  await send('Page.navigate', { url }, S);
  await wait(3200);
  // THE FACE COMES BEFORE THE MEASUREMENT. A scroller's overflow depends on how wide the text sets, and
  // the text sets in whatever face the machine has unless the product's own face is loaded - which is how
  // these rows were clean on the build box and red on the runner for the same sha.
  if (!faceChecked) {
    const evaluate = async (expression) => {
      const r = await send(
        'Runtime.evaluate',
        { expression, returnByValue: true, awaitPromise: true },
        S,
      );
      return r.result.result.value;
    };
    faceLine = await requireProductFace(evaluate, 'x-scroll');
    faceChecked = true;
  }
  const ev = await send('Runtime.evaluate', { expression: EXPR, returnByValue: true }, S);
  return JSON.parse(ev.result.result.value || '{}');
};
let faceChecked = false;
let faceLine = '';

/* ---------------------------------------------------------------- self-test */
if (argv.includes('--self-test')) {
  // PLANT A: a cart-like row. One logical row, three cells, the first one outside the box because the row
  // is 520px wide inside a 320px scroller. RTL, so the first cell is the one at the RIGHT and the row's
  // start is what a person cannot reach - the shape the POS lane found.
  const rowFixture = `<!doctype html><html dir="rtl" lang="ar"><body style="margin:0">
    <div id="row" style="width:320px;overflow-x:auto;direction:rtl;white-space:nowrap">
      <div style="display:inline-block;width:180px">بانادول 500 مجم</div>
      <div style="display:inline-block;width:160px">الكمية 2</div>
      <div style="display:inline-block;width:180px">السعر 25.00</div>
    </div>
    <script>document.getElementById('row').scrollLeft = -9999;</script>
  </body></html>`;
  // PLANT B: a data table wider than its box and NOT declared. Under the declared-only rule this is the
  // defect, not an exemption - a table at a width where its own breakpoint says it collapsed is exactly what
  // this gate exists for, and the first version of the gate excused it.
  const tableFixture = `<!doctype html><html dir="rtl" lang="ar"><body style="margin:0">
    <div id="wrap" style="width:320px;overflow-x:auto;direction:rtl">
      <table style="width:900px"><thead><tr><th>الصنف</th><th>الكمية</th><th>السعر</th><th>الصلاحية</th></tr></thead>
      <tbody><tr><td>بانادول</td><td>2</td><td>25.00</td><td>2027-01-01</td></tr></tbody></table>
    </div>
  </body></html>`;
  // PLANT C: the same table with the declaration a person writes when they mean it. This is the only way an
  // element earns `intended`, so the fixture proves the exemption is reachable and not merely theoretical.
  const declaredFixture = tableFixture.replace(
    'id="wrap" style="width:320px;overflow-x:auto;direction:rtl"',
    'id="wrap" data-hscroll="intended" style="width:320px;overflow-x:auto;direction:rtl"',
  );
  const row = await measure(`data:text/html;charset=utf-8,${encodeURIComponent(rowFixture)}`, 390);
  const table = await measure(
    `data:text/html;charset=utf-8,${encodeURIComponent(tableFixture)}`,
    390,
  );
  const rowVerdict = row.scrollers.map(classify);
  // PLANT D: THE SHAPE THE DEFECT ACTUALLY HAS. A nowrap cell whose text is longer than its column, inside a
  // scroller whose children all sit inside it. Every rect is clean and the text is painted outside its cell -
  // which is why a rect-only rule reported "fits" on the build where this was broken. A plant that injects a
  // child outside the box proves the gate catches that; it does not prove the gate catches this.
  const nowrapFixture = `<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
  <body style="margin:0"><div style="width:320px;overflow-x:auto;direction:rtl">
    <table style="width:320px;table-layout:fixed"><tbody><tr>
      <td style="white-space:nowrap;overflow:hidden;max-width:80px">أموكسيسيلين 500 مجم + كلافولانيك أسيد 125 مجم أقراص مغلفة</td>
      <td style="max-width:80px">2</td><td style="max-width:80px">25.00</td>
    </tr></tbody></table>
  </div></body></html>`;
  const nowrap = await measure(
    `data:text/html;charset=utf-8,${encodeURIComponent(nowrapFixture)}`,
    390,
  );
  // PLANT E: THE SHAPE THE AUDIT SHEET HAS. A declared scroller inside a plain parent, and the same
  // fixture with the declaration removed. The first must read (parent fits, inner intended); the second
  // must read (parent fits, inner hides) - the failure MOVES to the element that owns it, it does not
  // disappear. That pair is what makes the charge-once rule an instrument rather than a silencer.
  const nestedFixture = `<!doctype html><html dir="rtl" lang="ar"><body style="margin:0">
    <main id="outer" style="width:390px;overflow-x:auto">
      <div id="inner" style="width:340px;overflow-x:auto">
        <table style="width:900px"><thead><tr><th>الوقت</th><th>المرجع</th><th>المستخدم</th><th>المبلغ</th><th>التفاصيل</th></tr></thead>
        <tbody><tr><td>19:20</td><td>فاتورة INV-1</td><td>مصطفى</td><td>25.00</td><td>اعرض</td></tr></tbody></table>
      </div>
    </main>
  </body></html>`;
  const nestedDeclaredFixture = nestedFixture.replace(
    'id="inner" style="width:340px;overflow-x:auto"',
    'id="inner" data-hscroll="intended" style="width:340px;overflow-x:auto"',
  );
  const nestedDeclared = await measure(
    `data:text/html;charset=utf-8,${encodeURIComponent(nestedDeclaredFixture)}`,
    390,
  );
  const nestedPlain = await measure(
    `data:text/html;charset=utf-8,${encodeURIComponent(nestedFixture)}`,
    390,
  );
  const nestedDeclaredVerdict = nestedDeclared.scrollers.map(classify);
  const nestedPlainVerdict = nestedPlain.scrollers.map(classify);
  const declared = await measure(
    `data:text/html;charset=utf-8,${encodeURIComponent(declaredFixture)}`,
    390,
  );
  const nowrapVerdict = nowrap.scrollers.map(classify);
  const tableVerdict = table.scrollers.map(classify);
  const declaredVerdict = declared.scrollers.map(classify);
  const rowOk = rowVerdict.length === 1 && rowVerdict[0].verdict === 'hides';
  const rowNamesStart =
    rowOk && (row.scrollers[0].hidden ?? []).some((h) => h.side === 'logical-start');
  const tableOk = tableVerdict.length === 1 && tableVerdict[0].verdict === 'hides';
  const nowrapOk = nowrapVerdict.length === 1 && nowrapVerdict[0].verdict === 'hides';
  const declaredOk = declaredVerdict.length === 1 && declaredVerdict[0].verdict === 'intended';
  // Outer first, inner second: the fixture nests them in that order and the sweep walks the DOM.
  const nestedDeclaredOk =
    nestedDeclaredVerdict.length === 2 &&
    nestedDeclaredVerdict[0].verdict === 'fits' &&
    nestedDeclaredVerdict[1].verdict === 'intended';
  const nestedPlainOk =
    nestedPlainVerdict.length === 2 &&
    nestedPlainVerdict[0].verdict === 'fits' &&
    nestedPlainVerdict[1].verdict === 'hides';
  console.log(
    `self-test: cart row -> ${rowVerdict.map((v) => v.verdict).join(',') || 'none'}` +
      ` (names the logical start: ${rowNamesStart}); undeclared table -> ${tableVerdict.map((v) => v.verdict).join(',') || 'none'}` +
      `; declared table -> ${declaredVerdict.map((v) => v.verdict).join(',') || 'none'}` +
      `; nowrap cell in a clean scroller -> ${nowrapVerdict.map((v) => v.verdict).join(',') || 'none'}` +
      `; declared scroller inside a plain parent -> ${nestedDeclaredVerdict.map((v) => v.verdict).join(',') || 'none'}` +
      `; the same with no declaration -> ${nestedPlainVerdict.map((v) => v.verdict).join(',') || 'none'}`,
  );
  chrome.kill('SIGKILL');
  if (
    !rowOk ||
    !rowNamesStart ||
    !tableOk ||
    !declaredOk ||
    !nowrapOk ||
    !nestedDeclaredOk ||
    !nestedPlainOk
  ) {
    console.error(
      'SELF-TEST FAILED  six arms: a cart row that hides its first cell is "hides" and names it as the logical ' +
        'start; a wide table with no declaration is ALSO "hides" (an inferred exemption is an exclusion); the ' +
        'same table carrying data-hscroll="intended" is "intended"; a nowrap cell whose text is wider than ' +
        'its column, in a scroller whose children all sit inside it, is "hides" - that one is the shape the ' +
        'real defect had, and a plant that only injects a child outside the box does not prove the gate catches it; ' +
        'a declared scroller inside a plain parent reads (fits, intended) because the overflow is charged to the ' +
        'scroller that owns it; and the same fixture with no declaration reads (fits, hides), so the charge ' +
        'moving to its owner is proved rather than assumed.',
    );
    process.exit(2);
  }
  console.log('SELF-TEST PASS  all four arms classify correctly');
  process.exit(0);
}

/* ------------------------------------------------------------------- the run */
console.log(measuredOn('x-scroll'));
let hides = 0;
let intended = 0;
let fits = 0;
let measured = 0;
const rows = [];

const TARGETS = stateRows.length
  ? stateRows
  : (SECTION ? SWEEP_PAGES.filter((p) => sectionOfPage(p) === SECTION) : PAGES).map(
      (p) => ({ label: p, page: p, qs: '' }),
    );

for (const target of TARGETS) {
  const page = target.label;
  for (const width of WIDTHS) {
    const data = await measure(
      `file://${DIST}/page.html?theme=light&page=${encodeURIComponent(target.page)}${target.qs}`,
      width,
    );
    if (data.pageMissing) {
      console.error(
        `  ${page} @${width}: NOT RUN - the harness has no page called "${data.pageMissing}" - it rendered the fallback`,
      );
      continue;
    }
    const list = data.scrollers ?? [];
    measured += list.length;
    const verdicts = list.map((s) => ({ s, v: classify(s) }));
    const pageHides = verdicts.filter((x) => x.v.verdict === 'hides');
    const pageIntended = verdicts.filter((x) => x.v.verdict === 'intended');
    const pageFits = verdicts.filter((x) => x.v.verdict === 'fits');
    hides += pageHides.length;
    intended += pageIntended.length;
    fits += pageFits.length;
    rows.push({ page, width, scrollers: list.length, hides: pageHides.length });
    const head = `  ${page} @${width}: ${list.length} horizontal scroller(s) - ${pageFits.length} fit, ${pageIntended.length} meant to scroll, ${pageHides.length} hiding content`;
    console.log(head);
    // NAMED, NOT COUNTED. An element excused as "meant to scroll" is a judgement, and a judgement nobody can
    // read is indistinguishable from a gate that skipped the element. Every excused scroller prints with the
    // reason it was excused and the widest child it holds, so a person can disagree with the classification.
    for (const x of pageIntended) {
      console.log(
        `      excused: ${x.s.path} (${x.s.clientWidth} of ${x.s.scrollWidth}px) - ${x.v.why}; widest child ${x.s.widest?.width}px «${x.s.widest?.text ?? ''}»`,
      );
    }
    for (const x of pageHides) {
      console.log(
        `      ${x.s.path} (${x.s.direction}, ${x.s.clientWidth} of ${x.s.scrollWidth}px): ${x.v.why}`,
      );
      for (const h of x.s.hidden) console.log(`        ${h.side}: «${h.text}»`);
      for (const c of x.v.cells ?? [])
        console.log(`        cell ${c.path} (${c.clientWidth} of ${c.scrollWidth}px): «${c.text}»`);
    }
  }
}

chrome.kill('SIGKILL');

if (measured === 0) {
  console.error(
    'NOT RUN  no horizontal scroller was measured on any page at any width, so "nothing hides content" would ' +
      'mean nothing. Either the pages rendered nothing or the predicate is wrong.',
  );
  process.exit(2);
}
// A RUN SAYS WHAT IT DID NOT SWEEP, AND NAMES IT. A page sweep reports every page because the page list is the
// population - but the page list is not the product: a tab, a dialog and a drawer are states, and none of them
// is on a resting page. The suppliers tab was never opened by any sweep in this programme, and a green row that
// did not say so read as though it had been. So the registry is named: how much of it this run rendered, and
// what it did not, per page, with the tabs that no page render can reach.
const sweptNames = new Set(stateNames);
const neverReached = Object.keys(STATES).filter((name) => !sweptNames.has(name));
if (stateRows.length) {
  console.log(
    `population: ${stateRows.length} of ${stateTotal} declared state(s) swept${neverReached.length ? `, ${neverReached.length} never rendered by this run` : ''}`,
  );
} else {
  console.log(
    `population: ${TARGETS.length} page(s) swept, 0 of ${stateTotal} declared state(s) rendered - a page sweep renders each route's resting page, not its tabs, dialogs or drawers`,
  );
}
if (neverReached.length) {
  const byPage = new Map();
  for (const name of neverReached) {
    const def = STATES[name] ?? {};
    const page = typeof def.page === 'string' && def.page ? def.page : '(no page declared)';
    if (!byPage.has(page)) byPage.set(page, { count: 0, tabs: new Map() });
    const group = byPage.get(page);
    group.count += 1;
    if (typeof def.tab === 'string' && def.tab) {
      group.tabs.set(def.tab, (group.tabs.get(def.tab) ?? 0) + 1);
    }
  }
  console.log(
    `  states never reached by this run: ${neverReached.length} of ${stateTotal}, by page:`,
  );
  for (const [page, group] of [...byPage].sort(([a], [b]) => a.localeCompare(b))) {
    const tabs = [...group.tabs]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([tab, n]) => `${tab}(${n})`)
      .join(', ');
    console.log(
      `    ${page.padEnd(20)} ${String(group.count).padStart(3)} state(s)${tabs ? `   tabs: ${tabs}` : ''}`,
    );
  }
  console.log(
    '  → node harness/check-x-scroll.mjs --state <name> renders a declared state; a tab no page opens is a screen nothing here has looked at',
  );
}
const overall = hides > 0 ? 'FAIL' : 'PASS';
const sectionSha = measuredOn('x-scroll').match(/at ([0-9a-f]{7,})/)?.[1] ?? 'unknown-sha';
// THE FACE IS PART OF THE VERDICT, NOT A FOOTNOTE. Two runs of this gate on one sha disagreed because
// they rendered different faces; a row that says "clean" without saying what it was set in invites the
// same argument again.
console.log(
  `${overall}  ${hides} scroller(s) hiding content, ${intended} meant to scroll, ${fits} fitting, of ${measured} measured over ${rows.length} page/width row(s) - ${faceLine}`,
);
// A SECTION RUN PRINTS ITS OWN LINE; A FULL RUN PRINTS EVERY SECTION AND THE TOTAL. Either way the
// line carries the row count and the sha, so a reader can tell a clean section from an absent one.
const sectionsGreen = SECTION
  ? (() => {
      const bucket = rows.filter((r) => sectionOfPage(r.page) === SECTION);
      const bad = bucket.filter((r) => r.hides > 0).length;
      console.log(
        `SECTION x-scroll ${SECTION}: ${bad === 0 ? 'PASS' : 'FAIL'} - ${bucket.length} row(s) measured, ${bad} with a finding, at ${sectionSha}`,
      );
      return bucket.length > 0 && bad === 0;
    })()
  : printSections({ gate: 'x-scroll', rows, sha: sectionSha, verdict: overall });
process.exit(overall === 'PASS' && sectionsGreen ? 0 : 1);
