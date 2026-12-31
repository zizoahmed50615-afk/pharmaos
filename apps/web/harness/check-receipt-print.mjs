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
// statement about the payload. The fourth sheet that prints through `.receipt-print` - the
// prescription sheet - is also outside this population, and for a stated reason: it prints a
// QUANTITY through `formatAmount` ("a count is not an amount", prescription-print-sheet.tsx:28),
// so on that sheet a figure with two decimals is a count and not money. Adding it needs the
// quantity-versus-money distinction decided first, not a row in the SHEETS list.
//
// THE FORM IS DECIDED, AND THIS IS WHERE IT IS HELD. The unit on an Egyptian receipt is the symbol
// «ج.م» - what the API composes (services/receipt_service.py:121, formatted in printing/escpos.py:383)
// and what a customer reads. This gate used to name no unit at all: it read the token that repeated
// across the money rows off the page, so a sheet that printed the wire code in every row passed.
// It now requires, on every row that carries money: at least one unit token, exactly ONE distinct
// unit token, and that token is «ج.م». A sheet printing the code, a transposed symbol, or two
// different units on one row fails, and the failure names the row.
//
// WHY A SECOND OCCURRENCE OF THE SAME TOKEN IS ALLOWED. Measured on the sale receipt: a line row
// carries two amounts (the unit price beside the quantity, and the line total in its own column) and
// the symbol beside each, so `ج.م` appears twice in one row by design. A second occurrence of the
// same token is not a second unit; forbidding it would be a redesign of the sheet, which is the
// receipt lane's call and not a rule this gate can impose.
//
// A WRONG-DECIMAL FIGURE IS MONEY AND MUST FAIL. The matcher used to be `\d[\d,]*\.\d{2}`, so
// `250.0`, `250.000` and `1,250` did not match at all and escaped as "not a figure" - the defect
// class the gate exists for, silently outside its population. A figure is money when it carries a
// separator: a dot with any number of decimals, a grouped integer, or a comma decimal. It passes
// only with exactly two decimals, well-formed thousands grouping, and a separator on any figure of
// a thousand or more.
//
// THE BOUNDARY THIS GATE STILL CANNOT SEE, named rather than left to be discovered: a bare integer
// (`250`) is NOT treated as money, because on the same receipt a strength («أموكسيسيلين 500»), a
// quantity («2 ×») and a pack size print exactly that way on money rows, and calling them money
// would fail a correct receipt. A whole-pound amount that loses both its decimals and its grouping
// is therefore the one wrong-decimal shape still outside this population.
//
// Two refusals make it hard to fool:
//   - A sheet with no money figures on it is a refusal, not a pass.
//   - The rules are proved by `--self-test`, which runs them over synthetic rows in memory: a
//     correct row, two units, the code instead of the symbol, no unit, one and three decimals, a
//     grouped integer, a comma decimal, and an ungrouped four-figure sum. A rule that cannot fail
//     is the thing this gate was written to stop being.
//
// Usage: node harness/check-receipt-print.mjs [--sheets receipt,zreport] [--self-test]
import { spawn } from 'node:child_process';
import { assertFreshBundle } from './bundle-fresh.mjs';
import { attachFetch } from './net.mjs';

const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome-stable';
const argv = process.argv.slice(2);
const only = argv.includes('--sheets') ? argv[argv.indexOf('--sheets') + 1].split(',') : null;
const selfTest = argv.includes('--self-test');

/**
 * THE DECIDED FORM, and the forms that are the defect. A token is compared after its edge
 * punctuation is removed, because a row's text glues the operator to the unit: the Z report's
 * drawer equation prints «ج.م+» and «ج.م=», which are the symbol with a sign in front of it.
 */
const UNIT = 'ج.م';
const OTHER_FORMS = ['م.ج', 'جنيه', 'EGP', 'E£', 'LE', 'L.E', '£', 'EGP£'];
const UNITS = new Set([UNIT, ...OTHER_FORMS]);
const EDGE_PUNCTUATION = /^[+−\-–—=:؛،,.\s]+|[+−\-–—=:؛،,.\s]+$/g;
const normaliseUnit = (token) => token.replace(EDGE_PUNCTUATION, '');

/**
 * IS THIS RUN MONEY, AND IS IT WELL FORMED? A run with no separator is a count, a strength, a pack
 * size or an id, and is not money. A run WITH a separator is money, and then it has to be right.
 */
function shape(run) {
  if (!/[.,]/.test(run)) return { money: false };
  const parts = run.split('.');
  if (parts.length > 2)
    return { money: true, ok: false, why: `${parts.length - 1} decimal points` };
  if (parts.length === 1) {
    if (/^\d{1,3}(,\d{3})+$/.test(run))
      return { money: true, ok: false, why: 'no decimals (money prints two)' };
    if (/^\d+,\d{1,2}$/.test(run))
      return { money: true, ok: false, why: 'a comma used as the decimal separator' };
    return { money: true, ok: false, why: 'malformed thousands grouping' };
  }
  const [intPart, frac] = parts;
  if (frac.length !== 2)
    return { money: true, ok: false, why: `${frac.length} decimal(s) (money prints two)` };
  if (intPart.includes(',') && !/^\d{1,3}(,\d{3})+$/.test(intPart))
    return { money: true, ok: false, why: 'malformed thousands grouping' };
  const value = Math.abs(Number(`${intPart.replace(/,/g, '')}.${frac}`));
  if (value >= 1000 && !intPart.includes(','))
    return { money: true, ok: false, why: 'a thousands figure with no separator' };
  return { money: true, ok: true };
}

/**
 * THE RULES, OVER ONE SHEET'S ROWS. Every failure names the row, because "a figure has no unit" on a
 * page of nine rows is a finding nobody can act on.
 */
function judge(runs) {
  const failures = [];
  const figures = runs.filter((r) => shape(r.figure).money);
  const rows = new Map();
  for (const m of figures) {
    if (!rows.has(m.row)) rows.set(m.row, { figures: [], units: new Set() });
    const row = rows.get(m.row);
    row.figures.push(m);
    for (const token of m.tokens) {
      const unit = normaliseUnit(token);
      if (UNITS.has(unit)) row.units.add(unit);
    }
  }
  for (const [rowText, row] of rows) {
    const named = row.figures.map((f) => f.figure).join(', ');
    const units = [...row.units];
    if (units.length === 0) {
      failures.push(`${named} with no currency on the row: ${rowText}`);
    } else if (units.length > 1) {
      failures.push(`${named} with two currencies on one row (${units.join(', ')}): ${rowText}`);
    } else if (units[0] !== UNIT) {
      failures.push(`${named} printed as "${units[0]}", the decided form is "${UNIT}": ${rowText}`);
    }
    for (const f of row.figures) {
      const s = shape(f.figure);
      if (s.money && !s.ok) failures.push(`${f.figure} is money with ${s.why}: ${rowText}`);
    }
  }
  return {
    failures,
    figures,
    rows: rows.size,
    units: [...new Set([...rows.values()].flatMap((r) => [...r.units]))],
  };
}

/** PROOF THAT EACH RULE FIRES. Synthetic rows, in memory, no bundle and no Chrome. */
function prove() {
  const row = (figure, tokens, text) => ({ figure, tokens, row: text ?? `row ${figure}` });
  const arms = [
    ['a correct row passes', [row('1,250.00', ['ج.م', 'الإجمالي'])], 0],
    ['two currencies on one row', [row('250.00', ['ج.م', 'EGP'])], 1],
    ['the code instead of the symbol', [row('250.00', ['EGP'])], 1],
    ['the transposed symbol', [row('250.00', ['م.ج'])], 1],
    ['a figure with no unit on its row', [row('250.00', ['الإجمالي'])], 1],
    ['one decimal', [row('250.0', ['ج.م'])], 1],
    ['three decimals', [row('250.000', ['ج.م'])], 1],
    ['a grouped integer', [row('1,250', ['ج.م'])], 1],
    ['a comma decimal', [row('250,00', ['ج.م'])], 1],
    ['an ungrouped four-figure sum', [row('3120.00', ['ج.م'])], 1],
    ['malformed grouping', [row('3,12,000.00', ['ج.م'])], 1],
    ['a quantity is not money', [row('2', ['ج.م'])], 0],
    ['a strength is not money', [row('500', ['ج.م'])], 0],
    ['a second occurrence of the same token', [row('42.00', ['ج.م', 'ج.م'])], 0],
  ];
  let bad = 0;
  for (const [name, runs, want] of arms) {
    const got = judge(runs).failures.length;
    const ok = got === want;
    if (!ok) bad += 1;
    console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name}: ${got} failure(s), expected ${want}`);
  }
  console.log(
    bad === 0
      ? `\nreceipt-print --self-test: ${arms.length} of ${arms.length} arms agree - the rules can fail`
      : `\nreceipt-print --self-test: ${bad} of ${arms.length} arm(s) disagree - the rules do not do what this file says`,
  );
  process.exit(bad === 0 ? 0 : 1);
}

if (selfTest) prove();

assertFreshBundle();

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
 * WHAT IS ON THE PAPER. Every text node inside the printed sheet, and for each numeric run in it the
 * row it sits in, so "this figure has no currency" can name the row rather than the whole page.
 *
 * THE ROW IS THE SMALLEST THING THAT CARRIES THE TEXT, not the container above it. This read
 * `el.closest('tr') || el.parentElement`, so on a sheet that is not a table the row became the whole
 * printed block: the Z report's card-sales and post-close lines measured as one 366-character row,
 * which made "one unit per row" vacuous on exactly the sheet where a second unit would hide.
 *
 * A RUN is `digits[.digits]` with optional grouping, found INSIDE a text node rather than requiring
 * the node to be one: the quantity x unit-price line renders "12 × 250.00" as a single text node, and
 * that price is money on the paper. Whether a run is money at all is decided in `shape` above.
 */
const sheetExpr = (selector) => `(() => {
  const sheet = document.querySelector(${JSON.stringify(selector)});
  if (!sheet) return JSON.stringify({ sheet: false, print: matchMedia('print').matches });
  const display = getComputedStyle(sheet).display;
  const runs = [];
  const walker = document.createTreeWalker(sheet, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const text = (node.textContent || '').trim();
    if (!text) continue;
    const el = node.parentElement;
    const row = el.closest('tr') || el;
    const rowText = row ? (row.textContent || '').replace(/\\s+/g, ' ').trim() : text;
    // Every non-numeric token in the row, so the unit can be read off the paper instead of being
    // assumed. A dot or a bare punctuation mark is not a currency: it is what is left when the
    // digits come out of "42.00", so a token has to carry a letter.
    const tokens = (rowText.match(/[^\\d\\s,×−-]+/g) || []).filter(
      (t) => t.length <= 5 && /[^\\s.]/.test(t),
    );
    for (const match of text.match(/\\d[\\d.,]*/g) || []) {
      const figure = match.replace(/[.,]+$/, '');
      if (figure) runs.push({ figure, row: rowText.slice(0, 120), tokens });
    }
  }
  return JSON.stringify({
    sheet: true,
    print: matchMedia('print').matches,
    display,
    text: (sheet.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 200),
    nodes: (sheet.textContent || '').trim().length,
    runs,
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
      const list = await (await attachFetch(`http://127.0.0.1:${PORT}/json/list`)).json();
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

  const verdict = judge(data.runs ?? []);

  // A ZERO-ROW BASELINE IS NOT A PASS.
  if (verdict.figures.length === 0) {
    console.log(
      `${label}: 0 money figures on the sheet - refusing to pass a printed document with no numbers on it`,
    );
    failures += 1;
    continue;
  }

  totalFigures += verdict.figures.length;
  console.log(
    `${label} [print media]: ${verdict.figures.length} money figures in ${verdict.rows} rows, ${data.nodes} characters on the sheet, unit token(s) "${verdict.units.join('", "') || '(none)'}" in ${verdict.rows} of ${verdict.rows} rows`,
  );

  for (const failure of verdict.failures) {
    console.log(`  ✖ ${failure}`);
  }
  failures += verdict.failures.length;
  if (verdict.failures.length === 0) {
    console.log(
      `  every money row carries exactly one unit ("${UNIT}"), every figure prints two decimals, and every figure of a thousand or more is grouped`,
    );
  }
}

console.log(
  `\nreceipt-print: ${SHEETS.length} sheets, ${totalFigures} money figures measured under print media, ${failures} failure(s)`,
);
process.exit(failures > 0 ? 1 : 0);
