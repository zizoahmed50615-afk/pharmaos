/* The functions below run inside the page, not in node: they are stringified and sent to Chrome.
   The browser globals they use - document, window, location, Event, getComputedStyle,
   requestAnimationFrame - are declared once for the whole harness in eslint.config.mjs, so this
   file no longer carries its own list. NodeFilter is not in that list because only this file uses
   it, and a per-file `global` comment is the right size for a name with one user. */
/* global NodeFilter */
// Probe expressions used by the capture pipeline, written as real functions and
// stringified at import time. That keeps one copy of each measurement - the gate,
// the sweep and the capture all run this same code - and it keeps the shell out of
// the expression, which is where a quoting bug turns a measurement into a syntax
// error that reads as a page failure.

function iconOrderProbe() {
  const rtl = getComputedStyle(document.documentElement).direction === 'rtl';
  const out = { declaredStart: [], declaredEnd: [], undeclared: [], all: [], rtl, pairs: 0 };
  const textBox = (el) => {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!n.textContent.trim()) continue;
      if (n.parentElement && n.parentElement.closest('[aria-hidden="true"], .sr-only')) continue;
      if (n.parentElement && n.parentElement.closest('svg')) continue;
      const range = document.createRange();
      range.selectNodeContents(n);
      const b = range.getBoundingClientRect();
      if (b.width > 0 && b.height > 0) return { box: b, text: n.textContent.trim() };
    }
    return null;
  };
  for (const el of document.querySelectorAll('a, button, [role="button"], [data-icon-slot]')) {
    const icon = el.querySelector('svg');
    if (!icon) continue;
    const found = textBox(el);
    if (!found || found.text.length < 2) continue;
    const i = icon.getBoundingClientRect();
    const l = found.box;
    if (i.width === 0 || i.width > 200) continue;
    out.pairs += 1;
    const iconAtStart = rtl
      ? i.left + i.width / 2 > l.left + l.width / 2
      : i.left + i.width / 2 < l.left + l.width / 2;
    const slot = el.querySelector('[data-icon-slot]') || el.closest('[data-icon-slot]');
    const declared = slot
      ? slot.getAttribute('data-icon-slot')
      : icon.hasAttribute('data-icon-trailing')
        ? 'end'
        : null;
    const row = {
      text: found.text.slice(0, 24),
      iconAtStart,
      declared,
      inHeader: !!(el.closest('header') || el.closest('nav')),
    };
    out.all.push(row);
    if (declared === 'start' && !iconAtStart) out.declaredStart.push(row);
    else if (declared === 'end' && iconAtStart) out.declaredEnd.push(row);
    else if (declared === null) out.undeclared.push(row);
  }
  return JSON.stringify(out);
}

function topbarProbe() {
  const B = (el) => {
    const b = el.getBoundingClientRect();
    return {
      l: Math.round(b.left),
      r: Math.round(b.right),
      t: Math.round(b.top),
      b: Math.round(b.bottom),
    };
  };
  const h = document.querySelector('header');
  const items = h
    ? Array.from(h.querySelectorAll('a,button,[role="menuitem"],[role="tab"]'))
        .map((el) => ({ text: (el.textContent || '').trim().slice(0, 18), ...B(el) }))
        .filter((x) => x.r - x.l > 0)
    : [];
  const hits = [];
  for (let i = 0; i < items.length; i += 1) {
    for (let j = i + 1; j < items.length; j += 1) {
      const a = items[i];
      const c = items[j];
      if (a.l < c.r && c.l < a.r && a.t < c.b && c.t < a.b) hits.push(`${a.text} <> ${c.text}`);
    }
  }
  return JSON.stringify({ header: h ? B(h) : null, items, overlaps: hits });
}

export const ICON_ORDER_EXPR = `(${iconOrderProbe.toString()})()`;
export const TOPBAR_EXPR = `(${topbarProbe.toString()})()`;

// The shelf track and the row heights, measured the same way the round reviewed
// them: type a term into the sale's own scan box, wait for the debounced search,
// then read every result row and every badge. Async on purpose - the pipeline
// awaits it, so the pack and the screenshot that follow include the results.
async function shelfTrackProbe() {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const box = document.querySelector('[data-pos-scan]');
  if (!box) return JSON.stringify({ error: 'no scan box' });
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
  setter.call(box, 'بانادول');
  box.dispatchEvent(new Event('input', { bubbles: true }));
  await sleep(1200);
  const lines = (el) => {
    const range = document.createRange();
    range.selectNodeContents(el);
    return range.getClientRects().length;
  };
  const rows = Array.from(document.querySelectorAll('[data-pos-result]')).map((r) => {
    const b = r.getBoundingClientRect();
    const track = r.querySelector('.grid');
    const cells = track ? Array.from(track.children) : [];
    return {
      id: r.getAttribute('data-pos-result'),
      rowHeight: Math.round(b.height),
      cells: cells.map((c) => {
        const cb = c.getBoundingClientRect();
        return {
          text: (c.textContent || '').trim().slice(0, 14),
          left: Math.round(cb.left),
          right: Math.round(cb.right),
          width: Math.round(cb.width),
        };
      }),
      badges: Array.from(r.querySelectorAll('[class*=rounded-full]')).map((x) => ({
        text: (x.textContent || '').trim().slice(0, 14),
        height: Math.round(x.getBoundingClientRect().height),
        lines: lines(x),
      })),
    };
  });
  return JSON.stringify({
    viewport: { w: window.innerWidth, h: window.innerHeight },
    rowCount: rows.length,
    rows,
  });
}

export const SHELF_TRACK_EXPR = `(${shelfTrackProbe.toString()})()`;

// The flow lens, asked as behaviour rather than as markup: does an unfinished sale
// survive a tab switch, and does a tab holding one refuse to close on the first tap.
// Everything here is a click and a read of the page's own state - no fixture seeds the
// cart, so a pass means the screen did it.
async function flowTabsProbe() {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const out = { steps: [] };
  const qtyCount = () => document.querySelectorAll('[data-pos-qty]').length;
  const scan = document.querySelector('[data-pos-scan]');
  if (!scan) return JSON.stringify({ error: 'no scan box' });
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
  setter.call(scan, 'بانادول');
  scan.dispatchEvent(new Event('input', { bubbles: true }));
  await sleep(1200);
  const first = document.querySelector('[data-pos-result]');
  out.steps.push({
    step: 'search results',
    count: document.querySelectorAll('[data-pos-result]').length,
  });
  if (!first) return JSON.stringify(out);
  first.click();
  await sleep(900);
  out.steps.push({ step: 'after adding a line', qtyInputs: qtyCount() });
  const tabs = () =>
    Array.from(document.querySelectorAll('[data-tab]')).map((t) => ({
      href: t.getAttribute('data-tab'),
      dirty: t.getAttribute('data-dirty'),
      text: t.textContent.trim().slice(0, 18),
    }));
  out.tabsBefore = tabs();
  const other = Array.from(document.querySelectorAll('[data-tab]')).find(
    (t) => t.getAttribute('data-tab') !== '/pos',
  );
  if (other) {
    other.click();
    await sleep(900);
  }
  out.steps.push({
    step: 'after switching away',
    qtyInputs: qtyCount(),
    url: location.pathname + location.search,
  });
  const posTab = Array.from(document.querySelectorAll('[data-tab]')).find(
    (t) => t.getAttribute('data-tab') === '/pos',
  );
  if (posTab) {
    posTab.click();
    await sleep(900);
  }
  out.steps.push({
    step: 'after switching back',
    qtyInputs: qtyCount(),
    url: location.pathname + location.search,
  });
  // The close control on the POS tab: one tap on a tab holding work must arm a
  // confirm, not close it.
  const posTab2 = Array.from(document.querySelectorAll('[data-tab]')).find(
    (t) => t.getAttribute('data-tab') === '/pos',
  );
  const row = posTab2 ? posTab2.closest('div') : null;
  const closeBtn = row ? row.querySelector('button[aria-label]') : null;
  out.closeLabelBefore = closeBtn ? closeBtn.getAttribute('aria-label') : null;
  if (closeBtn) {
    closeBtn.click();
    await sleep(500);
  }
  const stillOpen = !!Array.from(document.querySelectorAll('[data-tab]')).find(
    (t) => t.getAttribute('data-tab') === '/pos',
  );
  const closeBtn2 = row ? row.querySelector('button[aria-label]') : null;
  out.afterFirstCloseTap = {
    tabStillOpen: stillOpen,
    closeLabel: closeBtn2 ? closeBtn2.getAttribute('aria-label') : null,
    confirming: closeBtn2 ? closeBtn2.getAttribute('data-confirming') : null,
    qtyInputs: qtyCount(),
  };
  return JSON.stringify(out);
}

/**
 * Does an unfinished sale survive leaving the screen and coming back?
 *
 * This probe exists because the answer used to be guaranteed by the instrument:
 * the harness's router answered every question with '/' and its push() did
 * nothing, so "switching away" never unmounted the sale and the count could not
 * change. It now navigates through the harness's real in-memory router
 * (shims/next-navigation.ts) - the same push the tab strip calls - so POS
 * genuinely unmounts, and the question is answered by what is on the screen
 * after it mounts again.
 *
 * The route is read from <html data-route>, not from window.location: the harness
 * runs from a file:// URL that never changes.
 */
async function flowParkProbe() {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const out = { steps: [] };
  const qtyCount = () => document.querySelectorAll('[data-pos-qty]').length;
  const route = () => document.documentElement.getAttribute('data-route');
  const tabs = () =>
    Array.from(document.querySelectorAll('[data-tab]')).map((t) => ({
      href: t.getAttribute('data-tab'),
      dirty: t.getAttribute('data-dirty'),
    }));
  const scan = document.querySelector('[data-pos-scan]');
  if (!scan) return JSON.stringify({ error: 'no scan box' });
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
  setter.call(scan, 'بانادول');
  scan.dispatchEvent(new Event('input', { bubbles: true }));
  await sleep(1200);
  const first = document.querySelector('[data-pos-result]');
  if (!first) return JSON.stringify({ error: 'no search result' });
  first.click();
  await sleep(900);
  out.steps.push({ step: 'sale started', route: route(), qtyInputs: qtyCount(), tabs: tabs() });
  const navigate = window.__harnessNavigate;
  if (typeof navigate !== 'function') return JSON.stringify({ ...out, error: 'no harness router' });
  navigate('/catalog');
  await sleep(1200);
  out.steps.push({
    step: 'left for the catalogue',
    route: route(),
    qtyInputs: qtyCount(),
    tabs: tabs(),
  });
  const posTab = Array.from(document.querySelectorAll('[data-tab]')).find(
    (t) => t.getAttribute('data-tab') === '/pos',
  );
  if (posTab) posTab.click();
  await sleep(1400);
  out.steps.push({ step: 'back on the sale', route: route(), qtyInputs: qtyCount(), tabs: tabs() });
  return JSON.stringify(out);
}

export const FLOW_PARK_EXPR = `(${flowParkProbe.toString()})()`;

export const FLOW_TABS_EXPR = `(${flowTabsProbe.toString()})()`;

// What one press of a line's delete control actually does, measured before and after
// the press in the same tab: the row count, the undo bar the page renders in response,
// where that bar lands relative to the viewport, whether anything carries a live region
// at rest, and where focus ends up. Written because "the confirmation is not in the
// resting pack" is not the same claim as "there is no confirmation", and only a press
// can tell them apart.
async function deleteUndoProbe() {
  try {
    const B = (el) => {
      const b = el.getBoundingClientRect();
      return {
        l: Math.round(b.left),
        t: Math.round(b.top),
        w: Math.round(b.width),
        h: Math.round(b.height),
      };
    };
    const text = (el) => (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 60);
    const cartRows = () =>
      Array.from(document.querySelectorAll('tbody tr')).filter((tr) =>
        Array.from(tr.querySelectorAll('button')).some((b) => b.textContent.trim() === '✕'),
      );
    const liveRegions = () =>
      Array.from(
        document.querySelectorAll(
          '[role="status"],[role="alert"],[role="alertdialog"],[role="dialog"],[aria-live]',
        ),
      ).map((el) => ({
        role: el.getAttribute('role'),
        live: el.getAttribute('aria-live') || '(implicit)',
        ...B(el),
        text: text(el),
        inViewport:
          el.getBoundingClientRect().top < window.innerHeight &&
          el.getBoundingClientRect().bottom > 0,
      }));
    const frame = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    const rowsBefore = cartRows();
    const regionsAtRest = liveRegions();
    const before = {
      rows: rowsBefore.length,
      liveRegions: regionsAtRest,
      scrollY: Math.round(window.scrollY),
    };
    const target =
      rowsBefore[0] &&
      Array.from(rowsBefore[0].querySelectorAll('button')).find(
        (b) => b.textContent.trim() === '✕',
      );
    if (!target) return JSON.stringify({ before, error: 'no delete control found in the cart' });
    const targetBox = B(target);
    target.click();
    await frame();
    await new Promise((r) => setTimeout(r, 400));
    await frame();
    const bar = document.querySelector('[data-undo-bar]');
    const after = {
      rows: cartRows().length,
      liveRegions: liveRegions(),
      undoBar: bar
        ? {
            ...B(bar),
            text: text(bar),
            role: bar.getAttribute('role'),
            inViewport:
              bar.getBoundingClientRect().top < window.innerHeight &&
              bar.getBoundingClientRect().bottom > 0,
            distanceBelowFold: Math.max(
              0,
              Math.round(bar.getBoundingClientRect().top - window.innerHeight),
            ),
            action: (() => {
              const b = bar.querySelector('[data-undo-action]');
              return b ? { text: text(b), disabled: b.disabled, ...B(b) } : null;
            })(),
            colour: getComputedStyle(bar).color,
            background: getComputedStyle(bar).backgroundColor,
            border: getComputedStyle(bar).borderTopColor,
          }
        : null,
      focus: (() => {
        const el = document.activeElement;
        if (!el || el === document.body) return null;
        return {
          tag: el.tagName.toLowerCase(),
          label: (
            el.getAttribute('aria-label') ||
            el.getAttribute('placeholder') ||
            text(el)
          ).slice(0, 30),
        };
      })(),
      scrollY: Math.round(window.scrollY),
    };
    // Second press of the same control proves the undo bar's own state change rather
    // than only its first appearance.
    const bar2 = document.querySelector('[data-undo-action]');
    if (bar2 && !bar2.disabled) {
      bar2.click();
      await frame();
      await new Promise((r) => setTimeout(r, 300));
      await frame();
      after.afterUndo = {
        rows: cartRows().length,
        undoBar: document.querySelector('[data-undo-bar]')
          ? {
              text: text(document.querySelector('[data-undo-bar]')),
              action: (() => {
                const b = document.querySelector('[data-undo-action]');
                return b ? { text: text(b), disabled: b.disabled } : null;
              })(),
            }
          : null,
      };
    }
    return JSON.stringify({ before, target: targetBox, after });
  } catch (e) {
    return JSON.stringify({
      error: String(e && e.message),
      stack: String(e && e.stack).slice(0, 300),
    });
  }
}
export const DELETE_UNDO_EXPR = `(${deleteUndoProbe.toString()})()`;
