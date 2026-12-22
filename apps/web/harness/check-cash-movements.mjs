// Cash-movement gate: the sentence the shift card prints must add up in the pixels.
//
// The defect this exists for, 22 Dec 2026: the card printed «حركات النقد: 18 = ليس رقمًا دفعة بيع + 1
// مرتجع + 1 إيداع + 1 سحب» in all four frames, both shift states and both themes. The screen read
// `cash_payment_count`, the API never sent it, and the fixture that every frame is shot from did not
// carry it either - so the first term rendered as Intl.NumberFormat's string for NaN. The capture's sum
// gate passed on those frames because it validated the fixture's four fields, not the sentence the
// browser drew: a guard that checks the data cannot see the output disagreeing with the data.
//
// So this reads the RENDERED string, and the tiles beside it:
//
//   1. the four terms in the sentence sum to the total printed in the same sentence;
//   2. each term is visible as a badge on the tile that owns it - the payment count on the cash-sales
//      tile, the deposit count on the cash-in tile, the withdrawal count on the cash-out tile. The
//      refund count has no owning tile on this card and the gate says NOT MEASURED for it rather than
//      passing it;
//   3. the sentence reads the same in the open and closed states - a count that changes with the shift
//      state is not session-scoped the way the sentence claims.
//
// --plant serves one more payment than the parts can explain, through the payload (entry.tsx), and the
// gate must then fail on part 1. A gate that has never seen the disagreement is a comment.
//
// Usage: node harness/check-cash-movements.mjs [--plant]
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';

import { assertFreshBundle } from './bundle-fresh.mjs';

const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
if (!existsSync(`${OUT}/page.html`)) throw new Error('run render.mjs first to build the bundle');
assertFreshBundle();

const plant = process.argv.includes('--plant');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PORT = 9700 + Math.floor(Math.random() * 90);
const chrome = spawn(
  process.env.CHROME ?? '/usr/bin/google-chrome-stable',
  [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    `--remote-debugging-port=${PORT}`,
    '--window-size=1440,2400',
    'about:blank',
  ],
  { stdio: 'ignore' },
);
let ws;
for (let i = 0; i < 90; i += 1) {
  try {
    const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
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
const evaluate = async (expression) => {
  const result = await send('Runtime.evaluate', {
    expression,
    returnByValue: true,
    awaitPromise: true,
  });
  return result?.result?.value;
};
await send('Emulation.setDeviceMetricsOverride', {
  width: 1440,
  height: 2400,
  deviceScaleFactor: 1,
  mobile: false,
});

// THE SENTENCE, THE BADGES, AND NOTHING GUESSED. The sentence is found by its own hook, not by matching
// copy; the badge pattern comes from the dictionary, so a copy change moves the gate with it instead of
// turning it red for the wrong reason. Every number is read from the rendered text.
const READ = `(() => {
  const say = window.say;
  const node = document.querySelector('[data-cash-movements]');
  const sentence = node ? (node.textContent || '').replace(/\\s+/g, ' ').trim() : '';
  const nums = (sentence.match(/[0-9][0-9,]*/g) || []).map((n) => Number(n.replace(/,/g, '')));
  const [total, ...terms] = nums;
  const badgeTemplate = say('cashier.movement_count');
  // THE BADGE IS READ BY ITS OWN UNIT WORD, NOT BY A BUILT REGEX. The template is '{count} حركة'; the unit
  // comes from the dictionary and the number is the digits immediately before it. A gate that rebuilt the
  // template as a pattern had to escape its own braces, and it was a syntax error on its first run.
  const unit = badgeTemplate.split('{count}').join('').trim();
  const badgeFor = (labelKey) => {
    const label = say(labelKey);
    const holders = [...document.querySelectorAll('div')]
      // THE TILE, NOT THE LABEL. The smallest element carrying the label is the label itself, which holds no
      // badge; the tile is the smallest element carrying both the label and the unit word.
      .filter((el) => (el.textContent || '').includes(label) && (el.textContent || '').includes(unit))
      .sort((a, b) => (a.textContent || '').length - (b.textContent || '').length);
    if (holders.length === 0) return { label, found: false, count: null };
    const text = (holders[0].textContent || '').replace(/\s+/g, ' ');
    const at = text.indexOf(unit);
    if (at === -1) return { label, found: false, count: null };
    let j = at;
    while (j > 0 && text[j - 1] === ' ') j -= 1;
    let k = j;
    while (k > 0 && /[0-9,]/.test(text[k - 1])) k -= 1;
    const digits = text.slice(k, j).replace(/,/g, '');
    return { label, found: digits.length > 0, count: digits.length > 0 ? Number(digits) : null };
  };
  // THE REFUND TERM IS ASSERTED AGAINST THE PAYLOAD, NOT AGAINST A TILE. No tile on this card carries a
  // refund count and none is being added - the expenses tile already aggregates refunds under a label that
  // says so. So the count is held to cash_refund_count and the money on the collapsed line to the three
  // refunded figures added up: a term we chose not to trace, still checked against its source.
  const payload = window.__cashSummary || null;
  const refundMoney = (() => {
    // THE FIGURE, READ FROM THE ELEMENT THAT HOLDS IT. document.body.innerText did not contain the label on
    // this page (the gate reported null on a line that prints 100.00), so the money is taken from the smallest
    // element whose text carries both the refund label and a digit - the same shape as the badge lookup, which
    // is already proved to find its tile.
    const label = say('cashier.refunds_total');
    const holders = [...document.querySelectorAll('span, p, div')]
      .filter((el) => {
        const text = el.textContent || '';
        return text.includes(label) && /[0-9]/.test(text);
      })
      .sort((a, b) => (a.textContent || '').length - (b.textContent || '').length);
    if (holders.length === 0) return null;
    const text = (holders[0].textContent || '').replace(/\s+/g, ' ');
    const at = text.indexOf(label);
    const m = text.slice(at + label.length, at + label.length + 40).match(/([0-9][0-9,]*(?:\.[0-9]+)?)/);
    return m ? Number(m[1].replace(/,/g, '')) : null;
  })();
  return JSON.stringify({
    shown: !!node,
    refund: {
      printed: terms[1] ?? null,
      payloadCount: payload ? payload.cash_refund_count : null,
      printedMoney: refundMoney,
      payloadMoney: payload
        ? Math.round((Number(payload.cash_refunded) + Number(payload.card_refunded) + Number(payload.store_credit_refunded)) * 100) / 100
        : null,
    },
    sentence,
    total: total ?? null,
    terms,
    summed: terms.reduce((a, b) => a + b, 0),
    notANumber: /ليس رقمًا|NaN/.test(sentence),
    badges: {
      payments: badgeFor('cashier.cash_sales_net'),
      deposits: badgeFor('cashier.cash_in'),
      withdrawals: badgeFor('cashier.cash_out'),
    },
  });
})()`;

const read = async (query) => {
  const suffix = `${query}${plant ? '&plant=cash-payments-off' : ''}`;
  await send('Page.navigate', {
    url: `file://${OUT}/page.html?theme=light&page=cashier${suffix}`,
  });
  await sleep(3000);
  return JSON.parse(await evaluate(READ));
};

const open = await read('&query=shift-open');
const closed = await read('');
ws.close();
chrome.kill('SIGKILL');

const fails = [];
const lines = [];
const report = (state, r) => {
  if (!r.shown) {
    fails.push(`${state}: no composition sentence on the page - the gate found nothing to read`);
    return;
  }
  lines.push(`${state}: «${r.sentence.slice(0, 78)}…» total ${r.total} = ${r.terms.join(' + ')} (sum ${r.summed})`);
  if (r.notANumber) fails.push(`${state}: the sentence prints a NaN string instead of a count`);
  if (r.terms.length !== 4) fails.push(`${state}: ${r.terms.length} term(s) in the sentence, expected 4`);
  if (r.total !== r.summed) fails.push(`${state}: terms sum to ${r.summed}, the sentence prints ${r.total}`);
  for (const [key, want] of [
    ['payments', r.terms[0]],
    ['deposits', r.terms[2]],
    ['withdrawals', r.terms[3]],
  ]) {
    const badge = r.badges[key];
    if (!badge.found) {
      fails.push(`${state}: the ${key} term has no badge on the tile that owns it (${badge.label})`);
    } else if (badge.count !== want) {
      fails.push(`${state}: ${key} badge reads ${badge.count}, the sentence's term is ${want}`);
    }
  }
  lines.push(
    `${state}: badges ${r.badges.payments.count} payments / ${r.badges.deposits.count} deposits / ${r.badges.withdrawals.count} withdrawals; refund: no tile badge, count ${r.refund.printed} against payload ${r.refund.payloadCount} and money ${r.refund.printedMoney} against payload ${r.refund.payloadMoney}`,
  );
  if (r.refund.payloadCount === null) {
    fails.push(`${state}: the payload was not exposed - the refund term could not be checked`);
  } else {
    if (r.refund.printed !== r.refund.payloadCount) {
      fails.push(`${state}: refund term prints ${r.refund.printed}, the payload sent ${r.refund.payloadCount}`);
    }
    if (r.refund.printedMoney === null || r.refund.printedMoney !== r.refund.payloadMoney) {
      fails.push(`${state}: the collapsed line prints ${r.refund.printedMoney} of refunds, the payload sent ${r.refund.payloadMoney}`);
    }
  }
};

report('closed', closed);
report('open', open);

if (closed.shown && open.shown) {
  if (closed.total !== open.total) {
    fails.push(`the sentence reads ${closed.total} closed and ${open.total} open - the count is not session-scoped`);
  }
  if (closed.sentence !== open.sentence) {
    fails.push('the sentence is not the same string in the two shift states');
  }
}

for (const line of lines) console.log(line);
if (plant) {
  // The plant must be caught by part 1, or the gate is a comment.
  const caught = fails.some((f) => /terms sum to/.test(f));
  if (!caught) {
    console.log(`FAIL  the plant was not caught: one extra payment changed nothing the gate reads`);
    process.exit(1);
  }
  console.log(`CAUGHT  ${fails[0]}`);
  process.exit(0);
}
if (fails.length > 0) {
  for (const f of fails) console.log(`FAIL  ${f}`);
  process.exit(1);
}
console.log('cash movements: the sentence adds up in both states, and each traceable term matches its badge');
process.exit(0);
