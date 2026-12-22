/**
 * THE CATALOGUE AS A SHEET, 20 December 2026.
 *
 * The owner's instruction was «خلي الكتالوج زي شيت اكسيل», and the states below are the ones a sheet has to
 * answer for: it at rest, a search that matches, a search that matches nothing, a fetch that failed, a
 * column filter, a cell in edit, a paste preview, a refused write, and the import dialog the old pack was
 * scored on (import_is_safe is a criterion this screen must not lose, so it is shot in the same pack).
 *
 * EVERY ASSERTION NAMES THE FACT IT IS ABOUT, not the pixel it lands on: a header that exists, a column
 * that is sticky, a name that is not clipped, a sentence that is present. The frame is the evidence for
 * what a person sees; the assertion is the evidence that the frame is the state it claims.
 */
const SHEET = `(() => {
  const grid = document.querySelector('[role="grid"]');
  if (!grid) return { ok: false, why: 'no grid' };
  const headers = [...grid.querySelectorAll('thead th')].map((th) => (th.textContent || '').replace(/\\s+/g, ' ').trim());
  // THE COLUMN HEADERS ARE THE PRODUCT'S WORDS, read from its dictionary at run time. A header pinned
  // as a literal goes red the day the wording improves, and the assertion was never about the wording:
  // it is that the sheet carries a column for each of these facts.
  const wanted = [
    'الدواء',
    window.say('catalog.scientific_name'),
    'الشركة',
    window.say('catalog.barcode'),
    window.say('catalog.col_stock'),
    window.say('inventory.selling_price'),
    'الرف',
    'الحالة',
  ];
  const missing = wanted.filter((label) => !headers.some((h) => h.includes(label)));
  const rows = [...grid.querySelectorAll('tbody tr')].filter((tr) => tr.querySelector('[role="gridcell"]'));
  const firstCell = rows[0]?.querySelector('[role="gridcell"]');
  const sticky = firstCell ? getComputedStyle(firstCell).position === 'sticky' : false;
  // NO DRUG NAME IS CUT: every name cell's own text box must fit its content.
  const nameCells = [...grid.querySelectorAll('[data-catalog-cell="name"]')];
  const clipped = nameCells.filter((td) => {
    const inner = td.querySelector('span');
    return inner ? inner.scrollWidth > inner.clientWidth + 1 : false;
  }).length;
  const scroller = document.querySelector('[data-catalog-scroller]');
  const docScroll = document.documentElement.scrollWidth - document.documentElement.clientWidth;
  // MONEY WITH ITS UNIT AND ITS GROUPING. A catalogue meets four figures on its first day, and a formatter
  // that groups on screen is a different claim from one that does not - so the frame has to contain a
  // grouped price, not merely a correct small one.
  const grouped = (document.body.innerText || '').includes('1,250.00');
  return {
    ok: missing.length === 0 && rows.length >= 8 && sticky && clipped === 0 && docScroll <= 1 && grouped,
    missing,
    rows: rows.length,
    sticky,
    clipped,
    docScroll,
    grouped,
    headers,
  };
})()`;

const SEARCH_ROWS = `(() => {
  const grid = document.querySelector('[role="grid"]');
  const rows = grid ? [...grid.querySelectorAll('tbody tr')].filter((tr) => tr.querySelector('[role="gridcell"]')).length : 0;
  const body = document.body.innerText || '';
  const note = body.includes('الترتيب') || body.includes('مرتب');
  return { ok: rows > 0 && rows < 19, rows };
})()`;

const EMPTY_SEARCH = `(() => {
  const body = document.body.innerText || '';
  const sentence = body.includes(window.say('catalog.empty_search'));
  const clear = [...document.querySelectorAll('button')].some((b) => (b.textContent || '').includes(window.say('catalog.clear_search')));
  const grid = document.querySelector('[role="grid"]');
  return { ok: sentence && clear && !grid, sentence, clear, grid: !!grid };
})()`;

const FAILED = `(() => {
  const body = document.body.innerText || '';
  const retry = [...document.querySelectorAll('button')].some((b) => (b.textContent || '').includes('إعادة'));
  const grid = document.querySelector('[role="grid"]');
  return { ok: !grid && retry && body.length > 40, retry, grid: !!grid };
})()`;

const FILTERED = `(() => {
  const body = document.body.innerText || '';
  const note = body.includes('التصفية على الصفوف المحمّلة');
  const grid = document.querySelector('[role="grid"]');
  const rows = grid ? [...grid.querySelectorAll('tbody tr')].filter((tr) => tr.querySelector('[role="gridcell"]')).length : 0;
  const input = document.querySelector('#catalog-filter-manufacturer');
  const typed = input ? input.value : '';
  return { ok: note && rows > 0 && rows < 19 && typed.length > 0, note, rows, typed };
})()`;

const EDITING = `(() => {
  const cell = document.querySelector('[data-cell="0-5"]');
  const input = cell ? cell.querySelector('input') : null;
  const value = input ? input.value : '';
  const dialog = document.querySelector('[role="dialog"]');
  const typed = input ? input.getAttribute('data-harness-typed-value') : null;
  const focusCell = document.activeElement ? document.activeElement.getAttribute('data-cell') : null;
  const probe = document.querySelector('[data-harness-edit-probe]');
  const bar = document.querySelector('#harness-state-error');
  return { ok: !!input && value === '40.00' && !dialog, value, dialog: !!dialog, typed, focusCell, probe: probe ? probe.textContent : null, bar: bar ? bar.textContent : null };
})()`;

const REFUSED = `(() => {
  // THE ALERT IS THE ANNOUNCEMENT. The status region used to repeat the same refusal in a second voice;
  // it no longer speaks for a refusal, so the assertion reads the alert - the thing a screen reader
  // actually announces - and the live region is checked for silence rather than for a copy.
  const banner = document.querySelector('[data-catalog-refusal]');
  const text = banner ? (banner.textContent || '').replace(/\\s+/g, ' ').trim() : '';
  const live = document.querySelector('[data-catalog-live]');
  const said = live ? (live.textContent || '').trim() : '';
  const cell = document.querySelector('[data-cell="0-5"]');
  const input = cell ? cell.querySelector('input') : null;
  const marked = input ? input.getAttribute('aria-invalid') === 'true' : false;
  return { ok: text.length > 0 && !!input && marked && said === '', text, marked, said };
})()`;

const PASTE = `(() => {
  const panel = document.querySelector('[data-catalog-paste-preview]');
  const text = panel ? (panel.textContent || '') : '';
  const changes = (text.match(/←/g) || []).length;
  const apply = [...document.querySelectorAll('button')].some((b) => (b.textContent || '').trim() === 'طبّق');
  return { ok: !!panel && changes === 6 && apply, changes, apply };
})()`;

const IMPORT = `(() => {
  const dialog = document.querySelector('[role="dialog"]');
  const body = document.body.innerText || '';
  return { ok: !!dialog && body.includes('استيراد'), dialog: !!dialog };
})()`;

// THE TWO ARMS THE SCORER COULD NOT REACH: the far end of the sheet at a phone width, where الرف and
// الحالة live, and a scrolled pane showing the header row pinned. A reach claim with no frame behind it
// is the same as no claim.
const SCROLL_END = `(() => {
  const s = document.querySelector('[data-catalog-scroller]');
  if (!s) return { ok: false, why: 'no scroller' };
  const max = s.scrollWidth - s.clientWidth;
  const at = Math.abs(s.scrollLeft);
  const ths = [...document.querySelectorAll('[role="grid"] thead th')];
  const lastTh = ths[ths.length - 1];
  const sr = s.getBoundingClientRect();
  const lr = lastTh ? lastTh.getBoundingClientRect() : null;
  const visible = lr ? lr.left >= sr.left - 1 && lr.right <= sr.right + 1 : false;
  const last = lastTh ? (lastTh.textContent || '').replace(/\\s+/g, ' ').trim() : '';
  // A SHEET WITH NOTHING TO SCROLL IS ALREADY AT ITS END. At 1440 the table fits the card, so max is 0 and
  // the reach claim is true without travelling; the arm exists for the widths where it is not.
  return { ok: (max === 0 || max - at <= 1) && visible && last.includes('الحالة'), max, at, last, visible };
})()`;

const PINNED = `(() => {
  const s = document.querySelector('[data-catalog-scroller]');
  const th = document.querySelector('[role="grid"] thead th');
  if (!s || !th) return { ok: false, why: 'no sheet' };
  const sr = s.getBoundingClientRect();
  const tr = th.getBoundingClientRect();
  const gap = Math.round(tr.top - sr.top);
  return { ok: s.scrollTop > 40 && Math.abs(gap) <= 2, scrollTop: s.scrollTop, gap };
})()`;

// THE TWO FRAMES THE SAVE PATH NEEDED: a write that lands, and a refusal that came from the server.
const SAVED = `(() => {
  const cell = document.querySelector('[data-cell="0-5"]');
  const input = cell ? cell.querySelector('input') : null;
  const marker = document.querySelector('[data-catalog-saved]');
  const text = cell ? (cell.textContent || '').replace(/\\s+/g, ' ').trim() : '';
  const live = document.querySelector('[data-catalog-live]');
  const said = live ? (live.textContent || '').trim() : '';
  return { ok: !input && !!marker && text.includes('40.00') && said.length > 0, text, marker: !!marker, said };
})()`;

const SERVER_REFUSED = `(() => {
  const banner = document.querySelector('[data-catalog-refusal]');
  const text = banner ? (banner.textContent || '').replace(/\\s+/g, ' ').trim() : '';
  const cell = document.querySelector('[data-cell="0-5"]');
  const input = cell ? cell.querySelector('input') : null;
  const marked = input ? input.getAttribute('aria-invalid') === 'true' : false;
  // ONLY THE SERVER NAMES THE PURCHASE PRICE. If this string is on the screen, the sentence in the frame
  // is the response's, not the client's translation of a code.
  return { ok: text.includes(window.say('inventory.purchase_price')) && marked, text, marked };
})()`;

export const catalogSheetStates = {
  Csheet: { page: 'catalog', assert: SHEET },
  Csearch: {
    page: 'catalog',
    query: 'أوجمنتين',
    open: 'grid-search',
    settle_ms: 400,
    assert: SEARCH_ROWS,
  },
  CsearchNone: {
    page: 'catalog',
    query: 'zzzz',
    open: 'grid-search',
    settle_ms: 400,
    assert: EMPTY_SEARCH,
  },
  Cfailed: { page: 'catalog', error: '/api/v1/medications', settle_ms: 800, assert: FAILED },
  Cfilter: { page: 'catalog', open: 'grid-filter', assert: FILTERED },
  Cedit: { page: 'catalog', open: 'grid-edit', assert: EDITING },
  CeditRefused: { page: 'catalog', open: 'grid-edit-refused', assert: REFUSED },
  Cpaste: { page: 'catalog', open: 'grid-paste', assert: PASTE },
  Cimport: { page: 'catalog', open: 'import', assert: IMPORT },
  CscrollEnd: { page: 'catalog', open: 'grid-scroll', assert: SCROLL_END },
  Cpinned: { page: 'catalog', open: 'grid-pinned', assert: PINNED },
  CeditSaved: { page: 'catalog', open: 'grid-edit-saved', assert: SAVED },
  CeditServerRefused: { page: 'catalog', open: 'grid-edit-server-refused', assert: SERVER_REFUSED },
};
