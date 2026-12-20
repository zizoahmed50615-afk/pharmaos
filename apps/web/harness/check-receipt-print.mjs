// THE MONEY RULE, MEASURED ON THE SHEETS THAT ACTUALLY PRINT.
//
// Every money gate in this repository reads the source, a component, or a screen. A printed sheet is
// none of those: `.receipt-print` is `display: none` outside `@media print` (globals.css:631), so
// every rendered gate in the harness walked a page whose content was not in the document.
//
// What that cost, measured: the sale receipt page rendered NOTHING - its fixture was missing
// `ReceiptLine.unit_price`, so `formatAmount(undefined)` threw during render and the body carried
// zero text nodes - and the contrast gate walked it and reported "paper only, no screen state to
// measure", because its floor had been set to zero. A floor of zero is a pass the gate writes for
// itself. The same shape was waiting one page over: the credit note had no fixture at all (so the
// returns list was empty, and the modal its sheet lives in could never open) and the Z report had
// no harness page.
//
// So this gate asks one question of each printed sheet: does every money figure on it carry the
// sheet's currency, and does a figure of a thousand or more carry its thousands separator?
//
// WHAT IT PROVES, AND WHAT IT DOES NOT. It proves the RENDER applies the rule to the payload it is
// handed. It does not prove the server sends a formatted figure: the fixtures carry pre-grouped
// strings exactly as the API composes them, and `formatAmount` would regroup an ungrouped one, so a
// payload defect is invisible here. That half belongs to check:money, which reads the source and
// cannot see these sheets. Neither gate can see the other's half; a green result here is not a
// statement about the payload.
//
// Two refusals make it hard to fool:
//   - It does not name the currency. The token that repeats across the money rows IS the sheet's
//     currency, read off the page. Naming 'ج.م' here would pass a sheet that printed a different
//     symbol in every row, which is the defect the components' own comments describe (the subtotal
//     printing "م.ج" while the total printed "ج.م" on the same page).
//   - A sheet with no money figures on it is a refusal, not a pass.
//
// Usage: node harness/check-receipt-print.mjs [--sheets receipt,zreport]
import { spawn } from 'node:child_process';
import { assertFreshBundle } from './bundle-fresh.mjs';

assertFreshBundle();

const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome-stable';
const argv = process.argv.slice(2);
const only = argv.includes('--sheets') ? argv[argv.indexOf('--sheets') + 1].split(',') : null;

/**
 * THE SHEETS. Each is a page the harness can render, the sheet it prints, and - where the sheet is
 * inside something a person has to open - the control that opens it.
 */
const SHEETS = [
  { name: 'sale-receipt', page: 'receipt', sheet: '.receipt-print' },
  { name: 'z-report', page: 'zreport', sheet: '.till-z-print' },
  {
    name: 'credit-note',
    page: 'returns',
    sheet: '.receipt-print',
    // TWO THINGS STAND BETWEEN THE GATE AND THIS SHEET, AND BOTH ARE STATED RATHER THAN WORKED AROUND.
    // The list of returns lives behind the «سجل المرتجعات» tab - the page opens on «إنشاء مرتجع», and
    // measured: with the page as it opens, no request to /api/v1/returns is made at all, so there is
    // no row and nothing to open. And the row's «عرض» control carries no data hook, so this clicks
    // the row's own button positionally. Both are the kind of thing that makes a printed page
    // unreachable from the harness; a hook on the row control would let this be a selector instead of
    // a position, and that change belongs to the returns lane.
    clicks: [{ text: 'سجل المرتجعات' }, 'tbody tr:first-child td:last-child button'],
  },
].filter((s) => !only || only.includes(s.name) || only.includes(s.page));

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/**
 * WHAT IS ON THE PAPER. Every text node inside the printed sheet, and for each money run in it the
 * row it sits in, so "this figure has no currency" can name the row rather than the whole page.
 *
 * A money run is `digits[.dd]` with optional grouping, found INSIDE a text node rather than
 * requiring the node to be one: the quantity x unit-price line renders "12 × 250.00" as a single
 * text node, and that price is money on the paper.
 */
const sheetExpr = (selector) => `(() => {
  const sheet = document.querySelector(${JSON.stringify(selector)});
  if (!sheet) return JSON.stringify({ sheet: false, print: matchMedia('print').matches });
  const display = getComputedStyle(sheet).display;
  const money = [];
  const walker = document.createTreeWalker(sheet, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const text = (node.textContent || '').trim();
    if (!text) continue;
    const el = node.parentElement;
    const row = el.closest('tr') || el.parentElement;
    const rowText = row ? (row.textContent || '').replace(/\\s+/g, ' ').trim() : text;
    const runs = text.match(/\\d[\\d,]*\\.\\d{2}/g) || [];
    for (const run of runs) {
      money.push({
        figure: run,
        value: Number(run.replace(/,/g, '')),
        row: rowText.slice(0, 60),
        // Every non-numeric token in the row, so the sheet's currency can be read off the page
        // instead of being named here. A dot or a bare punctuation mark is not a currency: it is
        // what is left when the digits come out of "42.00", so a token has to carry a letter.
        tokens: (rowText.match(/[^\\d\\s,×−-]+/g) || []).filter(
          (t) => t.length <= 5 && /[^\\s.]/.test(t),
        ),
      });
    }
  }
  return JSON.stringify({
    sheet: true,
    print: matchMedia('print').matches,
    display,
    text: (sheet.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 200),
    nodes: (sheet.textContent || '').trim().length,
    money,
  });
})()`;

async function openSheet(sheet) {
  const PORT = 9510 + Math.floor(Math.random() * 40);
  const chrome = spawn(
    CHROME,
    [
      '--headless=new',
      '--no-sandbox',
      '--disable-gpu',
      '--disable-dev-shm-usage',
      `--remote-debugging-port=${PORT}`,
      '--window-size=1440,900',
      `file:///tmp/harness/dist/page.html?theme=light&page=${sheet.page}`,
    ],
    { stdio: 'ignore' },
  );

  let ws;
  let id = 0;
  const pending = new Map();
  const send = (method, params = {}) =>
    new Promise((resolve) => {
      const mine = ++id;
      pending.set(mine, resolve);
      ws.send(JSON.stringify({ id: mine, method, params }));
    });

  for (let i = 0; i < 60; i += 1) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const target = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
      if (target) {
        ws = new WebSocket(target.webSocketDebuggerUrl);
        break;
      }
    } catch {
      // chrome is not listening yet
    }
    await sleep(250);
  }
  if (!ws) {
    chrome.kill();
    return { error: 'no chrome target' };
  }
  await new Promise((r) => ws.addEventListener('open', r));
  ws.addEventListener('message', (event) => {
    const message = JSON.parse(event.data);
    if (message.id && pending.has(message.id)) {
      pending.get(message.id)(message.result);
      pending.delete(message.id);
    }
  });
  await send('Runtime.enable');
  // THE MEDIA IS THE POINT. Without this the sheet is display:none and the gate measures the screen
  // the sheet is not on.
  await send('Emulation.setEmulatedMedia', { media: 'print' });
  await sleep(1500);

  // A CLICK IS A SEQUENCE, NOT A SELECTOR. The credit note needs a tab opened before its row exists,
  // and a state is a sequence of steps a person takes, not one lucky element.
  for (const step of sheet.clicks ?? []) {
    const expr =
      typeof step === 'string'
        ? `(() => { const el = document.querySelector(${JSON.stringify(step)}); if (el) el.click(); return !!el; })()`
        : `(() => {
            const want = ${JSON.stringify(step.text)};
            const el = [...document.querySelectorAll('button, [role=tab], a')].find((n) => (n.textContent || '').trim().includes(want));
            if (el) el.click();
            return !!el;
          })()`;
    const done = await send('Runtime.evaluate', { expression: expr, returnByValue: true });
    if (done?.result?.value !== true) {
      console.log(
        `receipt-print/${sheet.name}: could not perform a step (${JSON.stringify(step)}) - the sheet cannot be reached this way`,
      );
    }
    await sleep(900);
  }

  // WAIT FOR THE SHEET, DO NOT HOPE FOR IT. A fixed settle makes a row flaky, and a flaky row
  // teaches people to re-run until green.
  let present = false;
  for (let i = 0; i < 40 && !present; i += 1) {
    const seen = await send('Runtime.evaluate', {
      expression: `!!document.querySelector(${JSON.stringify(sheet.sheet)})`,
      returnByValue: true,
    });
    present = seen?.result?.value === true;
    if (!present) await sleep(100);
  }

  const raw = await send('Runtime.evaluate', {
    expression: sheetExpr(sheet.sheet),
    returnByValue: true,
  });
  chrome.kill();
  try {
    return JSON.parse(raw.result.value);
  } catch {
    return { error: 'the probe returned nothing' };
  }
}

let failures = 0;
let totalFigures = 0;

for (const sheet of SHEETS) {
  const label = `receipt-print/${sheet.name}`;
  const data = await openSheet(sheet);

  if (data.error) {
    console.log(`${label}: ${data.error} - no verdict`);
    failures += 1;
    continue;
  }
  if (data.print !== true) {
    console.log(
      `${label}: print media was NOT applied (matchMedia('print') is false) - this measured the screen`,
    );
    failures += 1;
    continue;
  }
  if (!data.sheet) {
    console.log(
      `${label}: ${sheet.sheet} is not in the document - the sheet did not render (a render error or an unopened container leaves nothing to measure)`,
    );
    failures += 1;
    continue;
  }
  if (data.display === 'none') {
    console.log(
      `${label}: ${sheet.sheet} is display:none under print media - the sheet is not on the page`,
    );
    failures += 1;
    continue;
  }
  // A ZERO-ROW BASELINE IS NOT A PASS.
  if (data.money.length === 0) {
    console.log(
      `${label}: 0 money figures on the sheet - refusing to pass a printed document with no numbers on it`,
    );
    failures += 1;
    continue;
  }

  // THE SHEET'S OWN CURRENCY, read off the page: the token in the most money rows. Counted per ROW,
  // not per figure, so a row with two figures does not weigh twice in the vote.
  const rowsWithMoney = new Set(data.money.map((m) => m.row)).size;
  const counts = new Map();
  for (const row of new Set(data.money.map((m) => m.row))) {
    const tokens = new Set(data.money.filter((m) => m.row === row).flatMap((m) => m.tokens));
    for (const t of tokens) counts.set(t, (counts.get(t) ?? 0) + 1);
  }
  const [currency, currencyCount] = [...counts.entries()].sort((a, b) => b[1] - a[1])[0] ?? [];

  totalFigures += data.money.length;
  console.log(
    `${label} [print media]: ${data.money.length} money figures in ${rowsWithMoney} rows, ${data.nodes} characters on the sheet, currency token "${currency}" in ${currencyCount} of ${rowsWithMoney} rows`,
  );

  const before = failures;
  for (const m of data.money) {
    const hasCurrency = currency ? m.tokens.includes(currency) : false;
    const needsGrouping = Math.abs(m.value) >= 1000;
    const groupingOk = needsGrouping ? m.figure.includes(',') : true;
    const ok = hasCurrency && groupingOk;
    if (!ok) {
      console.log(
        `  ✖ ${m.figure} ${hasCurrency ? '' : 'no currency token; '}${groupingOk ? '' : 'a thousands figure with no separator; '}row: ${m.row}`,
      );
      failures += 1;
    }
  }
  if (currency && currencyCount < Math.ceil(rowsWithMoney / 2)) {
    failures += 1;
    console.log(
      `  ✖ no currency token appears in more than half the money rows (best: "${currency}" in ${currencyCount} of ${rowsWithMoney})`,
    );
  }
  if (failures === before)
    console.log(
      `  every figure carries "${currency}", and every figure of a thousand or more is grouped`,
    );
}

console.log(
  `\nreceipt-print: ${SHEETS.length} sheets, ${totalFigures} money figures measured under print media, ${failures} failure(s)`,
);
process.exit(failures > 0 ? 1 : 0);
