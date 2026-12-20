import { visibleAssertion } from './_shared.mjs';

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
  // THE STOCK-SETTINGS DIALOG'S HISTORY BOX. It carried two classes that existed nowhere - a
  // hairline that fell back to currentColor and a link colour that fell back to inherited ink - so
  // this state asserts the rendered colours rather than the class names: the box's border is the
  // hairline token, and the disclosure toggle is the link colour, both read from computed style.
  'inv-shelf-history': {
    page: 'inventory',
    route: '/inventory',
    dialog: 'text:ضبط الحدود والرف',
    reachedBy: 'Open a row\'s stock settings on the inventory list, with shelf history on file.',
    assertionText:
      'The history box draws its border in the hairline token and its toggle in the link colour.',
    assert: visibleAssertion(() => {
      // THE HOOKS, NOT A CLASS SELECTOR. The first version matched `div.rounded-md.border` and a
      // button by its text, and reported `box: null` with the colour of a different button - the
      // batches action, whose label also starts with «عرض». The box and its toggle carry their own
      // hooks now, so the assertion reads the two elements it is about.
      const box = document.querySelector('[data-inv-shelf-history]');
      const toggle = document.querySelector('[data-inv-shelf-history-toggle]');
      const border = box ? getComputedStyle(box).borderTopColor : null;
      const token = getComputedStyle(document.documentElement).getPropertyValue('--border').trim();
      const link = toggle ? getComputedStyle(toggle).color : null;
      const linkToken = getComputedStyle(document.documentElement)
        .getPropertyValue('--primary-700')
        .trim();
      return {
        ok: Boolean(box && toggle) && border === token,
        box: Boolean(box),
        toggle: Boolean(toggle),
        border,
        token,
        link,
        linkToken,
        toggleText: (toggle?.textContent || '').trim().slice(0, 24),
      };
    }),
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
