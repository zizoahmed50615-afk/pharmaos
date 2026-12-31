// Tab-strip gate: the active tab stays inside the tablist through a focus walk.
//
// The defect this exists for: the strip scrolled itself to the selected tab when the selection or the
// visible count changed, and only then. Focus is the other half. Tabbing through the strip scrolls it
// - the browser scrolls the focused element into view - and nothing re-asserted afterwards, so at 320
// on the reports screen the strip sat at scrollLeft -137 with the active tab at x=350 in a tablist
// 272px wide at x=24, and it stayed there through a re-click of the active tab and four more seconds.
// A keyboard user lost sight of which tab is current.
//
// A screenshot after load would have called that fixed, because after load it was. So this gate does
// not photograph the strip: it focuses every tab in turn and measures, after each move, whether the
// active tab is still inside the tablist. --plant scrolls the strip to its end and focuses the first
// tab; the strip must come back, which is the same assertion the walk makes and the reason a pass
// here means something.
//
// Usage: node harness/check-tabs.mjs [--widths 320,390,1024] [--page reports] [--plant]
import { requireProductFace } from './font-guard.mjs';
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';

import { assertFreshBundle } from './bundle-fresh.mjs';
import { attachFetch } from './net.mjs';

let faceChecked = false;
let faceLine = '';
const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
if (!existsSync(`${OUT}/page.html`)) throw new Error('run render.mjs first to build the bundle');
// A NUMBER FROM A STALE BUNDLE IS A MEASUREMENT OF SOMETHING OTHER THAN THE PRODUCT. The reports lane
// spent a rebuild learning that its first run had measured a bundle built before the fix, and reported
// a red that was not there. Refuse rather than report: print STALE BUNDLE, REBUILD and the timestamps.
assertFreshBundle();

const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = argv.indexOf(flag);
  return at === -1 ? fallback : argv[at + 1];
};
const WIDTHS = value('--widths', '320,390,1024').split(',').map(Number);
const PAGE = value('--page', 'reports');
const plant = argv.includes('--plant');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PORT = 9800 + Math.floor(Math.random() * 90);
const chrome = spawn(
  process.env.CHROME ?? '/usr/bin/google-chrome-stable',
  [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    `--remote-debugging-port=${PORT}`,
    '--window-size=1440,1000',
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

const evaluate = async (expression) => {
  const result = await send('Runtime.evaluate', {
    expression,
    returnByValue: true,
    awaitPromise: true,
  });
  return result?.result?.value;
};

// THE SHELL'S STRIP IS NOT A TABLIST, AND THIS GATE WAS MEASURING SOMETHING ELSE.
//
// The strip is `<nav aria-label="Tabs">` with `aria-current="page"` on the open route - route navigation,
// deliberately not the ARIA tabs pattern, and tab-bar.keyboard.test.tsx asserts that shape by name
// ("a nav with aria-current, not a tablist"). So `document.querySelector('[role="tablist"]')` never finds
// it. Measured on 26 Dec: `--page home --widths 768,1024,1440` returned "no tablist on the page" at every
// width, including 1440 where the strip is plainly on screen - and on the default page (reports) the query
// found the REPORTS PAGE'S OWN tabs instead, so the gate named for the shell strip has been measuring a
// page's internal tabs at every width it ever ran.
//
// The subject here is the strip's own scroller (`data-tab-scroll`, tab-bar.tsx:740), its tabs (`data-tab`)
// and the route it says is current (`aria-current="page"`).
const MEASURE_SHELL = `(() => {
  const list = document.querySelector('[data-tab-scroll]');
  if (!list) return JSON.stringify({ ok: false, why: 'no shell tab strip on the page' });
  const tabs = [...list.querySelectorAll('[data-tab]')];
  const active = list.querySelector('[aria-current="page"]');
  if (!active) return JSON.stringify({ ok: false, why: 'no tab carries aria-current="page"' });
  const l = list.getBoundingClientRect();
  const a = active.getBoundingClientRect();
  // A HIDDEN STRIP IS NOT A PASS. The class list hides it below md and leaves the element in the DOM with a
  // 0x0 box, and
  // "0 >= 0 - 0.5" reads as inside: measured on 26 Dec, the 390 row printed "1 tab(s); active inside
  // (active at 0-0 in a strip at 0 width 0)". A box with no width has no inside.
  if (l.width === 0 || l.height === 0) {
    return JSON.stringify({ ok: false, why: 'the strip is on the page but hidden at this width' });
  }
  const inside = a.left >= l.left - 0.5 && a.right <= l.right + 0.5;
  return JSON.stringify({
    ok: true,
    inside,
    tabs: tabs.length,
    activeLeft: Math.round(a.left),
    activeRight: Math.round(a.right),
    listLeft: Math.round(l.left),
    listWidth: Math.round(l.width),
    scrollLeft: Math.round(list.scrollLeft),
  });
})()`;

const MEASURE = `(() => {
  const list = document.querySelector('[role="tablist"]');
  if (!list) return JSON.stringify({ ok: false, why: 'no tablist on the page' });
  const tabs = [...list.querySelectorAll('[role="tab"]')];
  const active = tabs.find((t) => t.getAttribute('aria-selected') === 'true');
  if (!active) return JSON.stringify({ ok: false, why: 'no tab carries aria-selected' });
  const l = list.getBoundingClientRect();
  const a = active.getBoundingClientRect();
  // One pixel of tolerance: a fractional layout leaves a tab's right edge at 271.98 in a 272px box.
  // THE SAME THRESHOLD THE REAL-ROUTE INSTRUMENT USES: left >= list.left - 0.5. A tab at 23 in a
  // tablist at 24 fails it by half a pixel, which is the reports lane's finding and it is right. A
  // whole-pixel margin was tried and it is wrong for a strip that is not scrolled at all: at 1024 every
  // tab fits and the last one legitimately ends flush with the strip's right edge, so a margin rule
  // fails a correct layout. The clamp and the 1px inset in the primitive are what make the scrolled
  // case land inside; this test only has to agree with the instrument that found the defect.
  const inside = a.left >= l.left - 0.5 && a.right <= l.right + 0.5;
  const tabbable = tabs.filter((t) => t.tabIndex === 0).length;
  return JSON.stringify({
    ok: true,
    inside,
    tabbable,
    activeIsTabbable: active.tabIndex === 0,
    focusedIsActive: document.activeElement === active,
    activeIndex: tabs.indexOf(active),
    tabs: tabs.length,
    scrollLeft: Math.round(list.scrollLeft),
    listLeft: Math.round(l.left),
    listWidth: Math.round(l.width),
    activeLeft: Math.round(a.left),
    activeRight: Math.round(a.right),
  });
})()`;

// THERE ARE MORE TABS THAN FIT, AND SOMETHING HAS TO SAY SO. Measured on the reports screen at 320:
// tablist 272px, scrollWidth 410, «الموردون» clipped to its leading «ال» at the edge and «العملاء»
// entirely outside. A clipped label reads as a rendering fault, not as "two more that way".
// The rule is the relationship between two numbers and the presence of an element:
//   scrollWidth == clientWidth  ->  no cue may be shown (a cue on a strip that fits is a lie)
//   scrollWidth >  clientWidth  ->  at least one cue, and every cue aria-hidden (the reader can count).
//
// THE RULE IS ABOUT THE RELATIONSHIP, NOT ABOUT TABS. It is checked on the tablist here and on EVERY element
// whose computed overflow-x is auto or scroll on the page - the expiry table at 390 is 377px inside a 292px
// card with no sign of it, and that is the same defect one element down. The population is what the page
// renders: a scroller that only exists after a click is not in it, and that is stated rather than implied.
const OVERFLOW = `(() => {
  // A CUE BELONGS TO THE SCROLLER BESIDE IT, not to anything inside that scroller. Querying the parent for
  // descendants picked up the tab strip's cues for every ancestor of the strip - <main> was reported as
  // "overflows by 0 and shows 2 cues" - so the association is a direct sibling of the scroller.
  const cueShown = (el) => {
    const parent = el.parentElement;
    if (!parent) return [];
    return [...parent.children]
      .filter((c) => c !== el && c.hasAttribute('data-overflow-cue'))
      .filter((c) => c.getClientRects().length > 0 && getComputedStyle(c).visibility !== 'hidden');
  };
  const scrollers = [...document.querySelectorAll('*')].filter((el) => {
    const ox = getComputedStyle(el).overflowX;
    return (ox === 'auto' || ox === 'scroll') && el.clientWidth > 0;
  });
  const rows = scrollers.map((el) => {
    const over = el.scrollWidth - el.clientWidth;
    const shown = cueShown(el);
    return {
      over: Math.round(over),
      shown: shown.length,
      hidden: shown.every((c) => c.getAttribute('aria-hidden') === 'true'),
      tag: el.tagName.toLowerCase() + (el.getAttribute('role') ? '[role=' + el.getAttribute('role') + ']' : ''),
    };
  });
  const bad = rows.filter((r) => (r.over > 1 ? r.shown < 1 : r.shown > 0) || !r.hidden);
  return JSON.stringify({ ok: true, scrollers: rows.length, bad });
})()`;

const checkOverflow = async (width) => {
  const result = JSON.parse(await evaluate(OVERFLOW));
  rows += 1;
  if (!result.ok || result.bad.length > 0) {
    failures += 1;
    for (const bad of result.bad ?? []) {
      console.log(
        `${width}px: FAIL - ${bad.tag} overflows by ${bad.over}px and shows ${bad.shown} cue(s)` +
          `${bad.hidden ? '' : ', and a cue is not aria-hidden'}. ` +
          (bad.over > 1
            ? 'A reader cannot tell there is more.'
            : 'A scroller that fits must not advertise more.'),
      );
    }
  } else {
    console.log(
      `${width}px: ${result.scrollers} horizontal scroller(s), every one agrees with its cue`,
    );
  }
};

// THE PHONE'S SURFACE FOR THE SAME MODEL, because the strip is hidden below md and the model must not go
// with it. Measured on 26 Dec at 390: the phone's only navigation control was the route menu, which holds no
// visible tab, no close and no + (docs/design-contract.md line 2a). This row fails if a phone has open screens
// it cannot reach: the sheet must exist behind a control in the shell, list every open screen, mark the one
// you are on, offer a close on each and the +, and put every target at the touch floor.
const PHONE_MEASURE = `(() => {
  const toggle = document.querySelector('[data-open-screens]');
  if (!toggle) return JSON.stringify({ ok: false, why: 'no open-screens control in the shell' });
  toggle.click();
  return JSON.stringify({ ok: true, clicked: true });
})()`;

const PHONE_READ = `(() => {
  const sheet = document.querySelector('[data-mobile-tab-sheet]');
  if (!sheet) return JSON.stringify({ ok: false, why: 'the control opened nothing' });
  const screens = [...sheet.querySelectorAll('[data-mobile-tab]')];
  const closes = [...sheet.querySelectorAll('[data-mobile-tab-close]')];
  const plus = sheet.querySelector('[data-mobile-tab-new]');
  const short = [...screens, ...closes, ...(plus ? [plus] : [])]
    .map((el) => el.getBoundingClientRect())
    .filter((r) => r.height < 44 || r.width < 44).length;
  return JSON.stringify({
    ok: true,
    screens: screens.length,
    current: screens.filter((e) => e.getAttribute('aria-current') === 'page').length,
    closes: closes.length,
    plus: !!plus,
    plusDisabled: plus ? plus.disabled : null,
    short,
  });
})()`;

async function measurePhone(width) {
  const opened = JSON.parse(await evaluate(PHONE_MEASURE));
  if (!opened.ok) {
    console.log(`${width}px phone: NOT MEASURED - ${opened.why}`);
    return false;
  }
  await sleep(400);
  const read = JSON.parse(await evaluate(PHONE_READ));
  // CLOSE IT AGAIN BEFORE ANY OTHER SUBJECT IS MEASURED. The first version left the sheet open, and the
  // page-tablist walk that follows then measured the sheet instead of the page: at 320 and 390 every arrow
  // row read "focused tab is the active tab: false" on a page whose tabs had been correct a minute earlier.
  // A measurement that changes the screen it is measuring has to put the screen back.
  await evaluate(
    `(() => { document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); return 'escaped'; })()`,
  );
  await sleep(400);
  rows += 1;
  const problems = [];
  if (!read.ok) problems.push(read.why);
  else {
    if (read.screens < 1) problems.push('the sheet lists no open screen');
    if (read.current !== 1)
      problems.push(`${read.current} screen(s) marked current, expected exactly one`);
    if (read.closes !== read.screens)
      problems.push(`${read.closes} close(s) for ${read.screens} screen(s)`);
    if (!read.plus) problems.push('no + on the sheet');
    if (read.short > 0) problems.push(`${read.short} target(s) under 44px`);
  }
  if (problems.length) failures += 1;
  console.log(
    `${width}px phone: ${read.ok ? `${read.screens} screen(s), ${read.current} current, ${read.closes} close(s), + ${read.plus ? (read.plusDisabled ? 'disabled' : 'enabled') : 'missing'}` : 'unreadable'} - ${problems.length ? 'FAIL: ' + problems.join('; ') : 'ok'}`,
  );
  return true;
}

let rows = 0;
let unmeasured = 0;
let failures = 0;
for (const width of WIDTHS) {
  const height = width < 500 ? 844 : 1000;
  await send('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: 1,
    mobile: width < 500,
  });
  await send('Page.navigate', { url: `file://${OUT}/page.html?theme=light&page=${PAGE}` });
  await sleep(1800);
  // THE FACE COMES BEFORE THE STRIP IS MEASURED: a tab's label is text, and a label set in a fallback is a
  // different width from the one the product ships.
  if (!faceChecked) {
    faceLine = await requireProductFace(evaluate, 'tabs');
    faceChecked = true;
  }
  // THE PHONE'S MODEL FIRST AT PHONE WIDTHS: below md there is no strip, so this is the subject.
  const phoneMeasured = width < 768 ? await measurePhone(width) : false;

  // THE SHELL'S STRIP FIRST, because it is the subject this gate is named for.
  const shellStrip = JSON.parse(await evaluate(MEASURE_SHELL));
  if (!shellStrip.ok) {
    // A WIDTH WHERE THE PHONE SURFACE WAS MEASURED IS COVERED, not a gap: the strip is hidden below md by
    // decision (design-contract line 2a) and the sheet carries the same properties there.
    if (phoneMeasured) {
      console.log(
        `${width}px shell strip: not applicable - ${shellStrip.why}; the phone sheet was measured`,
      );
    } else {
      console.log(`${width}px shell strip: NOT MEASURED - ${shellStrip.why}`);
      unmeasured += 1;
    }
  } else {
    rows += 1;
    if (!shellStrip.inside) failures += 1;
    console.log(
      `${width}px shell strip: ${shellStrip.tabs} tab(s); active ${shellStrip.inside ? 'inside' : 'OUTSIDE'} ` +
        `(active at ${shellStrip.activeLeft}-${shellStrip.activeRight} in a strip at ${shellStrip.listLeft} ` +
        `width ${shellStrip.listWidth}, scrollLeft ${shellStrip.scrollLeft})`,
    );
  }

  const first = JSON.parse(await evaluate(MEASURE));
  if (!first.ok) {
    // A WIDTH WITH NO STRIP IS NOT A BEHAVIOUR FAILURE, AND IT IS NOT A PASS EITHER. The strip is
    // `hidden ... md:flex` (tab-bar.tsx:737), so below 768 there is nothing to measure on any page -
    // measured on 26 Dec: `--widths 390 --page home` printed "NOT MEASURED - no tablist on the page"
    // and then the sentence "FAIL: the active tab left the tablist during a focus move", which is a
    // failure the row never saw. A gate that reports a behaviour it did not observe is how the wrong
    // thing gets fixed. Unmeasured rows are counted apart and the run exits 78, the product's
    // not-measured code, so nobody can read this as green.
    // THE PAGE HAVING NO TABS OF ITS OWN IS A FACT ABOUT THE PAGE, NOT A GAP IN THE RUN - as long as this
    // width measured the shell strip or the phone sheet, which is what the gate is actually for.
    if (shellStrip.ok || phoneMeasured) {
      console.log(`${width}px page tabs: none on this page (${first.why})`);
      continue;
    }
    unmeasured += 1;
    console.log(
      `${width}px: NOT MEASURED - ${first.why}, and neither a shell strip nor a phone sheet`,
    );
    continue;
  }
  if (plant) {
    // The plant: scroll the strip to its far end, then focus the first tab. The active tab is now
    // outside the strip, and the only thing that can bring it back is the re-assert on focus.
    // The plant: put every tab back in the page's tab order, which is the defect this gate exists to
    // catch, and scroll the strip away from the active tab. The gate must report both.
    await evaluate(`(() => {
      const list = document.querySelector('[role="tablist"]');
      const tabs = [...list.querySelectorAll('[role="tab"]')];
      for (const t of tabs) t.tabIndex = 0;
      list.scrollLeft = list.scrollWidth;
      tabs[0].focus();
      // ...and hide the overflow cue, so the second assertion has something to catch too.
      for (const cue of document.querySelectorAll('[data-overflow-cue]')) cue.style.display = 'none';
      return 'planted';
    })()`);
    await sleep(400);
    const after = JSON.parse(await evaluate(MEASURE));
    rows += 1;
    const pass = after.ok && after.inside && after.tabbable === 1 && after.focusedIsActive;
    if (!pass) failures += 1;
    console.log(
      `${width}px: plant ${pass ? 'recovered' : 'FAILED'} - active at ${after.activeLeft}-${after.activeRight} ` +
        `in a tablist at ${after.listLeft} width ${after.listWidth}, scrollLeft ${after.scrollLeft}`,
    );
    // The plant also hid the overflow cue, so the cue assertion has to catch that too.
    await checkOverflow(width);
    continue;
  }
  // THE STRIP IS ONE TAB STOP. A roving-tabindex tablist puts the selected tab in the page's tab
  // order and takes the rest out of it, so a focus walk inside the strip is a walk with the arrow
  // keys - and selection follows focus, which makes "the focused tab is visible" and "the active tab
  // is visible" the same assertion instead of a trade. Before this, every tab was individually
  // tabbable, which is a row of buttons wearing role="tab".
  rows += 1;
  await checkOverflow(width);
  const roving = first.tabbable === 1 && first.activeIsTabbable;
  if (!roving) {
    failures += 1;
    console.log(
      `${width}px: FAIL - ${first.tabbable} tab(s) in the page's tab order, active tab tabbable: ${first.activeIsTabbable}. ` +
        'A tablist is one tab stop.',
    );
  }
  // Arrow-walk the whole strip from the selected tab. In this RTL strip the next tab is to the LEFT.
  await evaluate(`(() => {
    const list = document.querySelector('[role="tablist"]');
    const tabs = [...list.querySelectorAll('[role="tab"]')];
    const active = tabs.find((t) => t.getAttribute('aria-selected') === 'true');
    active.focus();
    return 'focused active';
  })()`);
  await sleep(150);
  const count = first.tabs;
  for (let i = 1; i < count; i += 1) {
    await evaluate(`(() => {
      const el = document.activeElement;
      el.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true, cancelable: true }));
      return 'arrow';
    })()`);
    await sleep(260);
    const after = JSON.parse(await evaluate(MEASURE));
    rows += 1;
    if (!after.ok || !after.inside || !after.focusedIsActive) {
      failures += 1;
      console.log(
        `${width}px after arrow ${i}: FAIL - focused tab is the active tab: ${after.focusedIsActive}; ` +
          `active at ${after.activeLeft}-${after.activeRight} in a tablist at ${after.listLeft} width ${after.listWidth}, scrollLeft ${after.scrollLeft}`,
      );
    }
  }
  // END AND HOME MOVE THE SELECTION FURTHER THAN ONE STEP, which is where the reveal arithmetic breaks:
  // the lane measured End leaving the active tab at x=350 against a tablist at 24 width 272. Asserted
  // at every width, and 320 is the one that matters - the range is tightest there.
  for (const [key, label] of [
    ['End', 'End'],
    ['Home', 'Home'],
  ]) {
    // From the FIRST tab for End: that is the longest jump and the one that reaches the end of the
    // scroll range, which is where the overshoot lives. Pressed from wherever the arrow walk stopped,
    // the strip never reached the edge and the gate called it inside.
    if (key === 'End') {
      await evaluate(`(() => {
        const list = document.querySelector('[role="tablist"]');
        const tabs = [...list.querySelectorAll('[role="tab"]')];
        tabs[0].focus();
        return 'first';
      })()`);
      await sleep(200);
    }
    await evaluate(`(() => {
      const el = document.activeElement;
      el.dispatchEvent(new KeyboardEvent('keydown', { key: '${key}', bubbles: true, cancelable: true }));
      return '${key}';
    })()`);
    await sleep(320);
    const after = JSON.parse(await evaluate(MEASURE));
    rows += 1;
    if (!after.ok || !after.inside || !after.focusedIsActive) {
      failures += 1;
      console.log(
        `${width}px after ${label}: FAIL - focused tab is the active tab: ${after.focusedIsActive}; ` +
          `active at ${after.activeLeft}-${after.activeRight} in a tablist at ${after.listLeft} width ${after.listWidth}, scrollLeft ${after.scrollLeft}`,
      );
    }
  }

  // AND THEN FOCUS LEAVES. At 320 five tabs cannot all be visible in a 272px strip, so "the focused
  // tab is visible" and "the active tab is visible" cannot both hold during the walk - the strip
  // shows the focused tab, which is right, and returns to the active tab when focus leaves. That
  // return is the assertion; a strip that stays scrolled away from where you are is the defect.
  await evaluate(
    `(() => { const h = document.querySelector('h1'); if (h) { h.tabIndex = -1; h.focus(); } else { document.body.focus(); } return 'blurred'; })()`,
  );
  await sleep(300);
  const rest = JSON.parse(await evaluate(MEASURE));
  rows += 1;
  const returned = rest.ok && rest.inside;
  if (!returned) failures += 1;
  console.log(
    `${width}px: ${count} tab(s), one tab stop (${first.tabbable}), arrow-walked; active tab after focus leaves: ${returned ? 'inside' : 'OUTSIDE'} ` +
      `(active at ${rest.activeLeft}-${rest.activeRight} in a tablist at ${rest.listLeft} width ${rest.listWidth}, scrollLeft ${rest.scrollLeft})`,
  );
}

chrome.kill();
console.log(
  `\ntab strip: ${rows} measurement(s), ${failures} failure(s), ${unmeasured} not measured`,
);
if (unmeasured > 0 && failures === 0) {
  console.log(
    'NOT MEASURED: at least one width has no tab strip to measure, so this run is not a pass - it is a ' +
      'measurement of the widths that do have one',
  );
  process.exit(78);
}
if (failures > 0) {
  console.log(
    'FAIL: a tab row failed - the shell strip, the phone sheet or the page tabs; each row above says which ' +
      'property and on which subject, and the summary cannot say more than the rows it is summarising',
  );
  process.exit(1);
}
console.log(`tab-strip gate OK - ${faceLine}`);
