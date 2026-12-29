// What the returns screen SHOWS, per fact, at every width and in both themes.
//
// Same four columns as the point-of-sale audit (harness/facts.mjs), for the same reason:
// "not visible" is not one thing. A fact can be absent from the DOM, present but behind a
// closed collapse, present but killed by a utility class at one width, or visible.
//   absent        no element carries the hook at all
//   collapsed     elements exist, none has a rect, and something above them is closed
//   hidden-layout elements exist, none has a rect, and nothing above them is closed
//   visible       at least one element has a rect
//
// The list is what a pharmacist needs on this screen, in their words, not what was easy to
// hook. Two of them are the owner's own rule split into two facts (2026-12-15): what the
// customer gets back, and what goes back on the shelf. A screen that shows them as one
// number is the defect that rule exists to prevent.
export const FACTS_RETURNS = [
  {
    key: 'invoice_number',
    hook: '[data-returns-invoice]',
    fact: 'which invoice the return is against',
  },
  { key: 'sold', hook: '[data-returns-sold]', fact: 'how many were sold' },
  { key: 'already_returned', hook: '[data-returns-returned]', fact: 'how many already came back' },
  { key: 'returnable', hook: '[data-returns-returnable]', fact: 'how many can still come back' },
  {
    key: 'qty_to_return',
    hook: '[data-returns-qty]',
    fact: 'where the pharmacist types the quantity',
  },
  {
    key: 'condition',
    hook: '[data-returns-condition]',
    fact: 'whether the pack came back sound or damaged',
  },
  {
    key: 'condition_effect',
    hook: '[data-returns-effect]',
    fact: 'what that condition does to the shelf',
  },
  {
    key: 'fully_returned_reason',
    hook: '[data-returns-fully-returned]',
    fact: 'why a line cannot come back again',
  },
  { key: 'line_refund', hook: '[data-returns-line-refund]', fact: 'what this line refunds' },
  {
    key: 'refund_total_estimate',
    hook: '[data-returns-est-total]',
    fact: 'what the whole return comes to',
  },
  { key: 'create_action', hook: '[data-returns-create]', fact: 'the way to record the return' },
  {
    key: 'no_permission',
    hook: '[data-returns-no-permission]',
    fact: 'why the form cannot be used',
  },
  { key: 'credit_note', hook: '[data-returns-credit-note]', fact: 'the credit note itself' },
  { key: 'credit_date', hook: '[data-returns-credit-date]', fact: 'when the money went back' },
  {
    key: 'disposition',
    hook: '[data-returns-disposition]',
    fact: 'whether the pack went back on the shelf',
  },
  {
    key: 'history_row',
    hook: '[data-returns-history-row]',
    fact: 'one credit note in the history',
  },
  { key: 'history_total', hook: '[data-returns-total]', fact: 'what that credit note refunded' },
  { key: 'history_date', hook: '[data-returns-date]', fact: 'when it happened' },
  {
    key: 'history_count',
    hook: '[data-returns-count]',
    fact: 'how many returns exist beyond this page',
  },
  {
    key: 'empty_action',
    hook: '[data-returns-empty-action]',
    fact: 'what to do when there are none',
  },
];

export const FACTS_RETURNS_EXPR = `(() => {
  const FACTS = ${JSON.stringify(FACTS_RETURNS)};
  const closed = (el) => {
    let node = el;
    while (node && node !== document.body) {
      const cs = getComputedStyle(node);
      if (node.hasAttribute && (node.getAttribute('data-state') === 'closed' || node.hasAttribute('hidden'))) return true;
      if (cs.display === 'none' || cs.visibility === 'hidden') return true;
      if (node.getAttribute && node.getAttribute('aria-hidden') === 'true') return true;
      node = node.parentElement;
    }
    return false;
  };
  const out = {};
  for (const f of FACTS) {
    const els = Array.from(document.querySelectorAll(f.hook));
    if (els.length === 0) { out[f.key] = { state: 'absent', n: 0 }; continue; }
    const vis = els.filter((el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
    if (vis.length > 0) {
      const el = vis[0];
      const r = el.getBoundingClientRect();
      out[f.key] = { state: 'visible', n: els.length, visible: vis.length,
        at: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)] };
      continue;
    }
    out[f.key] = { state: closed(els[0]) ? 'collapsed' : 'hidden-layout', n: els.length };
  }
  // TARGETS, HIT-TESTED. A rect count over-counts: a control laid out below the fold has a
  // rect and cannot be hit, and the stores lane measured 304 rects where 23 controls were
  // painted. So every control is asked of the screen itself - elementFromPoint at its own
  // centre - and only a control that answers is counted as one the pharmacist must hit.
  const controls = Array.from(document.querySelectorAll('button,input,select,a[href],[role="tab"]'))
    .filter((el) => {
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0;
    });
  const painted = [];
  const hit = [];
  for (const el of controls) {
    const r = el.getBoundingClientRect();
    const inView = r.bottom > 0 && r.top < window.innerHeight && r.right > 0 && r.left < window.innerWidth;
    if (!inView) continue;
    painted.push(el);
    const cx = Math.min(Math.max(r.left + r.width / 2, 0), window.innerWidth - 1);
    const cy = Math.min(Math.max(r.top + r.height / 2, 0), window.innerHeight - 1);
    const at = document.elementFromPoint(cx, cy);
    const answers = at && (el === at || el.contains(at));
    if (answers) hit.push({ el, w: Math.round(r.width), h: Math.round(r.height) });
  }
  const small = hit.filter((c) => (c.w < 44 || c.h < 44));
  // WHAT WAS ON TOP. A hit column without this is a number that costs a lane an hour: the
  // controls behind an open dialog and the controls under a toast are both "painted and not
  // hit", and they are not the same finding. Every miss names the element that answered.
  const misses = [];
  for (const el of painted) {
    const r = el.getBoundingClientRect();
    const cx = Math.min(Math.max(r.left + r.width / 2, 0), window.innerWidth - 1);
    const cy = Math.min(Math.max(r.top + r.height / 2, 0), window.innerHeight - 1);
    const at = document.elementFromPoint(cx, cy);
    if (at && (el === at || el.contains(at))) continue;
    misses.push({
      control: (el.textContent || el.getAttribute('aria-label') || el.tagName).trim().slice(0, 24),
      covered_by: at ? at.tagName.toLowerCase() + (at.getAttribute('role') ? '[role=' + at.getAttribute('role') + ']' : '') + ' ' + (at.textContent || '').trim().slice(0, 24) : 'nothing',
      // A DISABLED CONTROL DOES NOT RECEIVE THE HIT, BY DESIGN. Counting it as a miss is the
      // instrument's error, not the screen's: elementFromPoint returns the parent because the
      // browser is refusing the control, which is exactly what disabled means.
      disabled: el.disabled === true || el.getAttribute('aria-disabled') === 'true',
      in_toast: !!(at && at.closest('[role="status"]')),
      // The covering element is usually the dialog's own panel, which may not carry the role
      // itself - so the test walks up from whatever answered, for either marker.
      in_dialog: !!(at && at.closest('[role="dialog"], [aria-modal="true"]')),
    });
  }
  // The toast stack itself, with its box, so a reader can tell a frozen notification from a
  // sticky bar: fixed, bottom-start, z-50, pointer-events-auto on each row.
  const toasts = Array.from(document.querySelectorAll('[role="status"] > div')).map((el) => {
    const r = el.getBoundingClientRect();
    return { text: (el.textContent || '').trim().slice(0, 40), rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)] };
  });
  // HOW TALL ONE INVOICE LINE IS. The scorer's finding was a number (395px at 390, three
  // lines to a 1,200px scroll), so the answer has to be a number measured on the frame that
  // claims it rather than a shape that looks shorter.
  out.__cards = Array.from(document.querySelectorAll('[data-returns-line]')).map((el) =>
    Math.round(el.getBoundingClientRect().height),
  );
  out.__targets = {
    painted: painted.length,
    hit: hit.length,
    under44: small.length,
    smallest: small.slice(0, 4).map((c) => ({ w: c.w, h: c.h, text: (c.el.textContent || c.el.getAttribute('aria-label') || c.el.tagName).trim().slice(0, 24) })),
    misses: misses.slice(0, 12),
    unexplained: misses.filter((m) => !m.disabled && !m.in_toast && !m.in_dialog).length,
    disabled_misses: misses.filter((m) => m.disabled).length,
    toasts,
  };
  return out;
})()`;
