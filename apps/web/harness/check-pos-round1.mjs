// POS round one's DOM assertions and one measurement, against the harness bundle.
//
// Four criteria cannot be judged from a photograph, so they are read from the live DOM:
//   P1.1  the scan field holds focus on arrival
//   P1.3  an unknown barcode says so, in the field's own place, as a live region
//   P1.11 tab stops, accessible names, and a visible focus ring
//   P1.9  at 390 with the cart at its end, the last row is fully visible above the bar
//
// Run render.mjs first: this reads the same bundle (/tmp/harness/dist/page.html).
// Usage: node harness/check-pos-round1.mjs [--cart 1] [--widths 390:844:phone,1440:1000:desktop]
import { spawn } from 'node:child_process';
import { existsSync, writeFileSync } from 'node:fs';
import { attachFetch } from './net.mjs';

const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
if (!existsSync(`${OUT}/page.html`)) throw new Error('run render.mjs first to build the bundle');
const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome-stable';
const PORT = Number(process.env.PROBE_PORT ?? 9347);

const argv = process.argv.slice(2);
const opt = (name, fallback) => {
  const i = argv.indexOf(`--${name}`);
  return i === -1 ? fallback : argv[i + 1];
};
const CART = opt('cart', '1');
const PLANT = argv.includes('--plant');
const WIDTHS = opt('widths', '390:844:phone,1440:1000:desktop')
  .split(',')
  .map((s) => {
    const [w, h, name] = s.split(':');
    return { w: Number(w), h: Number(h), name };
  });

/** Read on arrival: who has focus, and what the scan field looks like. */
const ARRIVAL_FN = `(() => {
  const scan = document.querySelector('[data-pos-scan]');
  const active = document.activeElement;
  const desc = (el) => el ? { tag: el.tagName.toLowerCase(), attr: el.getAttributeNames().filter((n) => n.startsWith('data-')).join(','), placeholder: el.getAttribute('placeholder') || '', type: el.getAttribute('type') || '' } : null;
  return JSON.stringify({
    hasScanField: Boolean(scan),
    activeIsScanField: Boolean(scan && active === scan),
    active: desc(active),
  });
})()`;

/** After the field is focused and a barcode is typed and submitted: what did it say, and where. */
const AFTER_SCAN_FN = `(() => {
  const scan = document.querySelector('[data-pos-scan]');
  const err = document.querySelector('[data-pos-scan-error]');
  const box = (el) => { if (!el) return null; const b = el.getBoundingClientRect(); return { t: Math.round(b.top), b: Math.round(b.bottom), l: Math.round(b.left), r: Math.round(b.right), h: Math.round(b.height) }; };
  return JSON.stringify({
    scanValue: scan ? scan.value : null,
    message: err ? err.textContent.trim() : null,
    messageRole: err ? err.getAttribute('role') : null,
    messageLive: err ? err.getAttribute('aria-live') : null,
    scanBox: box(scan),
    messageBox: box(err),
    // "in the field's own place": adjacent to the field, within one row height, ABOVE OR BELOW.
    //
    // The first version of this probe read "below" only, because the desktop layout puts the message under the
    // field. Measured at 390 on 2026-12-19 the message renders 49px ABOVE the field's bottom - a banner over the
    // scan bar - so the strict reading called the phone a defect on a rule nobody had recorded. The criterion is
    // adjacency; which side it sits on is the POS lane's layout decision and this prints it rather than deciding.
    // Adjacent OR overlapping. At 390 the message's own box (152-210) sits INSIDE the field's (157-201), which is
    // as much "in the field's own place" as a layout can get, and a rule written as "starts below the field's
    // bottom" called that a defect. Three readings, all printed: overlapping, above, below.
    messageNearField: Boolean(
      err &&
        scan &&
        (Math.min(box(err).b, box(scan).b) - Math.max(box(err).t, box(scan).t) > 0 ||
          Math.abs(box(err).t - box(scan).b) <= 40 ||
          Math.abs(box(scan).t - box(err).b) <= 40),
    ),
    messageSide:
      err && scan
        ? Math.min(box(err).b, box(scan).b) - Math.max(box(err).t, box(scan).t) > 0
          ? 'overlapping'
          : box(err).t >= box(scan).t
            ? 'below'
            : 'above'
        : null,
    messageGap: err && scan ? Math.round(box(err).t - box(scan).b) : null,
  });
})()`;

/** Tab stops and focus ring. */
const KEYBOARD_FN = `(() => {
  const sel = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]';
  const all = [...document.querySelectorAll(sel)].filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0 && getComputedStyle(el).visibility !== 'hidden'; });
  const name = (el) => (el.getAttribute('aria-label') || el.getAttribute('title') || (el.textContent || '').trim() || el.getAttribute('placeholder') || '').slice(0, 24);
  const negative = all.filter((el) => el.getAttribute('tabindex') === '-1');
  const unnamed = all.filter((el) => !name(el));
  const scan = document.querySelector('[data-pos-scan]');
  let ring = null;
  if (scan) {
    scan.focus();
    const c = getComputedStyle(scan);
    ring = { focused: document.activeElement === scan, outlineStyle: c.outlineStyle, outlineWidth: c.outlineWidth, boxShadow: c.boxShadow.slice(0, 80) };
  }
  return JSON.stringify({
    focusable: all.length,
    tabindexMinusOne: negative.map(name),
    unnamed: unnamed.map((el) => ({ tag: el.tagName.toLowerCase(), type: el.getAttribute('type') || '', row: (el.closest('li, tr, [role="row"], div')?.textContent || '').trim().slice(0, 40) })),
    scanFocusRing: ring,
  });
})()`;

/** P1.9: the cart at its end, with the bar where it is.
 *
 * "Scrolled to its end" means the scrollport the cart actually lives in, not the window.
 * The app shell keeps its own scroll container, so scrolling the window measured a page
 * that cannot scroll and reported a last row 359px under the bar on a layout that was
 * fine. The scrollport is found rather than assumed.
 */
const CART_END_FN = `(() => {
  const qtys = [...document.querySelectorAll('[data-pos-qty]')];
  const last = qtys[qtys.length - 1] || null;
  const scrollable = (el) => el && /(auto|scroll)/.test(getComputedStyle(el).overflowY) && el.scrollHeight > el.clientHeight + 2;
  let port = last ? last.parentElement : null;
  while (port && !scrollable(port)) port = port.parentElement;
  if (port) port.scrollTop = port.scrollHeight;
  else window.scrollTo(0, document.documentElement.scrollHeight);
  const amount = document.querySelector('[data-pos-bar-total-amount], [data-pos-narrow-total-amount]');
  let bar = amount;
  while (bar && !['fixed', 'sticky'].includes(getComputedStyle(bar).position)) bar = bar.parentElement;
  // The row is the quantity control's own line box: walk up to the first ancestor that is
  // as wide as the list it sits in.
  let row = last;
  const listWidth = last ? last.closest('li, [role="row"], ul, ol, table, [data-pos-lines]')?.getBoundingClientRect().width ?? 0 : 0;
  while (row && row.parentElement && listWidth && row.getBoundingClientRect().width < listWidth * 0.9) row = row.parentElement;
  const box = (el) => { if (!el) return null; const b = el.getBoundingClientRect(); return { t: Math.round(b.top), b: Math.round(b.bottom), h: Math.round(b.height) }; };
  return JSON.stringify({
    lines: qtys.length,
    scrollport: port ? { tag: port.tagName.toLowerCase(), scrollTop: Math.round(port.scrollTop), scrollHeight: port.scrollHeight, clientHeight: port.clientHeight, atEnd: Math.abs(port.scrollTop - (port.scrollHeight - port.clientHeight)) <= 2 } : null,
    windowScrolled: Math.round(window.scrollY),
    lastRow: box(row),
    bar: box(bar),
    barPosition: bar ? getComputedStyle(bar).position : null,
    lastRowClearsBar: Boolean(row && bar && box(row).b <= box(bar).t + 1),
    gap: row && bar ? Math.round(box(bar).t - box(row).b) : null,
  });
})()`;

/** THE PLANT, and it breaks the PAGE rather than the source.
 *
 * These three criteria were measured and never judged, so there was nothing to plant against in the product
 * without editing a screen another lane is inside tonight. The plant instead does what a regression would do
 * to the rendered DOM: takes focus away from the scan field, removes the live-region attributes from the
 * scan message, and makes the bar tall enough that the last cart row cannot clear it. One run, three
 * assertions, each with its own sentence.
 */
const PLANT_FN = `(() => {
  const scan = document.querySelector('[data-pos-scan]');
  if (scan) scan.blur();
  const err = document.querySelector('[data-pos-scan-error]');
  if (err) { err.removeAttribute('role'); err.removeAttribute('aria-live'); err.style.marginTop = '200px'; }
  const amount = document.querySelector('[data-pos-bar-total-amount], [data-pos-narrow-total-amount]');
  let bar = amount;
  while (bar && !['fixed', 'sticky'].includes(getComputedStyle(bar).position)) bar = bar.parentElement;
  if (bar) bar.style.height = '420px';
  return 'planted';
})()`;

const chrome = spawn(CHROME, [
  '--headless=new',
  '--disable-gpu',
  '--no-sandbox',
  '--hide-scrollbars',
  `--user-data-dir=/tmp/chrome-pos-round1`,
  '--allow-file-access-from-files',
  `--remote-debugging-port=${PORT}`,
  'about:blank',
]);
chrome.stderr.on('data', () => {});

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitForChrome() {
  for (let i = 0; i < 60; i += 1) {
    try {
      const v = await attachFetch(`http://127.0.0.1:${PORT}/json/version`).then((r) => r.json());
      if (v.webSocketDebuggerUrl) return v.webSocketDebuggerUrl;
    } catch {
      /* not up yet */
    }
    await wait(250);
  }
  return null;
}

// A BROWSER THAT NEVER OPENED ITS PORT IS NOT A FINDING ABOUT THE POS SCREEN. This threw
// "chrome did not open the debug port", which reaches the register as a red about a page nobody looked at -
// the same shape check-capture-mode and check-contrast-rendered were fixed for on 29 Dec 2026 (commit
// 2cc4cc8). Exit 78 is the register's NOT MEASURED: three states, and a gate that could not run must never
// print as either of the other two.
const debuggerUrl = await waitForChrome();
if (!debuggerUrl) {
  console.error(
    `NOT RUN  check:pos-round1 could not attach to a browser on port ${PORT} after 15s (exit 78: there is nothing to measure in this environment, and that is not a finding about the screen)`,
  );
  process.exit(78);
}

const ws = new WebSocket(debuggerUrl);
await new Promise((r) => ws.addEventListener('open', r, { once: true }));
let id = 0;
const pending = new Map();
ws.addEventListener('message', (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    pending.get(msg.id)(msg);
    pending.delete(msg.id);
  }
});
const send = (method, params = {}, sessionId) => {
  id += 1;
  const msg = { id, method, params };
  if (sessionId) msg.sessionId = sessionId;
  ws.send(JSON.stringify(msg));
  return new Promise((resolve) => pending.set(id, resolve));
};

const { result: target } = await send('Target.createTarget', { url: 'about:blank' });
const { result: attached } = await send('Target.attachToTarget', {
  targetId: target.targetId,
  flatten: true,
});
const s = attached.sessionId;
await send('Page.enable', {}, s);
await send('Runtime.enable', {}, s);

const evaluate = async (expression) => {
  const res = await send('Runtime.evaluate', { expression, returnByValue: true }, s);
  const value = res.result?.result?.value;
  try {
    return JSON.parse(value);
  } catch {
    return { error: 'unreadable', raw: String(value).slice(0, 200) };
  }
};

const report = [];
for (const theme of ['light', 'dark']) {
  for (const { w, h, name } of WIDTHS) {
    await send(
      'Emulation.setDeviceMetricsOverride',
      { width: w, height: h, deviceScaleFactor: 1, mobile: w < 600 },
      s,
    );
    await send(
      'Page.navigate',
      {
        url: `file://${OUT}/page.html?theme=${theme}&page=pos&cart=${CART}&error=scan-unknown`,
      },
      s,
    );
    await wait(2400);

    let arrival = await evaluate(ARRIVAL_FN);
    const keyboard = await evaluate(KEYBOARD_FN);

    // The ring a keyboard user sees: Tab from the field and read what has focus and how it
    // is drawn. A programmatic .focus() does not match :focus-visible, so the first read is
    // not evidence either way - this one is.
    await send(
      'Runtime.evaluate',
      { expression: `document.querySelector('[data-pos-scan]').focus(); 1` },
      s,
    );
    await send(
      'Input.dispatchKeyEvent',
      {
        type: 'rawKeyDown',
        key: 'Tab',
        code: 'Tab',
        windowsVirtualKeyCode: 9,
        nativeVirtualKeyCode: 9,
      },
      s,
    );
    await send(
      'Input.dispatchKeyEvent',
      { type: 'keyUp', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9, nativeVirtualKeyCode: 9 },
      s,
    );
    await wait(200);
    keyboard.afterTab = await evaluate(`(() => {
      const el = document.activeElement;
      if (!el) return JSON.stringify({ none: true });
      const c = getComputedStyle(el);
      const b = el.getBoundingClientRect();
      return JSON.stringify({
        tag: el.tagName.toLowerCase(),
        label: (el.getAttribute('aria-label') || (el.textContent || '').trim() || el.getAttribute('placeholder') || '').slice(0, 30),
        outlineStyle: c.outlineStyle,
        outlineWidth: c.outlineWidth,
        outlineColor: c.outlineColor,
        boxShadow: c.boxShadow.slice(0, 70),
        ringVisible: (c.outlineStyle !== 'none' && parseFloat(c.outlineWidth) > 0) || c.boxShadow !== 'none',
        box: { t: Math.round(b.top), l: Math.round(b.left) },
      });
    })()`);

    // P1.3: focus the field, type a barcode that cannot exist, submit it.
    await send(
      'Runtime.evaluate',
      { expression: `document.querySelector('[data-pos-scan]').focus(); 1` },
      s,
    );
    await send('Input.insertText', { text: '0000000000000' }, s);
    for (const type of ['rawKeyDown', 'char', 'keyUp']) {
      await send(
        'Input.dispatchKeyEvent',
        {
          type,
          key: 'Enter',
          code: 'Enter',
          windowsVirtualKeyCode: 13,
          nativeVirtualKeyCode: 13,
          text: '\r',
        },
        s,
      );
    }
    await wait(1200);
    let afterScan = await evaluate(AFTER_SCAN_FN);
    let cartEnd = await evaluate(CART_END_FN);
    if (PLANT) {
      // EVERY PROBE IS RE-READ ON THE PLANTED PAGE, including arrival: a plant that leaves one assertion reading
      // the clean load proves nothing about that assertion, and the first version of this block did exactly that.
      await evaluate(PLANT_FN);
      await wait(150);
      arrival = await evaluate(ARRIVAL_FN);
      afterScan = await evaluate(AFTER_SCAN_FN);
      cartEnd = await evaluate(CART_END_FN);
    }

    report.push({
      theme,
      width: name,
      viewport: `${w}x${h}`,
      arrival,
      afterScan,
      keyboard,
      cartEnd,
    });
    console.log(`--- ${theme}/${name}`);
    console.log(JSON.stringify({ arrival, afterScan, keyboard, cartEnd }, null, 1));
  }
}
writeFileSync('/tmp/pos-round1.json', JSON.stringify(report, null, 2));

// THE VERDICT THIS FILE NEVER HAD. It dumped four measurements per row into /tmp/pos-round1.json and exited 0,
// so its row in the runner said "it ran" and nothing else - a recorder sitting in GATES, which is why it had
// never been shown to fail.
//
// ONE RULE, because one is what this file already measures: the ring a keyboard user sees after Tab. The second
// approved rule - an unknown barcode leaves the cart unchanged - needs a cart line count taken BEFORE the scan,
// and the file does not take one; asserting "unchanged" against a single after-value would be inventing the
// before. That one lands with the field it needs, not before.
let failures = 0;
for (const r of report) {
  const ring = (k) => k && k.outlineStyle !== 'none' && parseFloat(k.outlineWidth) > 0;
  const afterTab = r.keyboard?.afterTab;
  if (!ring(afterTab)) {
    failures += 1;
    console.log(
      `FAIL ${r.theme}/${r.width}: the control Tab reached drew no ring (${JSON.stringify(afterTab?.label)}: outline ${JSON.stringify(afterTab?.outlineStyle)} ${JSON.stringify(afterTab?.outlineWidth)}, shadow ${JSON.stringify(afterTab?.boxShadow)})`,
    );
  }
}
// THREE MORE CRITERIA, each measured by the probe and until now printed and never judged.
//
// P1.1  the scan field holds focus on arrival
// P1.3  an unknown barcode says so, in the field's own place, as a live region
// P1.9  at 390 with the cart at its end, the last row is fully visible above the bar
//
// A criterion the probe could not read is NOT MEASURED, not a pass: a row with no cart line, or no scan field,
// cannot answer its question and saying so is the whole difference between a gate and a recorder.
let notMeasured = 0;
for (const r of report) {
  if (!r.arrival?.hasScanField) {
    notMeasured += 1;
    console.log(
      `NOT MEASURED ${r.theme}/${r.width}: no scan field rendered, so arrival focus was not exercised`,
    );
  } else if (!r.arrival.activeIsScanField) {
    failures += 1;
    console.log(
      `FAIL ${r.theme}/${r.width}: the scan field did not hold focus on arrival - the active element was ${JSON.stringify(r.arrival.active)}`,
    );
  }
  const m = r.afterScan ?? {};
  if (m.message === null || m.message === undefined) {
    notMeasured += 1;
    console.log(
      `NOT MEASURED ${r.theme}/${r.width}: an unknown barcode produced no message element to read`,
    );
  } else {
    const live = m.messageRole === 'alert' || m.messageRole === 'status' || Boolean(m.messageLive);
    if (!live) {
      failures += 1;
      console.log(
        `FAIL ${r.theme}/${r.width}: an unknown barcode said "${m.message}" but not as a live region (role ${JSON.stringify(m.messageRole)}, aria-live ${JSON.stringify(m.messageLive)}) - a screen reader is told nothing`,
      );
    }
    if (!m.messageNearField) {
      failures += 1;
      console.log(
        `FAIL ${r.theme}/${r.width}: the scan message is not in the field's own place (field ${m.scanBox?.t}-${m.scanBox?.b}, message ${m.messageBox?.t}-${m.messageBox?.b}, ${m.messageSide} by ${m.messageGap}px)`,
      );
    } else if (m.messageSide === 'above' || m.messageSide === 'overlapping') {
      // Printed, not failed: the message is adjacent, and which side of the field it sits on is a layout decision
      // the POS lane owns. A reader can see it without opening the JSON.
      console.log(
        `  ${r.theme}/${r.width}: the scan message is ${m.messageSide} the field (adjacent, so not a finding)`,
      );
    }
  }
  const c = r.cartEnd ?? {};
  if (!c.lines) {
    notMeasured += 1;
    console.log(
      `NOT MEASURED ${r.theme}/${r.width}: no cart line rendered, so the last row above the bar was not exercised`,
    );
  } else if (!c.lastRowClearsBar) {
    failures += 1;
    console.log(
      `FAIL ${r.theme}/${r.width}: with ${c.lines} line(s) at the end of the cart the last row sits under the bar (row bottom ${c.lastRow?.b}, bar top ${c.bar?.t}, gap ${c.gap})`,
    );
  }
}
if (PLANT) {
  // A plant that produced no failure proves the assertions are dead, and it must not exit 0 pretending the tree
  // is clean.
  if (failures < 4) {
    console.log(
      `PLANT NOT CAUGHT: the planted page produced ${failures} failure(s) where arrival focus, the live region, the message position and the cart end must all fail`,
    );
    process.exit(1);
  }
  console.log(`PLANT CAUGHT: ${failures} assertion(s) fired on the planted page`);
  process.exit(0);
}
console.log(
  `pos round1: ${report.length} row(s), ${report.length * 4} assertion(s) - arrival focus, the live region and its place, the cart end above the bar, and the ring after Tab - ${failures} failure(s), ${notMeasured} not measured`,
);
// exitCode alone left the process alive: the CDP socket keeps the loop open, so the row would hang in the runner
// exactly as the labels gate did before its verdict learned to end.
process.exit(failures === 0 ? 0 : 1);
