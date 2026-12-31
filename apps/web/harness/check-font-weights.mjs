#!/usr/bin/env node
/**
 * A screen's content uses at most three of the four shipped weights (400, 500, 600, 700).
 *
 * The rule and its two boundary cases are in packages/ui/src/type-weight.md:
 *   - the page title is 700 on every screen, a product invariant, and does NOT count;
 *   - the wordmark is artwork and does NOT count;
 *   - 300, 800 and 900 are banned outright and are caught statically by the lint rule, not here.
 *
 * WHY A RENDERED COUNT AND NOT A GREP. `font-medium` appears 139 times in the app and that is not a
 * defect: medium is the label weight. The defect is a SCREEN that speaks in four voices, and that is a
 * property of the rendered page rather than of any one class string. So this walks the painted text and
 * counts distinct computed weights per screen.
 *
 * A page over three is a finding with the weights named and one example element each, because the useful
 * fact is which voice is the extra one.
 *
 * USAGE
 *   node harness/check-font-weights.mjs [--widths 1440,390] [--pages home,pos,...]
 */
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';

const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const i = argv.indexOf(flag);
  return i === -1 ? fallback : argv[i + 1];
};
const WIDTHS = value('--widths', '1440,390').split(',').map(Number);
const PAGES = value(
  '--pages',
  'home,pos,catalog,settings,design,cashier,returns,inventory,reports,receipt,exchange',
).split(',');
import { ledger } from './not-measured.mjs';
import { emulateForPage } from './print-only.mjs';
import { attachFetch } from './net.mjs';

const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';

if (!existsSync(`${OUT}/page.html`)) {
  console.error(
    `font-weights: REFUSING a verdict - no bundle at ${OUT}/page.html. Run \`node harness/render.mjs\` first.`,
  );
  process.exit(2);
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PORT = 9800 + Math.floor(Math.random() * 60);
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
// THE WINDOW IS A MEASUREMENT, NOT A HABIT. 90 attempts at 200ms is 18 seconds, and on 9556d1e the
// runner missed it: check:weights gave up after 18.3 s at 05:06:54Z while check:labels, in the same
// quarter of the same run, HAD a browser and refused on its version - so the binary was there and this
// gate's window was too short for a loaded runner. 300 attempts is 60 seconds, longer than a cold Chrome
// takes to open a DevTools port and short enough that a runner with no browser at all still says so
// inside the quarter's ceiling. Nothing about what this gate measures changes with the window; only how
// long it waits before it says it could not measure.
for (let i = 0; i < 300; i += 1) {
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
  // 78 IS NOT MEASURED, AND THIS LINE USED TO THROW INSTEAD. A browser that did not appear is a
  // fact about the environment, not a finding about the tree: on 31 Dec 2026 this threw "no chrome
  // target", exited 1, and the register recorded a red row for a font weight on a sha whose only
  // problem was that the runner had no DevTools target. check:labels already answers this way, and
  // the register's own comment knows the vocabulary: "78 is NOT MEASURED: the gate could not attach
  // to a browser".
  console.error(
    `NOT RUN  check:weights could not attach to a browser after 300 attempts in 60 seconds (exit 78:` +
      ` there is nothing to measure in this environment, and that is not a finding about a font weight).`,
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

const PROBE = `(() => {
  const seen = new Map();
  // THE MARKING IS COUNTED, NOT TRUSTED. This used to set a flag the moment it met the first
  // data-shout element, so a page that marked every figure data-shout would have been exempt from the
  // weight count entirely and the gate would have called it three. One line per screen is the rule, so
  // the number of marked lines is the measurement.
  const shoutEls = new Set();
  const headings = new Map();
  // CONTENT IS WHAT IS INSIDE <main>. The shell's own chrome - the navigation, the notification badge
  // count, the wordmark - appears on every page and is not a decision that page made. Counting it made
  // ten of eleven pages "over the limit" on a run where the extra weight was the same badge everywhere,
  // which is the same mistake as counting the page title.
  const root = document.querySelector('main') || document.body;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent || '').trim();
    if (!text) continue;
    const el = node.parentElement;
    if (!el) continue;
    if (el.closest('svg, script, style, [aria-hidden="true"], [data-wordmark]')) continue;
    // THE PAGE TITLE IS A ROLE, NOT CONTENT, so it does not count against the content limit - but a
    // heading that is merely IGNORED is an allowance, and an allowance hides drift. So headings are
    // measured into their own bucket and asserted against the heading weight below: a page title at
    // 600 or at 800 is a finding, which is the thing skipping it would have kept out of sight.
    const headingEl = el.closest('h1, h2, h3, h4, h5, h6');
    if (headingEl) {
      const hw = getComputedStyle(headingEl).fontWeight;
      const htag = headingEl.tagName.toLowerCase();
      const hkey = htag + ':' + hw;
      if (!headings.has(hkey)) headings.set(hkey, { tag: htag, weight: hw, count: 0, example: '' });
      const hrow = headings.get(hkey);
      hrow.count += 1;
      if (!hrow.example) hrow.example = htag + ' "' + text.slice(0, 24) + '"';
      continue;
    }
    // ONE LINE PER SCREEN MAY CARRY 700, marked rather than named in a list here: data-shout says
    // "this is the line the screen exists to make you read". More than one is a finding, because the
    // weight stops meaning anything the moment two lines claim it.
    const shoutEl = el.closest('[data-shout]');
    if (shoutEl) {
      shoutEls.add(shoutEl);
      continue;
    }
    const style = getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none' || parseFloat(style.opacity || '1') < 0.1) continue;
    const box = el.getBoundingClientRect();
    if (box.width < 1 || box.height < 1) continue;
    const w = style.fontWeight;
    if (!seen.has(w)) seen.set(w, { weight: w, count: 0, example: '', samples: [] });
    const row = seen.get(w);
    row.count += 1;
    const label = el.tagName.toLowerCase() + (typeof el.className === 'string' && el.className ? '.' + el.className.split(' ').slice(0, 2).join('.') : '');
    if (!row.example) row.example = label + ' "' + text.slice(0, 24) + '"';
    if (row.samples.length < 6 && !row.samples.some((x) => x.sel === label)) row.samples.push({ sel: label, text: text.slice(0, 28) });
  }
  return JSON.stringify({ weights: [...seen.values()].sort((a, b) => Number(a.weight) - Number(b.weight)), headings: [...headings.values()], shout: shoutEls.size });
})()`;

const plant = argv.includes('--plant');
let plantVerdict = null;
let failures = 0;
let rows = 0;
// A row that measured nothing refuses the gate; a row may be excluded only by a declaration here.
const EXCLUSIONS = new Map([
  [
    'receipt:1440',
    'the receipt is a print surface: its content is display:none on screen, so <main> carries no visible text at a screen width. Its voices are measured where it is read - the printed frame in harness/capture, and the roll formatter under check:money',
  ],
  [
    'receipt:390',
    'same surface, same reason: nothing inside <main> is visible at a screen width because the receipt only exists in print media',
  ],
]);
const unmeasured = ledger(EXCLUSIONS, 'page-width');
let notMeasured = 0;
let excludedRows = 0;
for (const width of WIDTHS) {
  for (const page of PAGES) {
    const height = width < 500 ? 844 : 1000;
    await send('Emulation.setDeviceMetricsOverride', {
      width,
      height,
      deviceScaleFactor: 1,
      mobile: width < 500,
    });
    // A print-only page has no text on the display; measure it in the media it is written for.
    await emulateForPage(send, page);
    await send('Page.navigate', { url: `file://${OUT}/page.html?theme=light&page=${page}` });
    await sleep(2000);
    const result = await send('Runtime.evaluate', { expression: PROBE, returnByValue: true });
    let weights = [];
    let headings = [];
    let shout = 0;
    if (process.env.DEBUG_FW) console.log('RAW:', JSON.stringify(result).slice(0, 300));
    try {
      const parsed = JSON.parse(result.result.value);
      weights = parsed.weights ?? [];
      headings = parsed.headings ?? [];
      shout = parsed.shout ?? 0;
    } catch {
      console.log(`${page} at ${width}px: NOT MEASURED - the probe returned nothing`);
      continue;
    }
    rows += 1;
    if (weights.length === 0) {
      if (unmeasured.excluded(`${page}:${width}`)) {
        excludedRows += 1;
        console.log(`${page} at ${width}px: excluded by declaration - no text inside <main>`);
      } else {
        notMeasured += 1;
        console.log(
          `${page} at ${width}px: NOT MEASURED - no text inside <main>, so this row says nothing about the page's voices`,
        );
      }
      continue;
    }
    if (plant && page === PAGES[0]) {
      // THE PLANT: a fourth weight in <main>, injected after the clean measurement. If the count does not
      // rise, the check is measuring something other than what it says it measures.
      await send('Runtime.evaluate', {
        expression: `(() => { const m = document.querySelector('main') || document.body; const p = document.createElement('p'); p.style.fontWeight = '300'; p.textContent = 'planted weight'; p.setAttribute('data-plant', ''); m.appendChild(p); return 'planted'; })()`,
        returnByValue: true,
      });
      const after = await send('Runtime.evaluate', { expression: PROBE, returnByValue: true });
      const parsedAfter = JSON.parse(after.result.value);
      const plantedCaught = (parsedAfter.weights ?? []).length > weights.length;
      console.log(
        `PLANT ${plantedCaught ? 'CAUGHT' : 'NOT CAUGHT'}: a 300-weight node injected into <main> ${plantedCaught ? 'raised' : 'did not raise'} the count from ${weights.length} to ${(parsedAfter.weights ?? []).length}`,
      );
      plantVerdict = plantedCaught;
      // THE SECOND PLANT, because the shout exemption is the other half of the question: two marked
      // lines must be a finding, and a check that trusts the marker cannot see it.
      await send('Runtime.evaluate', {
        expression: `(() => { const m = document.querySelector('main') || document.body; for (const t of ['one','two']) { const p = document.createElement('p'); p.setAttribute('data-shout',''); p.textContent = 'planted shout ' + t; m.appendChild(p); } return 'planted'; })()`,
        returnByValue: true,
      });
      const afterShout = await send('Runtime.evaluate', { expression: PROBE, returnByValue: true });
      const parsedShout = JSON.parse(afterShout.result.value);
      const shoutCaught = (parsedShout.shout ?? 0) > 1;
      console.log(
        `PLANT ${shoutCaught ? 'CAUGHT' : 'NOT CAUGHT'}: two data-shout nodes injected into <main> ${shoutCaught ? 'raised' : 'did not raise'} the marked-line count from ${shout} to ${parsedShout.shout}`,
      );
      plantVerdict = plantVerdict && shoutCaught;
    }
    const over = weights.length > 3;
    const overShout = shout > 1;
    // HEADINGS CARRY THE HEADING WEIGHT AND NOTHING ELSE. The content limit above says nothing about
    // them, so this is the assertion that stops the exclusion from being a hole: every heading on every
    // screen is 700, and one at 600 or 800 is a finding with its example named.
    // Two levels, two weights, asserted rather than skipped: the page title (h1) is 700 on every screen and a
    // section heading (h2-h6) is 600. A title at 600 or a section at 700 is drift, and drift is what an
    // exclusion would have hidden.
    const expectedHeading = (tag) => (tag === 'h1' ? '700' : '600');
    const offWeight = headings.filter((h) => h.weight !== expectedHeading(h.tag));
    if (offWeight.length > 0) {
      console.log(
        `${page} at ${width}px: heading weight drift - ${offWeight.map((h) => `${h.tag} ${h.weight} x ${h.count} (${h.example}), expected ${expectedHeading(h.tag)}`).join(', ')}`,
      );
      failures += 1;
    }
    if (over || overShout) failures += 1;
    console.log(
      // HEADROOM, NOT ONLY PASS/FAIL. A screen at exactly three weights passes this gate and is one weight
      // away from failing it, and nothing said so: the next person adds a `font-medium` to a screen that is
      // already full and learns about the limit from a red they did not expect. Measured on cashier at 390
      // on 2026-12-19: `400(29) 500(3) 600(24)` - three, and the margin was zero.
      `${page} at ${width}px: ${weights.length} weight(s) in content - ${weights.map((w) => `${w.weight}(${w.count})`).join(' ')}${over ? '  OVER THE LIMIT OF 3' : weights.length === 3 ? '  AT THE LIMIT - one more weight crosses it' : `  headroom ${3 - weights.length}`}${overShout ? `  ${shout} MARKED SHOUTING LINES - OVER THE LIMIT OF 1` : ''}`,
    );
    if (overShout) {
      console.log(
        `    ${shout} elements carry data-shout. The weight is reserved for one line per screen; a page that marks four figures has taken it four times and the mark stops meaning anything.`,
      );
    }
    if (over) {
      for (const w of weights) {
        console.log(`    ${w.weight}  ${String(w.count).padStart(3)} x  ${w.example}`);
        for (const sample of w.samples) console.log(`         ${sample.sel}  "${sample.text}"`);
      }
      console.log(
        '    The extra voice is the finding. The page title (an h1, 700) and the wordmark do not count against content;\n  a section heading is asserted at 600 and a title at 700, so neither can drift unseen.',
      );
    }
  }
}
chrome.kill();
console.log(
  `\n${rows} page-width rows, ${notMeasured} not measured, ${excludedRows} excluded, ${failures} over the limit of three content weights`,
);
unmeasured.print();
if (notMeasured > 0)
  console.log(
    '  a not-measured row refuses the gate: it says the gate had nothing to look at on that screen',
  );
if (plant) {
  console.log(
    plantVerdict
      ? '\nPLANT PASS: the check can fail on a planted violation'
      : '\nPLANT FAIL: the check cannot be proved, so it does not pass',
  );
  process.exit(plantVerdict ? 0 : 2);
}
process.exit(failures > 0 || notMeasured > 0 ? 1 : 0);
