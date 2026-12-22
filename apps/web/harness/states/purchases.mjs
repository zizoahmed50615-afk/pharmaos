// THE TWO TABS OF THE PURCHASES SCREEN. The page kept its tab in useState only, so `suppliers` - the tab
// where a distributor's action column was found missing - could not be reached by any sweep, by a link or by
// a reload. It reads ?tab= now, the same way /reports and /inventory do, and these states assert the tab
// strip's own state rather than any sentence the dictionary owns.
export const purchasesStates = {
  PurBranchError: {
    page: 'purchases',
    plant: 'branches-error',
    // THE PAGE'S NAME SURVIVES A FAILED READ. `plant: 'branches-error'` makes the branch read fail on any
    // screen (harness/entry.tsx), so this row exists to hold one property: the page's own heading is in the
    // viewport while the read has failed. The copy is read from the dictionary, never pinned - a state that
    // asserts the error sentence breaks the day the sentence improves.
    assert: `(() => {
      const title = window.say('purchases.page_title');
      const h1 = Array.from(document.querySelectorAll('h1')).find((n) => (n.textContent || '').includes(title)) || null;
      const b = h1 ? h1.getBoundingClientRect() : null;
      const titled = !!b && b.top >= 0 && b.bottom <= window.innerHeight && b.width > 0;
      const alert = !!document.querySelector('[role="alert"]');
      const retry = Array.from(document.querySelectorAll('button')).length > 0;
      return { ok: titled && alert && retry, titled, alert, retry, top: b ? Math.round(b.top) : null };
    })()`,
  },

  poOrders: {
    page: 'purchases',
    tab: 'orders',
    assertionText: 'The orders tab is the selected tab and its panel renders.',
    assert: `(() => {
      const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
      const selected = tabs.filter((tab) => tab.getAttribute('aria-selected') === 'true');
      const panel = document.querySelector('[role="tabpanel"]') ?? document.querySelector('main');
      const body = (panel?.innerText ?? '').replace(/\\s+/g, ' ').trim();
      const rawKey = /(^|\\s)[a-z][a-z0-9]*(?:[._][a-z0-9]+)+(\\s|$)/.test(body);
      return { ok: tabs.length >= 2 && selected.length === 1 && tabs.indexOf(selected[0]) === 0 && body.length > 0 && !rawKey,
        tabs: tabs.length, selectedIndex: selected.length === 1 ? tabs.indexOf(selected[0]) : null, panelText: body.length, rawKey };
    })()`,
  },
  poSuppliers: {
    page: 'purchases',
    tab: 'suppliers',
    assertionText:
      'The suppliers tab is the selected tab - reached by ?tab=suppliers, which is the tab no sweep could open before - and its panel renders.',
    assert: `(() => {
      const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
      const selected = tabs.filter((tab) => tab.getAttribute('aria-selected') === 'true');
      const panel = document.querySelector('[role="tabpanel"]') ?? document.querySelector('main');
      const body = (panel?.innerText ?? '').replace(/\\s+/g, ' ').trim();
      const rawKey = /(^|\\s)[a-z][a-z0-9]*(?:[._][a-z0-9]+)+(\\s|$)/.test(body);
      return { ok: tabs.length >= 2 && selected.length === 1 && tabs.indexOf(selected[0]) === 1 && body.length > 0 && !rawKey,
        tabs: tabs.length, selectedIndex: selected.length === 1 ? tabs.indexOf(selected[0]) : null, panelText: body.length, rawKey };
    })()`,
  },
};
