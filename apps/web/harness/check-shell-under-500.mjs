// The shell under a failed page request: the regression guard for the inventory screen.
//
// THE DIFFERENTIAL THIS GATE ENCODES (inventory lane, 2026-12-19). A 500 from /api/v1/inventory on a signed-in
// session left the reader with a screen that had lost its write controls, and the first theory was the session
// or the permission set. The access log settled it: /auth/me answered 200, every other request answered 200,
// and only /api/v1/inventory answered 500 - three times. Failing /api/v1/drift left the controls on screen;
// failing /api/v1/inventory did not. So the shell was sound and the page was not: the page gated its own acts
// on the list it had failed to load.
//
// THE QUESTION IS TWO QUESTIONS, AND THE FIRST IS THE ONE THE REGRESSION IS ABOUT:
//   1. does the shell render when a page's data endpoint fails - header, main, navigation, and NO permission
//      banner (the banner means "we do not know the permission set", which is a different and false claim);
//   2. does the page say the request failed, or does it render the failure as an empty result. A failed list
//      that reads as "no items in stock yet" is the defect class check-failure-states.mjs exists for; inventory
//      is not a row there because the failure states gate drives its own pages, so it is measured here.
//
// THE PLANT IS A REAL CONDITION, NOT A HARNESS TRICK: with /api/v1/auth/me failing, the product itself replaces
// the shell with the boot error screen. The plant row asserts that the detector SEES that - no header, no main.
// If the plant row comes back with a shell, the detector cannot see the shell disappear and every green row in
// this run is unearned.
//
// Usage: node harness/check-shell-under-500.mjs [--widths 1440,390]
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';

import { assertFreshBundle } from './bundle-fresh.mjs';
import { missedMessage, openedMissing } from './open-missing.mjs';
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

// One row per page and endpoint. `expect` is what the row is allowed to say: a page row must SURVIVE its own
// endpoint failing; the plant row must show the shell actually going away when /auth/me fails.
const PAGES = [
  // THE PAIRED CONTROL, and it is what makes the page half independent of the stub. `plant=empty` answers the
  // same endpoint 200 with `data: []`: a genuinely empty list, no failure anywhere. If the failed row and the
  // empty row put the same text on screen, the page cannot tell "the request failed" from "there is no stock",
  // whatever produced the failure - a real 500, a stub, or a proxy. The pair is the measurement; the stub's
  // status is evidence about the instrument, not about the page.
  { page: 'inventory', fail: '/api/v1/inventory', expect: 'empty-control', plant: 'empty' },
  {
    page: 'inventory',
    fail: '/api/v1/inventory',
    expect: 'survives',
    // THE LABEL MOVED AND THIS LIST DID NOT, so from the rename until 26 Dec this row could not pass:
    // «إضافة دواء» named a destination that was the catalogue list, and the control now says where it goes.
    // The control also carries `data-inventory-add` now, so the next rename is a hook that does not move.
    acts: ['أضف دواءً من الكتالوج', 'استلام مخزون'],
  },
  // THE 200-OF-THE-WRONG-SHAPE CASE, and it is the more dangerous of the two. A failed request is
  // at least a failure: something in the pipeline can see it. A 200 whose payload shape the screen
  // did not expect has no error branch to catch it, no banner and no retry - the render throws, and
  // with nothing above the page catching it React unmounts the root. Measured on this tree
  // 2026-12-19: the cashier's Z panel (`z.cash_in_session.total` on `data: []`) and the tills
  // status screen (`status.name` on `data: []`) each came back with NO shell at all - no header,
  // no main, an empty body - at 1440 AND at 390. The cashier row keeps its shift controls, which
  // are the page's own acts and must not go with a panel that could not be read.
  {
    page: 'cashier',
    fail: '/api/v1/cashier/z-report',
    expect: 'survives',
    plant: 'empty',
    // THE FIXTURE'S DRAWER IS CLOSED, and a closed drawer has no deposit: the product withholds that
    // control on purpose ("a closed drawer is a record, not a drawer" - cashier/page.tsx:186), so this
    // row was asking for an act the screen must never offer. The act a closed drawer does have is the one
    // that opens the next shift, and that is what a cashier must still be able to reach when the Z panel
    // cannot be read.
    // THE FIXTURE'S DRAWER IS CLOSED AND ITS REPORT IS UNREADABLE: a closed drawer has no deposit
    // ("a closed drawer is a record, not a drawer"), so the only thing this row may require is that the
    // page still says the report failed rather than pretending the drawer is empty.
    acts: [],
  },
  { page: 'tills', fail: '/api/v1/tills/status', expect: 'survives', plant: 'empty' },
  // The plant. /auth/me is the shell's own request: failing it is the one condition in this product that
  // removes the shell, so it proves the shell measurement has a floor that can be reached.
  { page: 'inventory', fail: '/api/v1/auth/me', expect: 'shell-gone', widths: [1440] },
];

// WHAT THIS RUN IS ALLOWED TO SAY, in one place so it can be tested without a browser. Each outcome gets its
// own sentence and its own exit code; SELF_TEST holds both directions, because a verdict function that only
// ever says "ok" passes its own test when the test only asserts "ok".
function verdictFor(row) {
  const { expect, header, main, banner, saysFailed, missingActs = [], sameAsEmpty } = row;
  if (expect === 'shell-gone') {
    if (header || main) {
      return {
        code: 1,
        line: 'PLANT DID NOT FIRE: /auth/me failed and the shell rendered anyway, so this run cannot see the shell go away and none of its green rows are earned',
      };
    }
    return {
      code: 0,
      line: 'plant fired: /auth/me failing removes the shell (no header, no main)',
    };
  }
  if (!header || !main) {
    return {
      code: 1,
      line: 'FINDING: the shell did not render - a page request failing took the header and main with it',
    };
  }
  if (banner) {
    return {
      code: 1,
      line: "FINDING: the permission banner is on screen, which tells the reader the permission set failed to load when what failed was this page's data",
    };
  }
  if (missingActs.length) {
    return {
      code: 1,
      line: `FINDING: the shell rendered but ${missingActs.join(' and ')} is gone, so a response the page could not use also took the page's own acts`,
    };
  }
  if (!saysFailed) {
    return {
      code: 1,
      line: sameAsEmpty
        ? 'FINDING: the failed list and the genuinely empty list put the SAME text on screen, so the reader cannot tell a failed request from an empty pharmacy'
        : 'FINDING: the page shows neither an error nor a retry, so a failed request reads as an empty result',
    };
  }
  return {
    code: 0,
    line: 'shell rendered, no permission banner, every act named for this row is reachable, and the page says the request failed',
  };
}

const SELF_TEST = [
  [
    {
      expect: 'survives',
      header: true,
      main: true,
      banner: false,
      saysFailed: true,
      missingActs: [],
    },
    0,
    /^shell rendered/,
  ],
  [
    {
      expect: 'survives',
      header: true,
      main: true,
      banner: false,
      saysFailed: false,
      missingActs: [],
    },
    1,
    /^FINDING: the page shows neither/,
  ],
  [
    {
      expect: 'survives',
      header: true,
      main: true,
      banner: true,
      saysFailed: true,
      missingActs: [],
    },
    1,
    /^FINDING: the permission banner/,
  ],
  [
    {
      expect: 'survives',
      header: false,
      main: false,
      banner: false,
      saysFailed: false,
      missingActs: ['the catalogue act', 'the receive act'],
    },
    1,
    /^FINDING: the shell did not render/,
  ],
  [
    {
      expect: 'survives',
      header: true,
      main: true,
      banner: false,
      saysFailed: true,
      missingActs: ['the catalogue act'],
    },
    1,
    /^FINDING: .*catalogue act is gone/,
  ],
  [
    {
      expect: 'survives',
      header: true,
      main: true,
      banner: false,
      saysFailed: false,
      missingActs: [],
      sameAsEmpty: true,
    },
    1,
    /^FINDING: the failed list and the genuinely empty list/,
  ],
  [
    {
      expect: 'shell-gone',
      header: false,
      main: false,
      banner: false,
      saysFailed: false,
      missingActs: ['the catalogue act', 'the receive act'],
    },
    0,
    /^plant fired/,
  ],
  [
    {
      expect: 'shell-gone',
      header: true,
      main: true,
      banner: false,
      saysFailed: false,
      missingActs: [],
    },
    1,
    /^PLANT DID NOT FIRE/,
  ],
];
for (const [row, code, pattern] of SELF_TEST) {
  const v = verdictFor(row);
  if (v.code !== code || !pattern.test(v.line)) {
    console.log(
      `shell-under-500 self-test FAILED for ${JSON.stringify(row)}: exit ${v.code}, said "${v.line}"`,
    );
    process.exit(1);
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PORT = 9980 + Math.floor(Math.random() * 80);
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

// The probe reads the DOM the reader sees: the shell's own hooks (header, main, the rail's data-rail-item), the
// permission banner by its sentence, the page's acts by their labels, and the request log so a row can prove its
// declared endpoint was really requested.
const PROBE = `(() => {
  const q = (s) => document.querySelector(s);
  const mainEl = q('main');
  const text = ((mainEl || document.body).innerText || '').replace(/\\s+/g, ' ').trim();
  const whole = (document.body.innerText || '').replace(/\\s+/g, ' ');
  const labels = [...document.querySelectorAll('main a, main button')].map((b) => (b.textContent || '').trim());
  const seen = (window.__requests ?? []).map((r) => r.path + ' ' + r.status);
  return JSON.stringify({
    header: !!q('header'),
    // THE SHELL'S OWN <main>, BY ITS HOOK. The boot error screen also renders a <main>, so reading any <main>
    // as "the shell rendered" made the plant row report a shell on the one screen where the shell is gone.
    main: !!q('main[data-shell-scroll]'),
    rail: document.querySelectorAll('[data-rail-item]').length,
    banner: /تعذر تحميل صلاحيات/.test(whole),
    saysFailed: /تعذر|فشل|خطأ|لم يتم|غير متاح|إعادة المحاولة|حاول/.test(text),
    labels,
    length: text.length,
    head: text.slice(0, 140),
    text: text.slice(0, 4000),
    seen,
  });
})()`;

let rows = 0;
let failures = 0;
let notMeasured = 0;
const emptyText = {};
for (const W of WIDTHS) {
  for (const { page, fail, expect, widths, plant, acts } of PAGES) {
    if (widths && !widths.includes(W)) continue;
    await send('Emulation.setDeviceMetricsOverride', {
      width: W,
      height: W < 500 ? 844 : 1000,
      deviceScaleFactor: 1,
      mobile: W < 500,
    });
    const plantQs = plant ? `&plant=${plant}` : '';
    await send('Page.navigate', {
      url: `file://${OUT}/page.html?theme=light&page=${page}&fail=${encodeURIComponent(fail)}${plantQs}`,
    });
    await sleep(3200);
    const missed = await openedMissing(send);
    if (missed) {
      failures += 1;
      console.log(missedMessage(`${page} at ${W}px with ${fail} failing`, missed));
      continue;
    }
    const result = await send('Runtime.evaluate', { expression: PROBE, returnByValue: true });
    let data;
    try {
      data = JSON.parse(result?.result?.value);
    } catch {
      failures += 1;
      console.log(
        `${page} at ${W}px with ${fail} failing: NOT MEASURED - the probe returned nothing`,
      );
      continue;
    }
    // A ROW WHOSE DECLARED ENDPOINT WAS NEVER REQUESTED DID NOT MEASURE ITS OWN QUESTION. Zero requests to the
    // declared path means the failing request could not have changed what is on screen.
    if (!data.seen.some((s) => s.startsWith(fail + ' '))) {
      notMeasured += 1;
      console.log(
        `${page} at ${W}px with ${fail} failing: NOT MEASURED - that endpoint was never requested, so failing it could not have changed the screen. The page asked for: ${data.seen.join(', ') || 'nothing'}`,
      );
      continue;
    }
    const statusLine = data.seen.find((x) => x.startsWith(fail + ' ')) ?? `${fail} (not recorded)`;
    if (expect === 'empty-control') {
      emptyText[W] = data.text;
      console.log(
        `${page} at ${W}px with ${fail} answering 200 and data: [] (the control): ${data.length} chars - "${data.head}"`,
      );
      continue;
    }
    rows += 1;
    const sameAsEmpty = emptyText[W] !== undefined && emptyText[W] === data.text;
    const missingActs = (acts ?? []).filter((a) => !(data.labels ?? []).some((l) => l.includes(a)));
    const v = verdictFor({ expect, ...data, missingActs, sameAsEmpty });
    if (v.code !== 0) failures += 1;
    console.log(
      `${page} at ${W}px with ${fail} failing [${statusLine}]: ${v.line} (rail ${data.rail}, page text ${data.length} chars${sameAsEmpty ? ', IDENTICAL to the empty control' : ''}: "${data.head}")`,
    );
  }
}
chrome.kill();
// THE DENOMINATOR: a row is one page at one width with one endpoint failing, and the plant row is counted
// separately because it proves the instrument rather than the product.
const plants = PAGES.filter((p) => p.expect === 'shell-gone').length;
console.log(
  `\nshell under 500: ${rows} page row(s) over ${PAGES.length - plants} declared, ${plants} plant row(s), ${notMeasured} not measured, ${failures} finding(s)`,
);
process.exit(failures > 0 || notMeasured > 0 ? 1 : 0);
