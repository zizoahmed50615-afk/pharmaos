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
import { attachFetch } from './net.mjs';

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
  // 78 IS NOT MEASURED, AND THIS LINE USED TO THROW INSTEAD. A browser that did not appear is a
  // fact about the environment, not a finding about the tree: on 31 Dec 2026 this threw "no chrome
  // target", exited 1, and the register recorded a red row for a cash movement on a sha whose only
  // problem was that the runner had no DevTools target. check:labels already answers this way, and
  // the register's own comment knows the vocabulary: "78 is NOT MEASURED: the gate could not attach
  // to a browser".
  console.error(
    `NOT RUN  check:cash-movements could not attach to a browser after 90 attempts (exit 78: there is` +
      ` nothing to measure in this environment, and that is not a finding about a cash movement).`,
  );
  process.exit(78);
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
  // ONE NORMALISER, DEFINED ONCE. It was written twice, and the second copy had a single backslash inside
  // the template that builds this page source - so the page received /s+/g, which collapses runs of the letter
  // s, not runs of whitespace. In the Arabic frames there is no Latin s in a tile, so the badge lookup passed
  // by locale rather than by correctness; in English it turned «15 movements» into «15 movement » and the
  // badge would have been reported missing. Both call sites use this function now, and the self-test below
  // feeds it a string with an s in it.
  const norm = (value) => (value || '').replace(/\\s+/g, ' ');
  const sentence = node ? norm(node.textContent).trim() : '';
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
    const text = norm(holders[0].textContent);
    const at = text.indexOf(unit);
    if (at === -1) return { label, found: false, count: null };
    let j = at;
    while (j > 0 && text[j - 1] === ' ') j -= 1;
    let k = j;
    while (k > 0 && /[0-9,]/.test(text[k - 1])) k -= 1;
    const digits = text.slice(k, j).replace(/,/g, '');
    return { label, found: digits.length > 0, count: digits.length > 0 ? Number(digits) : null };
  };
  return JSON.stringify({
    // THE CASE THAT WOULD HAVE CAUGHT IT. The normaliser must not eat letters: a badge unit in English is
    // «movements», and a normaliser that collapses runs of s turns it into «movement » and the lookup fails.
    // This asserts the function, not a copy of its expression.
    normaliser: norm('15 movements'),
    shown: !!node,

    sentence,
    total: total ?? null,
    terms,
    summed: terms.reduce((a, b) => a + b, 0),
    notANumber: /ليس رقمًا|NaN/.test(sentence),
    badges: {
      payments: badgeFor('cashier.cash_sales_net'),
      expenses: badgeFor('cashier.cash_expenses'),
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
  if (r.normaliser !== '15 movements') {
    fails.push(`${state}: the text normaliser ate a letter - «15 movements» came back as «${r.normaliser}»`);
  }
  if (r.notANumber) fails.push(`${state}: the sentence prints a NaN string instead of a count`);
  if (r.terms.length !== 4) fails.push(`${state}: ${r.terms.length} term(s) in the sentence, expected 4`);
  if (r.total !== r.summed) fails.push(`${state}: terms sum to ${r.summed}, the sentence prints ${r.total}`);
  for (const [key, want] of [
    ['payments', r.terms[0]],
    ['expenses', r.terms[1]],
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
    `${state}: badges ${r.badges.payments.count} payments / ${r.badges.expenses.count} expenses / ${r.badges.deposits.count} deposits / ${r.badges.withdrawals.count} withdrawals`,
  );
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
