// Raw-key gate: no i18n key may be visible on any rendered page.
//
// The product renders the key itself when t() has no entry for it, and that is what an
// out-of-domain enum value produces: a fixture carrying method 'wallet' where the domain has
// cash, card, store_credit, credit or mixed rendered "reports.method_wallet" in the reports
// table, and the frame read as a product defect the product did not have. This gate found that
// one, in evidence that had already been delivered.
//
// The rule is a shape, not a guess: a key-shaped token is lowercase segments joined by dots,
// with no spaces and at least one dot. That shape is rare enough in real copy to be worth
// flagging and specific enough not to fire on a price, a date or a filename.
//
// It sweeps every page the harness can render at both widths and prints one row each. A row
// with nothing visible prints NOT MEASURED rather than a zero. `--plant` injects a known raw key
// and the gate must report it, exiting 2 rather than passing if it does not.
//
// Usage: node harness/check-raw-keys.mjs [--widths 1440,390] [--pages home,pos,...] [--plant]
import { spawn } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';

import { ledger } from './not-measured.mjs';
import { emulateForPage } from './print-only.mjs';
import { attachFetch } from './net.mjs';

const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
// A GATE THAT CANNOT SEE WHAT IT JUDGES ABSTAINS, IT DOES NOT THROW. This threw at import, so the
// only thing the CI log held was Node's version banner and the row read as a crash - on 22 Dec it
// was one of three gates whose population sentence never appeared, and the cause was that the
// bundle is rendered in a later step. Exit 78 is the code gate.mjs reads as COULD-NOT-RUN: counted
// in the not-measured column, never as a pass.
if (!existsSync(`${OUT}/page.html`)) {
  console.error(
    `NOT MEASURED  raw keys: no harness bundle at ${OUT}/page.html. Nothing was measured, so this is not a pass - run render.mjs first.`,
  );
  process.exit(78);
}

const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = argv.indexOf(flag);
  return at === -1 ? fallback : argv[at + 1];
};
const WIDTHS = value('--widths', '1440,390').split(',').map(Number);
// THE POPULATION IS A HAND-WRITTEN LIST, AND THAT IS THE DEFECT IT HAS NOW HAD TWICE. The roles page was not
// on it, so `perm.inventory.opening_approve` printed raw in both languages on the screen where a manager
// grants it and no sweep ever looked. Then the audit log was not on it either, and the screen whose details
// block is read by an inspector printed a stored metadata key in the label position with nothing measuring it.
// Adding a row fixes tonight. Enumerating from the ROUTE TABLE is the real fix, and the browserless
// cross-check (check:permission-strings) is the one that catches this class without a browser.
//
// HOW A PAGE GETS ON THIS LIST, so the next one is not missed the same way:
//   1. it is a key of `const PAGES` in `harness/entry.tsx` - the harness's own registry, not a second list;
//   2. its route renders text a person reads (a print surface is excluded per width, with a reason, in
//      EXCLUSIONS below - the receipt is the only one);
//   3. it is added HERE, in the same commit that adds the page, because nothing else can see the omission.
// The list is still hand-written, so every run now prints the registry pages this list does not sweep, and a
// page that appears in that line is a screen no raw key has ever been checked on. That line is a gap in the
// population, not a pass: it is printed with the count so a reader sees the denominator move.
//
// WHAT A SWEPT PAGE STILL DOES NOT COVER, EVEN WHEN IT IS ON THE LIST: this sweep renders each page in its
// DEFAULT state, so a fact behind a disclosure is not in the document and cannot be read here. The audit log
// is the case that taught it - the row was clean and the expanded details block printed a stored metadata key
// in a label position - so the block is measured by the state that opens it (states/audit.mjs, A8details),
// which sweeps the block's own text and the sheet with the block open. A page on this list is a page whose
// default view has been swept, and that is a narrower sentence than "this page is clean".
const PAGES = value(
  '--pages',
  'home,pos,catalog,settings,roles,audit,design,cashier,returns,inventory,reports,receipt,exchange,finance,tills,receivables,setup',
).split(',');

// The harness's own page registry, read from entry.tsx exactly as check-state-pages.mjs reads it. This is not
// a second population to sweep - it is the denominator the list above is checked against.
const REGISTRY = (() => {
  try {
    const entry = readFileSync(new URL('./entry.tsx', import.meta.url), 'utf8');
    const block = entry.match(/const PAGES[\s\S]{0,160}?= \{([\s\S]*?)\n ?\};/);
    if (!block) return null;
    return [...block[1].matchAll(/^\s{2}([A-Za-z][A-Za-z0-9]*):/gm)].map((m) => m[1]);
  } catch {
    return null;
  }
})();
const PLANT_PAGE = value('--plant-page', 'reports');
const plant = argv.includes('--plant');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PORT = 9700 + Math.floor(Math.random() * 60);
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

// A NAMESPACE KEY HAS CHILDREN, AND THAT IS THE WHOLE TEST. The roles page printed `inventory`, `sales` and
// `settings` where its headings belong: a top-level key with entries under it and none of its own, so t()
// handed back the namespace and it rendered as a word. Matching "a Latin word" would fire on every English
// product name on an Arabic screen; matching a key that has children and no leaf of its own fires on exactly
// this defect, because the set is closed - twenty-odd namespaces, and a product would have to be named one of
// them to be a false positive.
const DICTIONARY = readFileSync(new URL('../src/lib/i18n.ts', import.meta.url), 'utf8');
const dictionaryKeys = [
  ...DICTIONARY.matchAll(/'([a-z][a-zA-Z0-9_]*(?:\.[a-z][a-zA-Z0-9_]*)+)'\s*:/g),
].map((m) => m[1]);
const leafKeys = new Set(dictionaryKeys);
const NAMESPACES = [
  ...new Set(
    dictionaryKeys.map((key) => key.split('.')[0]).filter((namespace) => !leafKeys.has(namespace)),
  ),
].sort();
if (NAMESPACES.length === 0) {
  throw new Error(
    'raw-keys: read no namespace from the dictionary - a closed set of nothing would pass every page',
  );
}

const PROBE = `(() => {
  const NAMESPACES = new Set(${JSON.stringify(NAMESPACES)});
  // A raw i18n key on screen looks like "finance.method_bank": lowercase segments joined by
  // dots, no spaces. The product renders the key when t() has no entry for it, which is what an
  // out-of-domain enum value produces - so a frame containing one proves less than it claims.
  // A DOTTED KEY IS ONE SHAPE; A BARE snake_case TOKEN IS THE OTHER. The dotted shape was the only one
  // matched, so 'opening_approve' or 'card_payment' rendered alone in a cell - a key fragment with its
  // namespace cut off, which is what a truncated label produces - read as clean. The two shapes have the
  // same cause and the same fix, so they are one rule: lowercase segments joined by dots or underscores.
  const KEY = /^[a-z][a-zA-Z0-9]*(\\.[a-z][a-zA-Z0-9_]*)+$/;
  const SNAKE = /^[a-z][a-z0-9]*(_[a-z0-9]+)+$/;
  const hits = [];
  let scanned = 0;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent || '').trim();
    if (!text) continue;
    const parent = node.parentElement;
    // A <code> ELEMENT IS THE PRODUCT SAYING "THIS IS A LITERAL". The roles page prints each permission code
    // - sales.create, inventory.add - inside <code dir="ltr"> beside its label so a support conversation is
    // possible. Those dot-joined tokens are the content, not a missing translation, and a rule that flags them
    // is a rule that fails on correct work - which costs as much trust as one that passes broken work. The skip
    // is about the ELEMENT, not a list of values someone maintains: any product code rendered without <code>
    // gets a data-i18n-code marker instead.
    if (!parent || parent.closest('svg, script, style, [aria-hidden="true"], code, [data-i18n-code]')) continue;
    const style = getComputedStyle(parent);
    if (style.visibility === 'hidden' || style.display === 'none' || style.opacity === '0') continue;
    scanned += 1;
    for (const token of text.split(/\\s+/)) {
      if (KEY.test(token) || SNAKE.test(token)) hits.push({ token, where: parent.tagName.toLowerCase(), kind: 'key' });
      // A NAMESPACE IS A LEAK WHEN IT IS THE WHOLE TEXT, NOT WHEN IT IS A WORD INSIDE IT. The catalog renders a
      // real pack size as part of the trade name - "Panadol Extra 24 tabs", "Augmentin 1 g 14 tabs" - and "tabs"
      // is also a namespace name, so splitting the node into words and testing each one flagged sixteen correct
      // rows as raw keys. A namespace rendered alone is still exactly the defect this rule is for (a key fragment
      // with its leaf cut off), so the test is whole-node equality rather than membership in a word list.
      else if (NAMESPACES.has(token) && text === token)
        hits.push({ token, where: parent.tagName.toLowerCase(), kind: 'namespace' });
    }
  }
  return JSON.stringify({ scanned, hits });
})()`;

const PLANT = `(() => {
  const p = document.createElement('p');
  p.setAttribute('data-rawkey-plant', '');
  p.textContent = 'finance.method_bank';
  document.body.appendChild(p);
  return 'planted';
})()`;

const openPage = async (page, width) => {
  const height = width < 500 ? 844 : 1000;
  await send('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: 1,
    mobile: width < 500,
  });
  const url = `file://${OUT}/page.html?theme=light&page=${page}${page === 'pos' ? '&cart=1' : ''}`;
  await emulateForPage(send, page);
  await send('Page.navigate', { url });
  await sleep(1600);
  if (plant && page === PLANT_PAGE) {
    await send('Runtime.evaluate', { expression: PLANT, returnByValue: true });
    await sleep(300);
  }
  const result = await send('Runtime.evaluate', { expression: PROBE, returnByValue: true });
  return JSON.parse(result.result.value);
};

if (plant) {
  const data = await openPage(PLANT_PAGE, WIDTHS[0]);
  chrome.kill();
  const caught = data.hits.some((h) => h.token === 'finance.method_bank');
  console.log(
    `${PLANT_PAGE} at ${WIDTHS[0]}px: plant injected, ${data.hits.length} key-shaped tokens visible`,
  );
  if (caught) {
    console.log(
      'PLANT CAUGHT: a raw i18n key rendered on screen is reported, so the check can fail',
    );
    process.exit(1);
  }
  console.log('PLANT NOT CAUGHT - the check cannot be proved, so it does not pass');
  process.exit(2);
}

let rows = 0;
let scanned = 0;
// A row that measured nothing refuses the gate; a row may be excluded only by a declaration here.
const EXCLUSIONS = new Map([
  // THE RECEIPT IS A PRINT SURFACE, and the same fact is declared in the bidi gate for the same reason: on
  // screen its content is display:none, so there are no visible text nodes to scan at a screen width. It is
  // measured where it is read - the printed frame in the capture harness. Declared per width because that is
  // this gate's unit; the bidi gate declares it per state because that is its unit.
  [
    'receipt:1440',
    'the receipt is a print surface: on screen its content is display:none, so there is no visible text at a screen width. Measured where it is read - the printed frame in the capture harness',
  ],
  [
    'receipt:390',
    'the receipt is a print surface: on screen its content is display:none, so there is no visible text at a screen width. Measured where it is read - the printed frame in the capture harness',
  ],
]);
const unmeasured = ledger(EXCLUSIONS, 'page-width');
let notMeasured = 0;
let excludedRows = 0;
const all = [];
for (const width of WIDTHS) {
  for (const page of PAGES) {
    const data = await openPage(page, width);
    rows += 1;
    scanned += data.scanned;
    if (data.scanned === 0) {
      if (unmeasured.excluded(`${page}:${width}`)) excludedRows += 1;
      else notMeasured += 1;
      console.log(`${page} at ${width}px: NOT MEASURED - no visible text nodes`);
      continue;
    }
    if (data.hits.length === 0) {
      console.log(`${page} at ${width}px: ${data.scanned} text nodes, 0 key-shaped tokens`);
      continue;
    }
    console.log(
      `${page} at ${width}px: ${data.scanned} text nodes, ${data.hits.length} key-shaped tokens`,
    );
    for (const h of data.hits.slice(0, 10)) console.log(`  \u2716 "${h.token}" in ${h.where}`);
    for (const h of data.hits) all.push({ page, width, ...h });
  }
}
chrome.kill();
console.log(
  `${rows} page-width rows, ${scanned} text nodes scanned, ${notMeasured} not measured, ${excludedRows} excluded, ${all.length} key-shaped tokens`,
);
// THE DENOMINATOR, SAID OUT LOUD. A list that is missing a page reports zero on that page by not asking.
if (REGISTRY === null) {
  console.log(
    '  registry: unreadable - the list above cannot be checked against the harness pages',
  );
} else {
  const unswept = REGISTRY.filter((page) => !PAGES.includes(page));
  console.log(
    `  registry: ${REGISTRY.length} harness pages, ${PAGES.length} swept here, ${unswept.length} not on the list${
      unswept.length ? `: ${unswept.join(', ')}` : ''
    }`,
  );
  if (unswept.length) {
    console.log(
      '  a page not on the list is a screen no raw key has been checked on - it is not a clean row',
    );
  }
}
unmeasured.print();
if (notMeasured > 0)
  console.log(
    '  a not-measured row refuses the gate: it says the gate had nothing to look at on that screen',
  );
process.exit(all.length > 0 || notMeasured > 0 ? 1 : 0);
