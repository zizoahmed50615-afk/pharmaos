// Failure states: a healthy shell with one failing request.
//
// A screen that renders NOTHING when its request fails passes every visual rule ever written. The
// inventory lane found the expiry-alerts tab drawing a blank panel on a 500 - tab strip, then nothing -
// which reads to a pharmacist as "nothing is expiring". Absence must never look like good news.
//
// The harness can make exactly one endpoint fail (?fail=<path>), so this gate loads each page with its
// own main request failing and asks one question: does the page SAY the request failed, or does it look
// like an empty result? A page that shows neither an error nor a retry is the finding.
//
// Usage: node harness/check-failure-states.mjs [--widths 1440,390]
import { spawn } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';

import { assertFreshBundle } from './bundle-fresh.mjs';
import { STATES } from './states.mjs';
import { attachFetch } from './net.mjs';

const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
if (!existsSync(`${OUT}/page.html`)) throw new Error('run render.mjs first to build the bundle');
assertFreshBundle();

const argv = process.argv.slice(2);
const at = (flag, fallback) => {
  const i = argv.indexOf(flag);
  return i === -1 ? fallback : argv[i + 1];
};
const WIDTHS = at('--widths', '1440,390').split(',').map(Number);

// One endpoint per page, and the STATE that endpoint backs. A failing request behind a tab the reader is
// not on proves nothing: the returns page's default state is the create form, and the returns list is
// behind its history tab, so the two have to be failed and shown together.
const PAGES = [
  { page: 'returns', fail: '/api/v1/returns', suffix: '&click=%5Bdata-tab%3Dhistory%5D' },
  // THE EXPIRY-ALERTS PANEL IS NOT A ROW YET, and it is the case this instrument exists for. Its endpoint
  // is requested on the stock tab, so failing it "measures" a panel that is not on screen: the click on
  // [data-tab=expiry] does not switch the inventory page's tab in the harness, and the dump shows the stock
  // table either way. A row here would report a finding about the wrong panel - the same mis-pairing the
  // batches row made. It becomes a row when the tab switch is proven, with a `present` selector on the
  // expiry panel itself so the row refuses to measure without it.
  { page: 'cashier', fail: '/api/v1/cashier/z-report', suffix: '' },
  // THE NOTIFICATION CENTRE. Its empty state says «لا توجد إشعارات» - "there are none" -
  // and a failed read that drew that sentence is the worst lie on the screen: the reader
  // concludes nothing needs them. The row asks for the error and the retry.
  { page: 'notifications', fail: '/api/v1/notifications' },
  // THE SESSION READ, BOTH WAYS. The shell gates the whole frame on /me: when that read fails the page is
  // replaced by the boot card, and when it never answers the shell used to sit on `shell.loading` - thirteen
  // characters and a spinner - with no nav, no tabs and nothing to press, for as long as the tab stayed open.
  // A hang is not an error, which is why no failure gate covered it: `retry: false` handles a request that
  // fails, and nothing handled one that never settles.
  { page: 'home', fail: '/api/v1/auth/me' },
  // The app's deadline is 15s, so this row waits past it and then asks for the card. One width only: the
  // shell's boot state does not differ by width, and a second twenty-second wait buys nothing.
  { page: 'home', hang: '/api/v1/auth/me', waitMs: 20000, widths: [1440] },
];

// WHAT THIS RUN IS ALLOWED TO SAY, decided in one place so it can be tested without a browser.
//
// A finding and an unmeasured panel are different outcomes and used to print the same sentence: the defect
// line appeared whenever anything was unmeasured, so a harness that never rendered a panel read as a product
// defect. Each outcome gets its own words and its own exit code, and SELF_TEST holds both directions.
function verdictFor(failures, notMeasured) {
  if (failures > 0) {
    const lines = ['FAIL: a failed request must say so, and must never render as an empty result'];
    if (notMeasured > 0)
      lines.push(
        `  and ${notMeasured} panel(s) were never exercised, so they are unverified either way`,
      );
    return { code: 1, lines };
  }
  if (notMeasured > 0) {
    return {
      code: 1,
      lines: [
        `NOT MEASURED: ${notMeasured} panel(s) never requested the endpoint their failure state is about,`,
        '  so this run cannot certify them. That is a harness gap, not a finding: no screen was shown to',
        '  render a failure as an empty result. Extend the harness state for those panels to close it.',
      ],
    };
  }
  return { code: 0, lines: ['failure-state gate OK'] };
}

const SELF_TEST = [
  [0, 0, 0, /gate OK/],
  [2, 0, 1, /^FAIL: a failed request must say so/],
  [0, 2, 1, /^NOT MEASURED: 2 panel/],
  [1, 3, 1, /^FAIL: .*\n?.*unverified either way/s],
];
for (const [failures, notMeasured, code, pattern] of SELF_TEST) {
  const v = verdictFor(failures, notMeasured);
  const text = v.lines.join('\n');
  if (v.code !== code || !pattern.test(text)) {
    console.log(
      `failure-states self-test FAILED for (findings ${failures}, unmeasured ${notMeasured}): exit ${v.code}, said "${text.split('\n')[0]}"`,
    );
    process.exit(1);
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PORT = 9900 + Math.floor(Math.random() * 80);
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
    /* not listening yet */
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
  const m = JSON.parse(event.data);
  if (m.id && pending.has(m.id)) {
    pending.get(m.id)(m.result);
    pending.delete(m.id);
  }
});
await send('Runtime.enable');

// THE PAGE MUST SAY THE REQUEST FAILED. An error sentence, or a control that offers to try again - a
// blank panel, an empty table, or a zero count all read as "there is nothing", which is the defect.
const PROBE = `(() => {
  const text = ((document.querySelector('main') || document.body).innerText || '').replace(/\\s+/g, ' ').trim();
  const buttons = [...document.querySelectorAll('main button, main a[role="button"]')].map((b) => (b.textContent || '').trim());
  const saysFailed = /تعذر|فشل|خطأ|لم يتم|غير متاح|إعادة المحاولة|حاول/.test(text);
  const offersRetry = buttons.some((b) => /إعادة|حاول|retry/i.test(b));
  return JSON.stringify({ saysFailed, offersRetry, length: text.length, head: text.slice(0, 120), buttons: buttons.slice(0, 8) });
})()`;

let rows = 0;
let failures = 0;
let notMeasured = 0;
for (const W of WIDTHS) {
  for (const { page, fail, hang, suffix, waitMs, widths } of PAGES) {
    if (widths && !widths.includes(W)) continue;
    const target = fail ?? hang;
    await send('Emulation.setDeviceMetricsOverride', {
      width: W,
      height: W < 500 ? 844 : 1000,
      deviceScaleFactor: 1,
      mobile: W < 500,
    });
    await send('Page.navigate', {
      url:
        `file://${OUT}/page.html?theme=light&page=${page}` +
        (fail ? `&fail=${encodeURIComponent(fail)}` : '') +
        (hang ? `&hang=${encodeURIComponent(hang)}` : '') +
        `${suffix ?? ''}${process.env.HARNESS_PLANT_EMPTY === '1' ? '&plant=empty' : ''}`,
    });
    await sleep(waitMs ?? 3200);
    const result = await send('Runtime.evaluate', { expression: PROBE, returnByValue: true });
    const seenRaw = await send('Runtime.evaluate', {
      // The harness records every request on `__requests`. This gate read `__seenRequests`, a name nothing
      // writes, so every row reported "the page asked for: nothing" and the gate never measured a screen.
      expression: 'JSON.stringify((window.__requests ?? []).map((r) => r.path))',
      returnByValue: true,
    });
    let seen = [];
    try {
      seen = JSON.parse(seenRaw?.result?.value ?? '[]');
    } catch {
      seen = [];
    }
    rows += 1;
    // A ROW WHOSE DECLARED ENDPOINT WAS NEVER REQUESTED DID NOT MEASURE ITS OWN QUESTION. The batches tab
    // did not exist, the click did nothing, and the row reported a finding about a page the failing
    // request never touched. Zero requests to the declared path is NOT MEASURED, with both lists printed.
    if (!seen.includes(target)) {
      notMeasured += 1;
      console.log(
        `${page} at ${W}px: NOT MEASURED - ${target} was never requested by this page, so failing it could not have changed what is on screen. The page asked for: ${seen.join(', ') || 'nothing'}`,
      );
      continue;
    }
    let data;
    try {
      data = JSON.parse(result.result.value);
    } catch {
      failures += 1;
      console.log(`${page} at ${W}px: NOT MEASURED - the probe returned nothing`);
      continue;
    }
    if (!data.saysFailed && !data.offersRetry) {
      failures += 1;
      console.log(
        `${page} at ${W}px with ${target} ${hang ? `never answering (waited ${waitMs ?? 3200}ms)` : 'failing'}: FINDING - the page shows neither an error nor a retry, so a failed request reads as an empty result ("${data.head}")`,
      );
    } else {
      console.log(
        `${page} at ${W}px with ${target} ${hang ? `never answering (waited ${waitMs ?? 3200}ms)` : 'failing'}: says so (${data.saysFailed ? 'error text' : ''}${data.saysFailed && data.offersRetry ? ' + ' : ''}${data.offersRetry ? 'retry control' : ''})`,
      );
    }
  }
}
chrome.kill();
// THE STATES FILE'S TWO POPULATIONS, PRINTED BECAUSE BOTH ARE THIN IN THE SAME DIRECTION.
//
// On 2026-12-19 the prescriptions lane found four failure states that were all measuring nothing and all
// reporting green: the state set `error:`, HARNESS_ERROR was read only to choose a longer settle time, and
// the URL never carried `fail=`. The states file turned out to carry 22 `error:` keys of which 15 are empty
// strings - an empty string reads as "no error" to a person and as "some error" to the harness, and
// nothing could tell them apart.
//
// So this gate reports what the states file can ask for:
//   - failure targets declared, of which how many are empty and how many name a path;
//   - of the named ones, how many declare `expectError` (guarded: the code's sentence AND a retry control
//     must appear) and how many are UNGUARDED, which is a gap in what the lanes have declared rather than a
//     defect in the product, so it is counted and printed rather than failed;
//   - click-driven states, because a screen no capture can reach is a screen whose gates report zero for
//     want of pixels.
//
// The guard's own assertion is written and exercised below; it has nothing to assert until a state declares
// `expectError`, and inventing codes here would be the queue's guess wearing a lane's authority.
const stateEntries = Object.entries(STATES ?? {});
const withErrorKey = stateEntries.filter(([, s]) => s && Object.hasOwn(s, 'error'));
const namedTargets = withErrorKey.filter(([, s]) => String(s.error ?? '').trim() !== '');
const emptyTargets = withErrorKey.length - namedTargets.length;
const guarded = namedTargets.filter(([, s]) => s.expectError);
const unguarded = namedTargets.filter(([, s]) => !s.expectError);
// A PLANTED EMPTY ANSWER IS THE OTHER PICTURE, AND IT NEEDS ITS OWN MARKER. A state that declares
// `plant: '<path>'` asks the harness to answer that endpoint with 200 and an empty list, which is exactly
// the defect this gate exists for when the screen then says "there is nothing". Its proof is the opposite
// of a failure state's: the empty sentence present and the failure sentence absent. `expectEmpty` names
// that, and a plant state without it is unguarded for the same reason a failure state without
// `expectError` is.
const plantStates = stateEntries.filter(([, s]) => s && String(s.plant ?? '').trim() !== '');
const plantGuarded = plantStates.filter(([, s]) => s.expectEmpty);
const plantUnguarded = plantStates.filter(([, s]) => !s.expectEmpty);
const clickDriven = stateEntries.filter(([, s]) => s && (s.clicks || s.click));
const restingOnly = stateEntries.length - clickDriven.length;

/** The dictionary sentence for a code, so a state names the code and not a copy that can drift. */
function sentenceFor(code) {
  const source = readFileSync(new URL('../src/lib/i18n.ts', import.meta.url), 'utf8');
  const match = source.match(new RegExp(`['"]?${code}['"]?\\s*:\\s*['"]([^'"]+)['"]`));
  return match ? match[1] : null;
}

console.log(
  `\nstates file: ${stateEntries.length} state(s), ${withErrorKey.length} carry an error key ` +
    `(${namedTargets.length} name a target, ${emptyTargets} are empty strings); ` +
    `${guarded.length} guarded by expectError, ${unguarded.length} UNGUARDED; ` +
    `${clickDriven.length} click-driven, ${restingOnly} resting only; ` +
    `${plantStates.length} plant an empty answer (${plantGuarded.length} guarded by expectEmpty, ${plantUnguarded.length} unguarded)`,
);
for (const [name, state] of plantUnguarded) {
  console.log(
    `  unguarded plant: ${name} asks ${state.plant} to answer empty but declares no expectEmpty, so nothing checks that the empty answer reached the page rather than the failure sentence`,
  );
}
for (const [name, state] of unguarded) {
  console.log(
    `  unguarded: ${name} names the target ${state.error} but declares no expectError, so nothing checks that the failure reached the page`,
  );
}
for (const [name, state] of guarded) {
  const sentence = sentenceFor(state.expectError);
  if (!sentence) {
    failures += 1;
    console.log(
      `  ${name}: FINDING - it declares expectError ${state.expectError}, which is not a code in src/lib/i18n.ts, so the guard cannot say what the page must show`,
    );
    continue;
  }
  console.log(
    `  ${name}: guarded - expectError ${state.expectError} must show "${sentence}" and a retry control`,
  );
}

// THE DENOMINATOR. "Every row passes" means nothing without it: a page with three tabs is three panels,
// and a gate that reports twelve green rows over forty panels is reporting on a third of its subject.
console.log(
  `\nfailure states: ${rows} row(s) over ${PAGES.length} panel(s) declared, ${notMeasured} not measured, ${failures} finding(s)`,
);
// TWO OUTCOMES, TWO SENTENCES. This gate used to print the defect sentence - "a failed request must say so"
// - whenever anything was unmeasured, so a harness that never rendered a panel read as a product defect. It
// reported a reason it did not mean, and a reader had to open the log to find out which of the two it was.
const verdict = verdictFor(failures, notMeasured);
for (const line of verdict.lines) console.log(line);
process.exit(verdict.code);
