// Numeral-system gate: one screen writes its numbers in one system.
//
// The defect this exists for: the cashier header printed «الورديات: 1» beside a counter picker reading
// «كاشير ١» - a Western digit and an Arabic-Indic one on one line, in one header, about the same
// subject (seat 1, round 12). Neither was wrong on its own, which is why no check caught the pair: the
// count was interpolated raw and the label was fixture data, and nothing compared them.
//
// The product's convention is Western digits everywhere (format.ts pins every formatter to nu-latn, and
// text.ts carries a transliterator for the names that arrive with Arabic-Indic ones). So the assertion
// is on the RENDERED text of the two screens this round is about, not on a source file: it fails on any
// Arabic-Indic digit a reader can see, whatever put it there - a raw interpolation, a fixture, a label.
//
// --plant writes an Arabic-Indic digit into the page's own heading, so the scan has something to find.
// A gate that cannot see a digit it was just handed is a gate that would pass the defect.
//
// Usage: node harness/check-numerals.mjs [--widths 1440,390] [--plant]
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';

import { assertFreshBundle } from './bundle-fresh.mjs';
import { attachFetch } from './net.mjs';

const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
if (!existsSync(`${OUT}/page.html`)) throw new Error('run render.mjs first to build the bundle');
assertFreshBundle();

const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = argv.indexOf(flag);
  return at === -1 ? fallback : argv[at + 1];
};
const WIDTHS = value('--widths', '1440,390').split(',').map(Number);
const plant = argv.includes('--plant');
const plantSelect = argv.includes('--plant-select');
let plantedNote = '';

// The two screens of this round, in the states that carry the most numbers: the closed drawer with the
// Z cards, and the reports sales tab over a month at the seven-figure fixture.
const PAGES = [
  ['cashier', 'page=cashier'],
  ['reports', 'page=reports&query=seven&range=30&tab=sales'],
];
const THEMES = ['light', 'dark'];

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PORT = 9800 + Math.floor(Math.random() * 90);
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

// VISIBLE TEXT ONLY, AND WITH ITS CONTEXT. A hidden node, an aria-label or an option list is not what a
// reader compares; the hit has to come with the sentence it sits in, or the report is a codepoint.
const SCAN = `(() => {
  const seen = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = node.nodeValue || '';
    if (!/[\\u0660-\\u0669\\u06F0-\\u06F9]/.test(text)) continue;
    const el = node.parentElement;
    if (!el) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 && rect.height === 0) continue;
    const style = getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none' || style.opacity === '0') continue;
    seen.push({
      text: text.trim().slice(0, 80),
      context: (el.parentElement?.textContent || '').trim().slice(0, 120),
      tag: el.tagName.toLowerCase(),
    });
  }
  // A CLOSED SELECT'S TEXT IS ITS OPTIONS. The scan above walks text nodes with a box, and an <option>
  // inside a closed <select> has none - so the till picker that reads «كاشير ١ (T1)» on the screen was
  // invisible to this gate, and it passed the very control it was written for (found by the parent at 1:1
  // after the gate had called the frame clean). A select's visible text is its chosen option, and the rest
  // of its options are one press away, so they are all read here.
  for (const select of document.querySelectorAll('select')) {
    const rect = select.getBoundingClientRect();
    if (rect.width === 0 && rect.height === 0) continue;
    const style = getComputedStyle(select);
    if (style.visibility === 'hidden' || style.display === 'none') continue;
    for (const option of select.options) {
      const text = option.textContent || '';
      if (!/[\u0660-\u0669\u06F0-\u06F9]/.test(text)) continue;
      seen.push({
        text: text.trim().slice(0, 80),
        context: 'select#' + (select.id || '(no id)') + ': ' + text.trim().slice(0, 60),
        tag: 'option',
      });
    }
  }
  return JSON.stringify({ ok: true, hits: seen, sample: document.body.innerText.trim().slice(0, 40) });
})()`;

let failures = 0;
let measured = 0;
for (const [name, query] of PAGES) {
  for (const theme of THEMES) {
    for (const width of WIDTHS) {
      const height = width < 500 ? 1000 : 2400;
      await send('Emulation.setDeviceMetricsOverride', {
        width,
        height,
        deviceScaleFactor: 1,
        mobile: width < 500,
      });
      await send('Page.navigate', { url: `file://${OUT}/page.html?theme=${theme}&${query}` });
      await sleep(name === 'reports' ? 2800 : 2400);
      if (plant) {
        // The plant goes in the page's first heading - the same line the real defect was on.
        await evaluate(`(() => {
          const heading = document.querySelector('main h1, h1, h2');
          if (!heading) return 'no heading';
          heading.appendChild(document.createTextNode(' ١'));
          return 'planted';
        })()`);
        await sleep(200);
      }
      // THE SELECT PATH HAS ITS OWN PLANT. The heading plant is caught by the text-node walk, so it cannot
      // show that a closed select is read at all - and a closed select is exactly what this gate missed
      // while calling the till picker clean. This corrupts the option's own text and nothing else.
      if (plantSelect) {
        const plantedSelect = await evaluate(`(() => {
          // THE FIRST SELECT WITH A DIGIT IN IT, not the first select on the page: the branch picker is
          // first and holds no figure, so planting there changed nothing and the gate "failed to catch"
          // a digit it was never given.
          const select = [...document.querySelectorAll('select')].find((s) =>
            [...s.options].some((o) => /[0-9]/.test(o.textContent || '')),
          );
          if (!select) return 'no select with a digit';
          const option = [...select.options].find((o) => /[0-9]/.test(o.textContent || ''));
          option.textContent = option.textContent.replace(/[0-9]/, '١');
          return option.textContent;
        })()`);
        await sleep(200);
        plantedNote = String(plantedSelect);
      }
      const result = JSON.parse(await evaluate(SCAN));
      measured += 1;
      const hits = result.hits ?? [];
      // A SCREEN WITH NO DIGIT-BEARING SELECT IS NOT A FAILED PLANT. The reports page has no such control,
      // and counting it as "not caught" would make the plant look broken on a screen where it cannot apply.
      if (plantSelect && plantedNote === 'no select with a digit') {
        console.log(`${name}/${theme}/${width}: no select with a digit on this screen - plant not applicable`);
        continue;
      }
      const bad = plant || plantSelect ? hits.length === 0 : hits.length > 0;
      if (bad) failures += 1;
      console.log(
        `${name}/${theme}/${width}: ${
          bad
            ? plant || plantSelect
              ? 'NOT CAUGHT - the planted digit was not seen'
              : `FAIL - ${hits.length} Arabic-Indic digit(s) visible`
            : plant
              ? `planted digit caught (${hits[0]?.context ?? ''})`
              : 'one numeral system'
        }`,
      );
      if (!plant && hits.length > 0) {
        for (const hit of hits.slice(0, 5)) {
          console.log(`    «${hit.text}» in <${hit.tag}> - context: ${hit.context}`);
        }
      }
    }
  }
}
ws.close();
chrome.kill('SIGKILL');
console.log(
  `${measured} screen(s) scanned, ${failures} failure(s)` +
    (plant ? ' (plant run: every screen must catch its own digit)' : ''),
);
process.exit(failures > 0 ? 1 : 0);
