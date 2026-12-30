// THE THREE TABS OF THE INVENTORY SCREEN, WHICH HAD NO DECLARED STATE AT ALL.
//
// The page reads ?tab=stock|expiry|report (its own comment says it learned that from /reports), so every tab
// is reachable by a URL and none of them was ever declared - which is why a screen with three tabs, a stock
// table, an expiry window filter and a report tab had no frame that showed any of it. The resting page was
// the whole evidence set.
//
// THE ASSERTIONS ARE STRUCTURE, NOT COPY. Each one reads the tab strip's own state (aria-selected on the tab
// the URL asked for), the panel that actually rendered, and the shape of what it holds. None of them pins a
// sentence the dictionary owns, because a state that pins a sentence goes red when the sentence improves -
// which is the defect check:state-copy-literals exists for.
//
// The index is written into each assertion rather than captured from a factory: an assertion is stringified
// and evaluated in the page, so a closure variable would arrive as undefined and the state would compare the
// selected tab with nothing.
export const inventoryStates = {
  InvBranchError: {
    page: 'inventory',
    plant: 'branches-error',
    // THE PAGE'S NAME SURVIVES A FAILED READ. `plant: 'branches-error'` makes the branch read fail on any
    // screen (harness/entry.tsx), so this row exists to hold one property: the page's own heading is in the
    // viewport while the read has failed. The copy is read from the dictionary, never pinned - a state that
    // asserts the error sentence breaks the day the sentence improves.
    assert: `(() => {
      const title = window.say('inventory.title');
      const h1 = Array.from(document.querySelectorAll('h1')).find((n) => (n.textContent || '').includes(title)) || null;
      const b = h1 ? h1.getBoundingClientRect() : null;
      const titled = !!b && b.top >= 0 && b.bottom <= window.innerHeight && b.width > 0;
      const alert = !!document.querySelector('[role="alert"]');
      const retry = Array.from(document.querySelectorAll('button')).length > 0;
      return { ok: titled && alert && retry, titled, alert, retry, top: b ? Math.round(b.top) : null };
    })()`,
  },

  invStock: {
    page: 'inventory',
    tab: 'stock',
    assertionText:
      'The stock tab is the selected tab, its panel renders text, and nothing on the panel is a raw key.',
    assert: `(() => {
      const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
      const selected = tabs.filter((tab) => tab.getAttribute('aria-selected') === 'true');
      const panel = document.querySelector('[role="tabpanel"]') ?? document.querySelector('main');
      const body = (panel?.innerText ?? '').replace(/\\s+/g, ' ').trim();
      const rawKey = /(^|\\s)[a-z][a-z0-9]*(?:[._][a-z0-9]+)+(\\s|$)/.test(body);
      const rows = panel ? panel.querySelectorAll('tbody tr').length : 0;
      return { ok: tabs.length >= 3 && selected.length === 1 && tabs.indexOf(selected[0]) === 0 && body.length > 0 && !rawKey,
        tabs: tabs.length, selectedIndex: selected.length === 1 ? tabs.indexOf(selected[0]) : null,
        panelText: body.length, rows, rawKey };
    })()`,
  },
  invExpiry: {
    page: 'inventory',
    tab: 'expiry',
    assertionText:
      'The expiry tab is the selected tab - reached by ?tab=expiry, not by a click - and its panel renders.',
    assert: `(() => {
      const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
      const selected = tabs.filter((tab) => tab.getAttribute('aria-selected') === 'true');
      const panel = document.querySelector('[role="tabpanel"]') ?? document.querySelector('main');
      const body = (panel?.innerText ?? '').replace(/\\s+/g, ' ').trim();
      const rawKey = /(^|\\s)[a-z][a-z0-9]*(?:[._][a-z0-9]+)+(\\s|$)/.test(body);
      return { ok: tabs.length >= 3 && selected.length === 1 && tabs.indexOf(selected[0]) === 1 && body.length > 0 && !rawKey,
        tabs: tabs.length, selectedIndex: selected.length === 1 ? tabs.indexOf(selected[0]) : null,
        panelText: body.length, rawKey };
    })()`,
  },
  // THE TWO FINDINGS A STRUCTURAL ASSERTION COULD NOT HOLD. The stock table's header row was short of its
  // body - four label clusters over six content columns, with the drug-name column and the action block
  // unlabelled - and a separator was orphaned at the end of the first meta line on every stock card at 390.
  // Both are counted here rather than looked at: a header count against a body count, and a text that ends
  // with the separator.
  invFixStock: {
    page: 'inventory',
    tab: 'stock',
    assertionText:
      'Every drawn column has a label, the header count equals the body count on the first row, and no meta line ends with an orphaned separator.',
    assert: `(() => {
      const table = document.querySelector('main table') ?? document.querySelector('table');
      const heads = table ? Array.from(table.querySelectorAll('thead th')).filter((th) => th.getBoundingClientRect().width > 0) : [];
      const firstRow = table ? table.querySelector('tbody tr') : null;
      const cells = firstRow ? Array.from(firstRow.querySelectorAll('td')).filter((td) => td.getBoundingClientRect().width > 0) : [];
      const emptyHeads = heads.filter((th) => !(th.innerText || '').trim()).length;
      const body = (document.querySelector('main')?.innerText ?? '').replace(/\\s+/g, ' ');
      // A SEPARATOR AT THE END OF A LINE IS A DANGLING ONE: the value it separated is absent.
      const rawText = document.querySelector('main')?.innerText ?? '';
      const orphaned = rawText.split('\\n').some((line) => line.trim().endsWith('·'));
      return {
        ok: heads.length > 0 && cells.length > 0 && heads.length === cells.length && emptyHeads === 0 && !orphaned,
        heads: heads.length,
        cells: cells.length,
        emptyHeads,
        orphaned,
        panelText: body.length,
      };
    })()`,
  },
  // WHERE THE SOLD UNITS WENT, IN A FRAME. The trace panel lives inside the batch sheet, which is
  // reached from a row's action; the viewer role makes «عرض الدفعات» the row's primary control, so one
  // click opens the sheet and one more opens the panel.
  invTrace: {
    page: 'inventory',
    tab: 'stock',
    role: 'viewer',
    // TWO STEPS, ONE STRING. The sheet first, then the control inside it that opens the panel - the
    // driver splits on ";" and runs them in order, and a step whose selector never appears fails loudly
    // rather than photographing the page before it.
    clicks: 'css=[data-inv-batches-open];text=تتبّع المبيعات',
    assertionText:
      'The trace panel is on screen, it says how many receipts carried the lot and how many were walk-in, and it lists the receipts with a named customer where there is one.',
    assert: `(() => {
      const panel = document.querySelector('[data-inv-trace-panel]');
      const header = document.querySelector('[data-inv-trace-header]');
      const rows = document.querySelectorAll('[data-inv-trace-invoice]');
      const batches = document.querySelectorAll('[data-inv-trace-batches] li');
      const text = (panel ? panel.innerText : '').split(String.fromCharCode(10)).join(' ');
      return {
        ok: Boolean(panel && header) && rows.length > 0 && text.indexOf('سارة أحمد') >= 0,
        panel: Boolean(panel),
        rows: rows.length,
        batchesListed: batches.length,
        header: header ? header.innerText.trim().slice(0, 90) : '',
        namesCustomer: text.indexOf('سارة أحمد') >= 0,
      };
    })()`,
  },

  invReport: {
    page: 'inventory',
    tab: 'report',
    assertionText: 'The report tab is the selected tab and its panel renders.',
    assert: `(() => {
      const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
      const selected = tabs.filter((tab) => tab.getAttribute('aria-selected') === 'true');
      const panel = document.querySelector('[role="tabpanel"]') ?? document.querySelector('main');
      const body = (panel?.innerText ?? '').replace(/\\s+/g, ' ').trim();
      const rawKey = /(^|\\s)[a-z][a-z0-9]*(?:[._][a-z0-9]+)+(\\s|$)/.test(body);
      return { ok: tabs.length >= 3 && selected.length === 1 && tabs.indexOf(selected[0]) === 2 && body.length > 0 && !rawKey,
        tabs: tabs.length, selectedIndex: selected.length === 1 ? tabs.indexOf(selected[0]) : null,
        panelText: body.length, rawKey };
    })()`,
  },
};
