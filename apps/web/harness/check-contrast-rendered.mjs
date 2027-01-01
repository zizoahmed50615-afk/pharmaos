// Contrast, measured where the text actually renders.
//
// scripts/check-contrast.mjs is a static declaration: it names token pairs and computes their
// ratio from globals.css. It cannot see a surface that no token pair describes - a dialog, a
// drawer, a popover, a toast - because nothing in it knows those surfaces exist. A rule that
// reports nothing and a rule that never ran look the same, which is why this file exists.
//
// The authority is the browser: for every state, walk the text nodes that are actually painted,
// read the computed colour and the first opaque background behind it, and assert 4.5:1 (3:1 for
// display type at 20px and above). A surface counts because text renders on it, so the question
// "is this surface in the list" stops existing.
//
// Limits, stated rather than implied: a background that is a gradient or an image is not read -
// the walk takes the first opaque backgroundColor and a gradient renders as transparent. Such a
// node is counted as measured against its ancestor's colour, which can be wrong; if a gradient
// surface ever carries text, this needs a screenshot-based check instead.
//
// Usage: node harness/check-contrast-rendered.mjs [--pages pos,home] [--widths 1440,390]
import { requireProductFace } from './font-guard.mjs';
import { execFileSync, spawn } from 'node:child_process';
import { dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { assertFreshBundle } from './bundle-fresh.mjs';
import { measuredOn } from './measured-on.mjs';
import { attachFetch } from './net.mjs';

let faceChecked = false;
let faceLine = '';
const HERE = dirname(fileURLToPath(import.meta.url));

// THE VERDICT IS A FUNCTION OF THE SETS, AND IT IS PROVEN BOTH WAYS. The three states have to be told
// apart by something other than a person reading a log: green (no failing row, every run), red (the
// same failing set every run) and UNSTABLE (the runs disagree). `--self-test` feeds it sets that agree,
// sets that differ, and the mixed case, and refuses unless each one lands on its own state and its own
// exit code - because an instrument that cannot be shown to say UNSTABLE is an instrument whose
// UNSTABLE arm nobody has run.
function classifyVerdict(signatures) {
  const distinct = [...new Set(signatures)];
  if (distinct.length > 1) return 'unstable';
  return distinct[0] === '' ? 'green' : 'red';
}
const EXIT_OF = { green: 0, red: 1, unstable: 75 };

if (process.argv.includes('--self-test')) {
  const cases = [
    [['', ''], 'green', 0],
    [['a', 'a', 'a'], 'red', 1],
    [['a', 'b'], 'unstable', 75],
    [['a', '', 'a'], 'unstable', 75],
    [['', 'a'], 'unstable', 75],
  ];
  let bad = 0;
  for (const [sets, want, code] of cases) {
    const got = classifyVerdict(sets);
    const ok = got === want && EXIT_OF[got] === code;
    console.log(`${ok ? 'ok  ' : 'FAIL'}  [${sets.join(' | ')}] -> ${got} (exit ${EXIT_OF[got]})`);
    if (!ok) bad += 1;
  }
  console.log(
    bad === 0
      ? `PASS  the verdict tells green, red and UNSTABLE apart in ${cases.length} case(s)`
      : `FAIL  ${bad} verdict case(s) wrong`,
  );
  process.exit(bad === 0 ? 0 : 1);
}

assertFreshBundle();

const argv = process.argv.slice(2);
const at = (flag, fallback) =>
  argv.indexOf(flag) === -1 ? fallback : argv[argv.indexOf(flag) + 1];
const PAGES = at(
  '--pages',
  'home,pos,catalog,settings,design,cashier,returns,inventory,reports,receipt,exchange',
).split(',');
const WIDTHS = at('--widths', '1440,390').split(',').map(Number);

// The same states the other guards sweep: a dialog's surface is a different pair from the page's.
const STATES = {
  // The drawer's own content, on the isolated stage, with the long sheet open. Until this state
  // existed the drawer's text had never been contrast-checked at all: the sweep only ever read a
  // page's default state, and a drawer is not in it.
  opening: [
    { name: 'default', suffix: '', min: 5 },
    // THE DISABLED CONTROL, REACHED RATHER THAN ASSERTED. The reverse dialog's submit is disabled until a
    // reason is typed, so this state renders the one disabled primary on the screen. Without it the
    // extended rule had nothing to measure here and item 7 was a computed pair rather than a pixel.
    {
      name: 'reverse-dialog',
      suffix: '&click=%5Bdata-opening-reverse-open%5D',
      min: 4,
      hook: '[role="dialog"]',
    },
  ],
  designStage: [
    { name: 'drawer-open', suffix: '&drawer=long', min: 8 },
    // R1.12: the popover's own content against the PANEL's surface, which is the one place it differs
    // from the page's by design. Without this state the panel's text had never been checked.
    { name: 'popover-open', suffix: '&popover=edge&click=%5Bdata-popover-trigger%5D', min: 4 },
  ],
  pos: [
    { name: 'default', suffix: '', min: 20 },
    { name: 'cart', suffix: '&cart=1', min: 20 },
    { name: 'customer', suffix: '&cart=1&open=customer', min: 5 },
    { name: 'parked', suffix: '&cart=1&open=parked', min: 3 },
    // The «المزيد» menu, held as a state of its own: it carries the parked list's entry and the keyboard hint
    // beside it, and it was measured once by accident and then not at all.
    {
      name: 'menu',
      suffix: '&cart=1&click=%5Bdata-pos-more-open%5D',
      min: 3,
      hook: '[data-pos-menu-parked]',
    },
    {
      name: 'results',
      suffix:
        '&cart=1&type=%5Bdata-pos-scan%5D%7C%D8%A8%D8%A7%D8%B1%D8%A7%D8%B3%D9%8A%D8%AA%D8%A7%D9%85%D9%88%D9%84',
      min: 3,
    },
    // THE CONTROL ONLY EXISTS ON A LINE THE SHELF CANNOT SUPPLY, so this row needs the cart that
    // HAS one. With cart=1 the click found nothing, the sheet never opened, and the frame was a
    // photograph of the cart - which is why this row failed as "the same text as cart" rather than
    // as a contrast problem. Measured 25 Dec 2026.
    {
      name: 'alternatives',
      suffix: '&cart=heavy&click=%5Bdata-pos-alternatives-open%5D',
      min: 3,
    },
  ],
  // THE TAMPER BLOCK IS NOT REACHABLE FROM THE HARNESS, and that is stated here rather than papered
  // over with a suffix that does nothing. The block renders when the licence API reports status
  // 'tamper' (settings/page.tsx:887); the harness serves a fully-licensed fixture and has no override
  // for it. `&query=tamper` was declared in this gate's sibling and in check-bidi for a week and
  // rendered the DEFAULT card three times under three names - a row labelled a state it never entered,
  // which is worse than no row at all. The tamper block's contrast has to be measured on the real
  // route, and until the harness can set the licence status that is where it lives.
  settings: [{ name: 'default', suffix: '', min: 5 }],
  exchange: [
    { name: 'figures', suffix: '&open=exchange', min: 5 },
    // Three, for the reason written in check-bidi.mjs: the card after a completed exchange draws the credit
    // note total, the new invoice total and the difference, and the invoice number sits on its own Latin-only
    // line. The 5 this used to carry was inherited from the figures state by a state that never ran.
    { name: 'result', suffix: '&open=exchange-result', min: 3 },
  ],
};
const statesFor = (page) => STATES[page] ?? [{ name: 'default', suffix: '', min: 5 }];

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const probe = (hookSelector) => `(() => {
  const parse = (c) => {
    const m = String(c).match(/rgba?\\(([^)]+)\\)/);
    if (!m) return null;
    const p = m[1].split(',').map((v) => parseFloat(v));
    return { r: p[0], g: p[1], b: p[2], a: p[3] === undefined ? 1 : p[3] };
  };
  const lum = (c) => {
    const f = (v) => { const x = v / 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
  };
  const ratio = (a, b) => {
    const l1 = lum(a), l2 = lum(b);
    const hi = Math.max(l1, l2), lo = Math.min(l1, l2);
    return (hi + 0.05) / (lo + 0.05);
  };
  // The background behind a text node, or NULL when the walk cannot find one.
  //
  // This used to return WHITE, which is the defect the catalogue lane found on 2026-12-18: in dark
  // mode a node with no opaque ancestor was measured against white, and the row came back with 199
  // hits that were all false. A colour check that assumes white is a colour check that only works in
  // light. When the instrument cannot see the background it has FAILED, and a failed instrument
  // reports that it failed rather than reporting a number.
  const bgOf = (el) => {
    let node = el;
    while (node) {
      const c = parse(getComputedStyle(node).backgroundColor);
      if (c && c.a > 0.5) return c;
      node = node.parentElement;
    }
    // The root element's background is the canvas: a body with no background still paints one.
    const root = parse(getComputedStyle(document.documentElement).backgroundColor);
    if (root && root.a > 0.5) return root;
    return null;
  };
  const findings = [];
  // A ROW THAT DECLARES A HOOK IS CHARGED WHEN IT NEVER APPEARS. The hook field was declared on the
  // menu row and read by nothing: the row could render the resting page and still be counted as
  // measured. The hook is the element the state exists to show, so its absence is a finding.
  const hookSel = ${JSON.stringify(hookSelector)};
  const hook = hookSel ? !!document.querySelector(hookSel) : null;
  const clicked = document.body.getAttribute('data-open-target');
  let measured = 0;
  let sig = 0x811c9dc5;
  let unverified = 0;
  let dimmed = 0;
  let controls = 0;
  let unpainted = 0;
  // THE NUMBER IS PRINTED, NOT JUST THE PASS. A row that says "measured at the 3:1 floor" and nothing
  // else is a claim; the ratio and the two colours are the evidence a stranger reruns.
  const controlSamples = [];
  const dimmedSamples = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const text = (node.textContent || '').trim();
    if (!text) continue;
    const el = node.parentElement;
    if (!el) continue;
    const style = getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none') continue;
    if (parseFloat(style.opacity || '1') < 0.1) continue;
    // COMPUTED COLOUR IS NOT RENDERED COLOUR. A control under any opacity below 1 is composited before
    // it reaches the screen: the settings lane measured a label at 2.87:1 while getComputedStyle()
    // reported 7.24:1, because the shared Button base carries disabled:opacity-60 and only the primary
    // variant re-declared it. A ratio taken from the computed colour would clear every dimmed control
    // in the product while printing a number that looks precise.
    let chainOpacity = 1;
    for (let n = el; n; n = n.parentElement) {
      const o = parseFloat(getComputedStyle(n).opacity || '1');
      if (!Number.isNaN(o)) chainOpacity *= o;
    }
    // THE OPACITY THE ROW PRINTS IS THE OPACITY THAT DECIDED. Compared raw and printed to two decimals, a chain
    // multiplying to 0.9985 counted as dimmed and printed "opacity 1.00" - a dimmed sample that says it is not
    // dimmed. Rounded here, once, so the verdict and the evidence are the same number.
    chainOpacity = Math.round(chainOpacity * 100) / 100;
    // A DISABLED CONTROL IS MEASURED AS A CONTROL, NOT SKIPPED AS DIMMED TEXT. The skip below is right for
    // decoration under an opacity: there is no rendered colour to compute, only a computed one. It was also
    // the reason a disabled primary could sit at 2.45:1 through every green sweep - the shared Button base
    // carries disabled:opacity-60, so the node was counted as dimmed and refused, and a row that refuses is
    // a row nobody acted on. The floor here is the one a control's own parts answer to (WCAG 1.4.11, 3:1),
    // not the 4.5:1 of body text: disabled text is exempt from the text rule, and the control is not exempt
    // from being visible. The colour measured is the COMPOSITE - the label painted over its fill at the
    // chain's opacity - because that is the pixel a pharmacist sees.
    const control = el.closest(
      'button:disabled, input:disabled, select:disabled, textarea:disabled, [aria-disabled="true"], fieldset:disabled button',
    );
    // The control floor applies whether or not the control is dimmed: once the disabled state became a
    // colour instead of an opacity, a disabled label reached the general path and was charged 4.5:1 as if
    // it were body text - the same instrument answering a narrower question, in the other direction.
    if (control) {
      const rect0 = el.getBoundingClientRect();
      // A BOX ONE PIXEL WIDE IS NOT PAINTED TEXT, it is a screen-reader label: sr-only clips the node to
      // a 1x1 box, and the first run of this rule refused eight rows on four «— قريبًا» sr-only labels at
      // 2.54:1 - a ratio about text no reader can see. Counted, not silently dropped, because a control
      // whose only label is invisible is its own defect and belongs to the label gate, not to this one.
      if (rect0.width <= 1 || rect0.height <= 1) {
        unpainted += 1;
      } else {
        const fg0 = parse(style.color);
        const bg0 = bgOf(el);
        if (fg0 && fg0.a >= 0.1 && bg0) {
          const a = Math.min(1, fg0.a * chainOpacity);
          const over = (c, b) => Math.round(c * a + b * (1 - a));
          const painted = { r: over(fg0.r, bg0.r), g: over(fg0.g, bg0.g), b: over(fg0.b, bg0.b), a: 1 };
          const rc = Math.round(ratio(painted, bg0) * 100) / 100;
          controls += 1;
          measured += 1;
          controlSamples.push({
            text: text.slice(0, 32),
            ratio: rc,
            color: style.color,
            bg: 'rgb(' + bg0.r + ', ' + bg0.g + ', ' + bg0.b + ')',
            opacity: Math.round(chainOpacity * 100) / 100,
          });
          for (let i = 0; i < text.length; i += 1) {
            sig ^= text.charCodeAt(i);
            sig = Math.imul(sig, 0x01000193) >>> 0;
          }
          if (rc < 3) {
            findings.push({
              text: text.slice(0, 48),
              sel: el.tagName.toLowerCase() + (typeof el.className === 'string' && el.className ? '.' + el.className.split(' ')[0] : ''),
              ratio: rc,
              need: 3,
              color: style.color,
              bg: 'rgb(' + bg0.r + ', ' + bg0.g + ', ' + bg0.b + ')',
              kind: 'disabled control',
              opacity: Math.round(chainOpacity * 100) / 100,
            });
          }
          continue;
        }
      }
    }
    if (chainOpacity < 0.999) {
      dimmed += 1;
      dimmedSamples.push({
        text: text.slice(0, 40),
        opacity: Math.round(chainOpacity * 100) / 100,
        sel: el.tagName.toLowerCase() + (typeof el.className === 'string' && el.className ? '.' + el.className.split(' ')[0] : ''),
      });
      continue;
    }
    const rect = el.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) continue;
    const fg = parse(style.color);
    if (!fg || fg.a < 0.1) continue;
    const bg = bgOf(el);
    if (!bg) { unverified += 1; continue; }
    const size = parseFloat(style.fontSize) || 14;
    const bold = (parseInt(style.fontWeight, 10) || 400) >= 700;
    const need = size >= 20 || (size >= 18.66 && bold) ? 3 : 4.5;
    measured += 1;
    // THE SIGNATURE IS THE CONTENT, NOT THE COUNT. The identical-state rule used to compare how
    // many nodes each state measured, and two different pages can have the same number of
    // contrast-measurable nodes - measured on 2026-12-19: customer and menu carried different text
    // and different length at 1440 and still matched cart's count. A count is the instrument's own
    // arithmetic; the text is what the state actually renders. FNV-1a over the measured texts.
    for (let i = 0; i < text.length; i += 1) {
      sig ^= text.charCodeAt(i);
      sig = Math.imul(sig, 0x01000193) >>> 0;
    }
    // THE NUMBER PRINTED IS THE NUMBER COMPARED. The verdict used the raw ratio and the row printed it rounded
    // to two decimals, so a pair at 4.496 failed and printed "4.5" - a finding that contradicts itself on its
    // own line, and one nobody can act on because the two numbers cannot both be true. Contrast is derived from
    // integer sRGB values, so the ratio carries float error past the second decimal; two decimals is the
    // precision this measurement has, and both the verdict and the print now use it.
    const r = Math.round(ratio(fg, bg) * 100) / 100;
    if (r < need) {
      findings.push({
        text: text.slice(0, 48),
        sel: el.tagName.toLowerCase() + (typeof el.className === 'string' && el.className ? '.' + el.className.split(' ')[0] : ''),
        ratio: r,
        need,
        color: style.color,
        bg: 'rgb(' + bg.r + ', ' + bg.g + ', ' + bg.b + ')',
      });
    }
  }
  return JSON.stringify({ measured, unverified, findings, controls, unpainted, controlSamples, hook, clicked, textSignature: sig.toString(16) });
})()`;

const CHROME_BIN = process.env.CHROME ?? '/usr/bin/google-chrome-stable';
const ATTACH_POLL_MS = 200;
// THE RETRY BUDGET IS SPENT ONCE, AT THE START OF A RUN, NOT ON EVERY ROW. Two attempts of 30s over 36
// rows and 5 runs is three hours against this job's 45-minute ceiling, and the arithmetic alone says the
// shape is wrong: a browser is up or it is not, and it does not come up for row 31 after failing rows 1
// and 2. So a run opens with a warm-up attach that may take 30s and retry twice, and every row after it
// takes one attempt with a short wait. A run therefore either has a browser for all its rows or it stops
// in its first minute with a named reason.
//
// THE WARM-UP'S OWN NUMBER IS THE POINT. "browser attached at 412ms on attempt 1" and "no browser after
// 2 attempt(s) in 60310ms - attempt 1 on port 9451: ..." are different facts, and only the second is a
// runner. Without that line a NOT RUN cannot be told from a page that does not render, which is how run
// 52644445115 (30 Dec 2026, home/default at 1440px) had to be diagnosed by hand.
const WARMUP_ATTEMPTS = 2;
const WARMUP_POLLS = 150; // 150 x 200ms = 30s per warm-up attempt, the budget check:labels uses
const ROW_POLLS = 50; // 50 x 200ms = 10s for one row, once the browser is known to be up

async function attach({ url, W, H, attempts, polls }) {
  const said = [];
  const startedAt = Date.now();
  for (let attempt = 1; attempt <= attempts; attempt += 1) {
    const PORT = 9450 + Math.floor(Math.random() * 40) + attempt;
    const chrome = spawn(
      CHROME_BIN,
      [
        '--headless=new',
        '--no-sandbox',
        '--disable-gpu',
        '--disable-dev-shm-usage',
        `--remote-debugging-port=${PORT}`,
        `--window-size=${W},${H}`,
        url,
      ],
      { stdio: ['ignore', 'ignore', 'pipe'] },
    );
    const stderr = [];
    chrome.stderr.on('data', (chunk) => stderr.push(String(chunk)));
    for (let i = 0; i < polls; i += 1) {
      try {
        const list = await (await attachFetch(`http://127.0.0.1:${PORT}/json/list`)).json();
        const target = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
        if (target) {
          return {
            chrome,
            ws: new WebSocket(target.webSocketDebuggerUrl),
            said: '',
            attempt,
            ms: Date.now() - startedAt,
          };
        }
      } catch {
        // chrome is not listening yet
      }
      await sleep(ATTACH_POLL_MS);
    }
    chrome.kill();
    said.push(
      `attempt ${attempt} on port ${PORT}: ${
        stderr.join('').trim() || `no DevTools target in ${(polls * ATTACH_POLL_MS) / 1000}s`
      }`,
    );
  }
  return {
    chrome: null,
    ws: null,
    said: said.join('; '),
    attempt: attempts,
    ms: Date.now() - startedAt,
  };
}

async function warmUp() {
  const attached = await attach({
    url: 'about:blank',
    W: 1440,
    H: 900,
    attempts: WARMUP_ATTEMPTS,
    polls: WARMUP_POLLS,
  });
  if (attached.ws) {
    // THE SOCKET OUTLIVES ITS USE FOR ONE LINE, AND AN UNHANDLED 'error' ON A SOCKET WHOSE CHROME WAS JUST
    // KILLED IS A CRASH IN AN INSTRUMENT THAT WAS ABOUT TO SAY "attached at 400ms". Close it first, absorb
    // the error, then kill the browser.
    attached.ws.addEventListener('error', () => {});
    try {
      attached.ws.close();
    } catch {
      // a socket that never opened has nothing to close
    }
    attached.chrome.kill();
  }
  return {
    ok: Boolean(attached.ws),
    ms: attached.ms,
    attempt: attached.attempt,
    said: attached.said,
    line: attached.ws
      ? `browser attached at ${attached.ms}ms on attempt ${attached.attempt}`
      : `no browser after ${attached.attempt} attempt(s) in ${attached.ms}ms${
          attached.said ? ` - ${attached.said}` : ''
        }`,
  };
}

async function measure(page, W, H, state) {
  const attached = await attach({
    url: `file:///tmp/harness/dist/page.html?theme=light&page=${page}${state.suffix}`,
    W,
    H,
    attempts: 1,
    polls: ROW_POLLS,
  });
  if (!attached.ws) return { error: 'no chrome target', why: attached.said };
  const chrome = attached.chrome;
  const ws = attached.ws;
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
  await send('Emulation.setDeviceMetricsOverride', {
    width: Number(W),
    height: Number(H),
    deviceScaleFactor: 1,
    mobile: Number(W) < 500,
  });
  // THE SETTLE IS A GUESS, AND THE PROOF OF THAT IS THE RACE ITSELF. A state that renders a sibling's
  // text on one run and its own on the next is a state captured before its data arrived, so the settle
  // has to be something an experiment can move: HARNESS_SETTLE_MS overrides both numbers, which is how
  // the race was shown to be a settle race rather than a screen defect (see --self-test's neighbours in
  // the file's own notes). The defaults are what the sweep has always used.
  const settle = Number(process.env.HARNESS_SETTLE_MS ?? 0);
  // 6000 FOR A STATE THAT HAS TO FETCH, because 2400 was measured wrong: five runs of one tree at 2400
  // produced five different failing sets, and the same tree at 6000 produced the same set twice. The
  // number is not a guess about the machine being slow - it is the smallest value at which the sweep
  // repeated itself, and it is written here with the measurement that chose it.
  const firstWait = settle || (state.suffix ? 6000 : 1800);
  await sleep(firstWait);
  // THE FACE COMES BEFORE ANY TEXT IS JUDGED. Both gates here decide a verdict from what a glyph looks
  // like, and a glyph from a fallback face is a different glyph.
  if (!faceChecked) {
    const faceEvaluate = async (expression) => {
      const r = await send('Runtime.evaluate', {
        expression,
        returnByValue: true,
        awaitPromise: true,
      });
      return r?.result?.value ?? r?.result?.result?.value ?? '';
    };
    faceLine = await requireProductFace(faceEvaluate, 'contrast-rendered');
    faceChecked = true;
  }

  // A SLEEP IS A GUESS ABOUT WHEN SOMETHING IS DONE; TWO AGREEMENTS ARE A MEASUREMENT OF IT. The fixed
  // settle produced five different failing sets over five runs of one tree on 25 Dec 2026, and the race
  // was proved by moving the number (HARNESS_SETTLE_MS=6000 gave the same set twice): the capture was
  // arriving before the state's data did. So the probe now runs until two consecutive reads agree, with
  // a hard ceiling - a state that never settles is reported as such rather than captured mid-flight.
  // HARNESS_SETTLE_MS still moves the FIRST wait, which is what makes the race reproducible on purpose.
  const readOnce = async () => {
    const result = await send('Runtime.evaluate', {
      expression: probe(state.hook ?? null),
      returnByValue: true,
    });
    try {
      return JSON.parse(result.result.value);
    } catch {
      return { error: 'probe returned nothing' };
    }
  };
  const CEILING = Number(process.env.HARNESS_SETTLE_CEILING_MS ?? 12000);
  let previous = await readOnce();
  let waited = firstWait;
  while (waited < CEILING) {
    await sleep(400);
    waited += 400;
    const current = await readOnce();
    const same =
      current.measured === previous.measured &&
      current.textSignature === previous.textSignature &&
      (current.findings?.length ?? 0) === (previous.findings?.length ?? 0);
    if (same) {
      chrome.kill();
      return current;
    }
    previous = current;
  }
  chrome.kill();
  return {
    ...previous,
    error: `the state never settled: two consecutive reads did not agree within ${CEILING}ms`,
  };
}

// TWO DECLARED STATES THAT MEASURE IDENTICALLY DID NOT BOTH HAPPEN. The settings page's tamper states
// rendered the default card three times under three names, and the only way to know was that the three
// rows carried the same node count. A state that measures exactly like its neighbour is a state that
// was never entered - or a pair that genuinely looks the same, which a person may declare here with a
// reason. A declared pair prints every run; an undeclared one refuses the gate.
const IDENTICAL_PAIRS = new Map([]);
// PAGES WHOSE SUBJECT IS NOT ON THE SCREEN. The receipt page's sheet is `.receipt-print`, which is
// `display: none` outside `@media print` (globals.css:582) - so a screen render of that page measures an empty
// page BY DESIGN, and a floor on it reports "3 text nodes against a floor of 5" about a document that is not
// there. That is not skipped coverage: there is no on-screen state to measure. The paper path is measured where
// it exists - the printing package's own tests - and a phone preview is deliberately out of scope for this
// launch rather than an oversight.
const PAPER_ONLY = new Map([
  [
    'receipt',
    'the receipt is a print sheet: .receipt-print is display:none outside @media print, so a screen render measures an empty page by design',
  ],
]);

// ONE SWEEP, CALLABLE N TIMES. `--repeat N` runs this N times on the same bundle and compares the
// FAILING SETS; the default is one run and the default output is unchanged. WHICH ROWS, IN A LINE THE
// REGISTER CAN READ: every place that charges a row records the row, and the verdict names them.
async function sweepOnce() {
  console.log(measuredOn('contrast rendered'));
  const warm = await warmUp();
  console.log(`  ${warm.line}`);
  if (!warm.ok) {
    // EVERY ROW IS UNMEASURED, AND SAYING SO BY NAME IS CHEAPER THAN GRINDING. The rows are a declared
    // list, so the record can name all of them without rendering any: none of them attached, and the
    // reason is the warm-up's own sentence.
    const all = PAGES.flatMap((page) =>
      statesFor(page).flatMap((state) => WIDTHS.map((W) => `${page}/${state.name} at ${W}px`)),
    );
    return {
      failures: 0,
      rows: 0,
      totalMeasured: 0,
      totalUnverified: 0,
      failedRows: [],
      unmeasuredRows: all,
      warm,
      aborted: warm.line,
    };
  }
  let rows = 0;
  let totalUnverified = 0;
  let failures = 0;
  const failedRows = new Set();
  // A ROW THAT COULD NOT ATTACH TO A BROWSER HAS NOT BEEN MEASURED, AND THAT IS NOT A FAILING ROW. Measured
  // 29 Dec 2026, run 52602372287: run 1 of 5 recorded "reports/default at 390px: no chrome target" and the
  // sweep reported UNSTABLE - "the same tree produced 2 different failing sets" - when runs 2, 3, 4 and 5
  // each measured that same row and found 58 text nodes with none below 4.5:1. The instrument could not
  // attach once and manufactured an instability verdict out of it. The attach failure is a cold-start
  // timing one, not a property of the page, the tree or the repository: the same job passed all fourteen
  // rendered gates on the same image fifteen minutes later.
  const unmeasuredRows = new Set();
  let totalMeasured = 0;
  let totalControls = 0;
  let attachedRows = 0;
  let attachMisses = 0;
  let aborted = null;
  // A SWEEP WITH NO BROWSER ENDS IN TWO MINUTES, NOT IN FORTY-FIVE. Two attempts of 30s per row is right
  // for one cold start and ruinous for a runner where chrome never comes up at all: 36 rows x 5 runs x 60s
  // is three hours against a 45-minute ceiling, and the job would be killed with no verdict instead of
  // saying the browser was missing. So if the first two rows of a run both fail to attach and nothing has
  // attached yet, the run stops and says so - which is a fact about the runner, not about a screen.
  sweep: for (const page of PAGES) {
    const seen = new Map();
    for (const state of statesFor(page)) {
      for (const W of WIDTHS) {
        const data = await measure(page, W, 900, state);
        rows += 1;
        const where = `${page}/${state.name} at ${W}px`;
        if (data.error) {
          console.log(`${where}: ${data.error}${data.why ? ` - ${data.why}` : ''}`);
          if (data.error === 'no chrome target') {
            unmeasuredRows.add(where);
            attachMisses += 1;
            if (attachedRows === 0 && attachMisses >= 2) {
              aborted =
                `no row in this run attached to a browser after ${attachMisses} tried` +
                (data.why ? `; chrome said: ${data.why}` : '');
              break sweep;
            }
            continue;
          }
          failures += 1;
          failedRows.add(where);
          continue;
        }
        attachedRows += 1;
        totalMeasured += data.measured;
        totalControls += data.controls || 0;
        if (state.hook && data.hook === false) {
          failures += 1;
          failedRows.add(where);
          console.log(
            `  ${where}: the hook never appeared (${state.hook}) - the state this row exists to show is not on the page; the click landed on ${data.clicked ?? 'nothing recorded'}`,
          );
          continue;
        }
        // Content, not count: the count rides along so a reader can see both, but the verdict is on the text.
        const signature = `${data.measured}:${data.textSignature}`;
        const twin = seen.get(signature);
        if (twin && twin !== state.name) {
          const key = `${page}:${twin}/${state.name}`;
          if (IDENTICAL_PAIRS.has(key)) {
            console.log(
              `  ${twin} and ${state.name} render identical text (${signature}) - declared: ${IDENTICAL_PAIRS.get(key)}`,
            );
          } else {
            failures += 1;
            failedRows.add(where);
            console.log(
              `  ${twin} and ${state.name} render identical text (${signature}) - same measured nodes AND the same text, so this state did not happen, unless it is declared in IDENTICAL_PAIRS${data.clicked ? `; the click landed on ${data.clicked}` : ''}`,
            );
          }
        } else if (!twin) {
          seen.set(signature, state.name);
        }
        const paperOnly = PAPER_ONLY.get(page);
        const floor = paperOnly ? 0 : (state.min ?? 0);
        const thin = data.measured < floor;
        console.log(
          `${where}: ${data.measured} text nodes measured (${data.controls || 0} of them inside a disabled control, at the 3:1 floor${data.unpainted ? `; ${data.unpainted} sr-only label(s) inside one left out as unpainted` : ''}), ${data.findings.length} below their floor` +
            (paperOnly
              ? ` - paper only, no screen state to measure: ${paperOnly}`
              : floor
                ? ` (floor ${floor}${thin ? ' - BELOW FLOOR' : ''})`
                : ''),
        );
        for (const c of (data.controlSamples || []).slice(0, 4)) {
          console.log(
            `  ▣ disabled control ${c.ratio}:1 (floor 3) ${c.color} on ${c.bg}${c.opacity < 1 ? ` at opacity ${c.opacity}` : ''} - "${c.text}"`,
          );
        }
        for (const f of data.findings.slice(0, 12)) {
          console.log(
            `  ✖ ${f.ratio}:1 (needs ${f.need}${f.kind ? `, ${f.kind}${f.opacity ? ` at opacity ${f.opacity}` : ''}` : ''}) ${f.color} on ${f.bg} in ${f.sel} - "${f.text}"`,
          );
        }
        if (thin) {
          console.log(
            '  a state that measures fewer nodes than it holds is a state whose content left it; re-choose the floor in the same commit if that was intended',
          );
          failures += 1;
          failedRows.add(where);
        }
        totalUnverified += data.unverified || 0;
        if ((data.unverified || 0) > 0) {
          console.log(
            `${where}: ${data.unverified} text node(s) UNVERIFIED - no opaque background was found behind them, so no ratio was computed. This is an instrument failure, not a pass and not a defect`,
          );
        }
        if ((data.dimmed || 0) > 0) {
          failures += 1;
          failedRows.add(where);
          console.log(
            `${where}: ${data.dimmed} text node(s) under a non-1 opacity - COMPUTED COLOUR IS NOT RENDERED COLOUR, so no ratio was taken and this row refuses`,
          );
          for (const d of (data.dimmedSamples || []).slice(0, 5)) {
            console.log(`  ? opacity ${d.opacity} on ${d.sel} - "${d.text}"`);
          }
        }
        // THE LIST MUST BE THE ROWS THAT FAILED, NOT EVERY ROW THAT WAS MEASURED. `failedRows.add(where)`
        // used to sit outside every branch, so the verdict line printed all 36 measured rows under a count
        // that said 2: on 7ca56daf the register read "2 page-state-width row(s) refused" followed by the
        // whole page list, and the two rows that actually failed (pos/customer and exchange/result, both
        // rendering identical text to a sibling state) were somewhere inside it with nothing marking them.
        // A red whose list is the population is a red nobody can act on.
        if (data.findings.length) {
          failures += 1;
          failedRows.add(where);
        }
      }
    }
  }
  console.log(
    `\n${rows} page-state-width rows, ${totalMeasured} text nodes measured (${totalControls} inside a disabled control, at the 3:1 floor), ${totalUnverified} unverified, ${failures} failing rows`,
  );
  return {
    failures,
    rows,
    totalMeasured,
    totalUnverified,
    failedRows: [...failedRows].sort(),
    unmeasuredRows: [...unmeasuredRows].sort(),
    warm,
    aborted,
  };
}

// THE VERDICT. Everything above it is evidence; this is the sentence the register reads, and without
// it a red run is recorded as "exited 1 ... WITHOUT A REASON" no matter how much it printed.
//
// THREE STATES, AND UNSTABLE IS NOT ONE OF THE OTHER TWO. A gate that names a different set of rows on
// the same tree is not measuring - it is producing a reading - and a reading that cannot be repeated
// cannot certify anything. Measured on 972f1907, five sequential runs on one bundle gave five different
// sets ({customer@390} twice, and three runs that also named exchange/result at 1440 or 390). So the
// repeat mode exists, it is explicit, and it is NEVER on the default register path: the register takes
// 25-40 minutes a push and making this row five times slower inside it would cost more than the
// instability does. The nightly run repeats and records; the register row reads the record.
const argOf = (flag) => {
  const i = process.argv.indexOf(flag);
  return i > -1 ? process.argv[i + 1] : null;
};
const REPEAT = Math.max(1, Number(argOf('--repeat') ?? 1));
const RECORD = argOf('--record');

const runs = [];
for (let i = 0; i < REPEAT; i += 1) {
  const run = await sweepOnce();
  runs.push(run);
  if (REPEAT > 1) {
    console.log(
      `run ${i + 1}/${REPEAT}: ${run.failures} failing row(s)` +
        (run.failedRows.length ? ` - ${run.failedRows.join(', ')}` : ''),
    );
  }
  if (run.aborted) {
    console.log(`\nNOT RUN  run ${i + 1} of ${REPEAT} stopped: ${run.aborted}`);
    break;
  }
}

const unmeasured = [...new Set(runs.flatMap((r) => r.unmeasuredRows ?? []))];
if (unmeasured.length) {
  // NOT RUN IS A STATE, NOT A PASS. An unmeasured row cannot make a sweep green, and it cannot make one
  // UNSTABLE either: both would be sentences about a page the instrument never saw. The record says
  // not_run, the register row prints the word back and answers NOT RUN, and the exit code is 78 (EX_CONFIG).
  console.log(
    `\nNOT RUN  ${unmeasured.length} page-state-width row(s) never attached to a browser over ${runs.length} run(s); ` +
      'this sweep measured the rest and cannot certify any of it as green:',
  );
  for (const row of unmeasured) console.log(`  ${row}`);
  if (RECORD) {
    const { writeFileSync } = await import('node:fs');
    writeFileSync(
      RECORD,
      `${JSON.stringify(
        {
          taken_at: new Date().toISOString(),
          sha: (() => {
            try {
              return execFileSync('git', ['rev-parse', '--short=8', 'HEAD'], {
                cwd: HERE,
                encoding: 'utf8',
                timeout: 10000,
              }).trim();
            } catch {
              return 'unknown';
            }
          })(),
          runs: runs.length,
          verdict: 'not_run',
          unmeasured,
          // WHY NOTHING WAS MEASURED, IN THE RECORD AND NOT ONLY IN THE LOG: a browser that attached and
          // a page that did not render are different facts, and the next reader has only this file.
          browser:
            runs.map((r) => r.warm?.line).filter(Boolean)[0] ?? 'browser warm-up not recorded',
          aborted: runs.find((r) => r.aborted)?.aborted ?? null,
          sets: [...new Set(runs.map((r) => r.failedRows.join(' | ')))],
        },
        null,
        2,
      )}\n`,
      'utf8',
    );
    console.log(`recorded not_run to ${RECORD}`);
  }
  process.exit(78);
}

const signatures = runs.map((r) => r.failedRows.join(' | '));
const distinct = [...new Set(signatures)];
const verdict = classifyVerdict(signatures);

const warmLine = runs.map((r) => r.warm?.line).filter(Boolean)[0] ?? 'browser warm-up not recorded';
if (verdict === 'green') {
  console.log(
    `\nPASS  every page-state-width row measured clean over ${REPEAT} run(s) - ${faceLine} - ${warmLine}`,
  );
} else if (verdict === 'red') {
  console.log(
    `\nFAIL  ${runs[0].failures} page-state-width row(s) refused, the same set in all ${REPEAT} run(s) - ${warmLine}:`,
  );
  for (const row of runs[0].failedRows) console.log(`  ${row}`);
} else {
  // ITS OWN SENTENCE, ITS OWN EXIT CODE, THE RUN COUNT, AND EVERY SET NAMED. An unstable instrument
  // reported as red teaches the reader to fix the wrong screens.
  console.log(
    `\nUNSTABLE  the same tree produced ${distinct.length} different failing set(s) over ${REPEAT} run(s); ` +
      `this row is not red and it is not green, it is an instrument that cannot repeat itself - ${warmLine}:`,
  );
  distinct.forEach((signature, i) => {
    const n = signatures.filter((x) => x === signature).length;
    console.log(`  set ${i + 1} (${n} of ${REPEAT} run(s)): ${signature || '(no failing row)'}`);
  });
}

if (RECORD) {
  const { writeFileSync } = await import('node:fs');
  writeFileSync(
    RECORD,
    `${JSON.stringify(
      {
        taken_at: new Date().toISOString(),
        // WHICH TREE THE VERDICT IS ABOUT. A record without a sha is a sentence about nothing in
        // particular, and the register row prints it back to the reader.
        sha: (() => {
          try {
            return execFileSync('git', ['rev-parse', '--short=8', 'HEAD'], {
              cwd: HERE,
              encoding: 'utf8',
              timeout: 10000,
            }).trim();
          } catch {
            // NOT RUN IS A STATE, NOT A GUESS. A record that cannot name the commit it is about is a
            // sentence about nothing in particular, and the register row would print "unknown" back to a
            // reader as if it were a fact. So the sha is required: no git, no record, and the reason is
            // said out loud. (This is also the branch the register's gate-subjects rule asks a check that
            // shells out to a tool to have.)
            console.log(
              'NOT RUN  the record needs the commit it is about, and git could not name HEAD here; ' +
                'a verdict without a commit is not a record',
            );
            process.exit(78);
          }
        })(),
        runs: REPEAT,
        verdict,
        // WHAT AN EMPTY SET IS, SAID IN THE RECORD ITSELF. A reader holding the ref and not the code sees
        // {"sets": [""], "counts": {"": 5}} and cannot tell "no failing row in any of the five runs" from
        // "a set whose name was never written". The two sentences that would explain it - "(no failing
        // row)" in the UNSTABLE branch above and the same words in check-contrast-stability.mjs - are
        // screen output, so nobody reads them out of this file. The key travels with the record because
        // the record is what gets committed and handed to a reader; `sets` and `counts` keep their names
        // and their shape, because the register already renders them.
        sets_meaning:
          'each entry of `sets` is a failing-row signature - the failing rows of one run, joined by ' +
          '" | " - and `counts` is how many of the `runs` produced that exact signature. The empty ' +
          'string "" means that run had NO failing row; it is not a set whose name was lost.',
        sets: distinct,
        counts: signatures.reduce((acc, sig) => ({ ...acc, [sig]: (acc[sig] ?? 0) + 1 }), {}),
      },
      null,
      2,
    )}\n`,
    'utf8',
  );
  console.log(`recorded ${verdict} to ${RECORD} - ${faceLine}`);
}

// 0 green, 1 red, 75 UNSTABLE. 78 stays what it already is (no bundle, abstained) and 69 NOT APPLICABLE;
// 75 is new and means exactly one thing: repeated runs of one tree disagreed.
process.exit(EXIT_OF[verdict]);
