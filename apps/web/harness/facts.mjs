// What the screen SHOWS, per fact, at every width - the four-column audit.
//
// Why this exists: the POS is two compositions (a table and a phone card) and a
// fact can be missing from one of them without anyone deciding to remove it.
// Three defects found tonight were one mechanism: `max-sm:hidden` on the
// customer's name, `hidden lg:block` on the customer card, `sm:hidden` on the
// bar's pay blocker. Each was one utility class whose job is to make a fact
// untrue at a width, and each was invisible to every check that counted a
// string somewhere in the body text.
//
// The columns are four, not two, because "not visible" is not one thing:
//
//   absent          no element carries the hook at all
//   collapsed       elements exist, none has a rect, and at least one sits inside
//                   something closed - a menu, a dialog, a hidden ancestor. This
//                   is a DELIBERATE collapse or a composition that does not draw
//                   the fact until asked, and it belongs in the allowlist with a
//                   reason rather than in a defect list.
//   hidden-layout   elements exist, none has a rect, and nothing above them is
//                   closed. This is a class making a fact untrue at this width,
//                   which is the defect class.
//   visible         at least one element has a rect.
//
// A probe that only counted visible/non-visible read the serial capture (a menu
// item) as a missing feature. The collapsed column is what stops that.
//
// The list comes from the product, not from the hooks that were easy to add: it
// is the set of facts a cashier needs about a line, a sale or a customer, and
// every one of them is expected in both compositions unless the allowlist says
// otherwise, in the cashier's words, with a reason.

export const FACTS = [
  { key: 'line_qty', hook: '[data-pos-qty]', fact: 'how many' },
  { key: 'line_total', hook: '[data-pos-line-total]', fact: 'what the line costs' },
  { key: 'shelf', hook: '[data-pos-shelf]', fact: 'where the pack is on the shelf' },
  { key: 'shortage', hook: '[id^=pos-shortage-]', fact: 'why the line cannot be sold' },
  {
    key: 'rx_state',
    hook: '[data-pos-rx-state]',
    fact: 'that the line needs a prescription, and whether one is attached',
  },
  { key: 'rx_action', hook: '[data-pos-rx-marker]', fact: 'the way to attach one' },
  { key: 'serials', hook: '[data-pos-serial-marker]', fact: 'the way to capture a serial' },
  {
    key: 'alternatives',
    hook: '[data-pos-alternatives-open]',
    fact: 'the way to resolve a shortage',
  },
  { key: 'customer_name', hook: '[data-pos-customer-name]', fact: 'who the sale is for' },
  { key: 'pay_total', hook: '[data-pos-bar-total-amount]', fact: 'what the sale comes to' },
  { key: 'pay_blocker', hook: '[data-pos-pay-reason]', fact: 'why the sale cannot be paid' },
  { key: 'undo', hook: '[data-undo-bar]', fact: 'the way back from a deletion' },
];

// The probe itself. It classifies each fact into one of the four columns and
// reports the element it measured, so a row can be checked by a reader instead
// of trusted.
export const FACTS_EXPR = `(() => {
  const FACTS = ${JSON.stringify(FACTS)};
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
        at: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
        el: el.tagName.toLowerCase() };
      continue;
    }
    const why = closed(els[0]) ? 'collapsed' : 'hidden-layout';
    out[f.key] = { state: why, n: els.length, el: els[0].tagName.toLowerCase() };
  }
  return out;
})()`;
