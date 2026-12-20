// Bidi gate: in a right-to-left line, the run that comes first in the string must be the
// run that paints first in reading order - rightmost. When it is not, a reader sees
// "12.50 ج.م" as "ج.م 12.50": the number and its currency have swapped ends, and nothing
// in the DOM says so.
//
// The rule is the browser's own layout, measured per run:
//   1. take every text node that holds both Arabic and Latin letters;
//   2. split it into script runs and get each run's rect from a Range over its characters;
//   3. in an RTL element, run[0] must sit to the RIGHT of run[last]. In LTR, to the left.
// A run that lands on the wrong side is a finding, named by its text and its rects.
//
// The plant is the point. A check that only ever says "clean" cannot be told from a check
// that is broken, so `--plant` injects two nodes that differ only in base direction: one
// correct, one with the Latin run forced to the wrong end. The gate must flag exactly the
// broken one and exit 1. If the plant is not caught, the gate exits 2 rather than claiming
// a pass it cannot prove.
//
// MEASURED PER LINE. The rule above compares runs, and a run's rect is a UNION of its
// characters: when a node wraps, the union spans every line it touches, so its centre is
// the block's centre and comparing it with a run on the last line measures nothing. That
// is exactly what happened on the settings card at 390 (17 Dec): the Arabic run wrapped,
// its union rect read x 104..319 with centre 211.5, the trailing "ETA" sat at 235..258 on
// the second line with centre 246.5, and the check called a correctly ordered sentence
// wrong - the sentence reads right-to-left to «الإلكتروني» with ETA at the trailing edge
// of its line, which is what a reader sees. With white-space: nowrap the whole sweep went
// green, which is the proof that the line break, not the order, produced the finding.
//
// So each line is judged on its own: the runs are split at every line break, and on each
// line every ADJACENT pair of runs must sit in the order the line's direction implies -
// right to left in an RTL line, left to right in an LTR one. That is stricter than the
// first-run-vs-last-run comparison it replaces, which could only see the two ends of a
// node and only when they were on one line.
//
// The same shape as the drawer-gate finding (check-field-association.mjs): an instrument
// whose model of the page is narrower than the page. There it could not see a label that
// named nothing; here it could not see a second line.
//
// The sweep, not one page. A rule enforced on one screen is a rule the next screen
// breaks, and this defect has already appeared on two of them (the POS serial field's
// Arabic hint laid out left to right, and the catalogue's English column headings).
// So the gate walks every page the harness can render, at both widths, and prints one
// row each. A row that checked nothing prints NOT MEASURED with the reason rather than
// a zero, because a zero that means "nothing was there to look at" reads as a pass.
//
// Usage: node harness/check-bidi.mjs [--widths 1440,390] [--pages home,pos,...] [--plant]
import { spawn } from 'node:child_process';
import { assertFreshBundle } from './bundle-fresh.mjs';

assertFreshBundle();
import { existsSync } from 'node:fs';

import { ledger } from './not-measured.mjs';
import { emulateForPage } from './print-only.mjs';

const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
if (!existsSync(`${OUT}/page.html`)) throw new Error('run render.mjs first to build the bundle');

const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = argv.indexOf(flag);
  return at === -1 ? fallback : argv[at + 1];
};
const WIDTHS = value('--widths', '1440,390').split(',').map(Number);
// THE LIST IS HALF THE CHECK. This default covered eleven of the twenty screens the harness can mount,
// so a mixed run on compliance, prescriptions, finance, receivables, shortages, purchases, tills, trust
// or setup was a red nobody would ever see - the same defect as a gate that is not wired in. Measured
// on 2026-12-18 when the list was widened: nine rows added, eight measured, three mixed runs checked,
// zero findings, so the widening cost a third of a minute and bought coverage of nine screens.
const PAGES = value(
  '--pages',
  'home,pos,catalog,settings,design,cashier,returns,inventory,reports,receipt,exchange,compliance,prescriptions,finance,receivables,shortages,purchases,tills,trust,setup',
).split(',');
const PLANT_PAGE = value('--plant-page', 'pos');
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

const PROBE = `(() => {
  const ARABIC = /[\\u0600-\\u06FF]/;
  const LATIN = /[A-Za-z]/;
  // A LATIN-ISH RUN FOR COVERAGE: letters OR digits. A price with its currency mixes Arabic letters with
  // Latin digits, so «31.25 ج.م» was never a mixed run - the string this file's own header uses as its
  // example was the string it could not see, and the catalogue read NOT MEASURED at 390 while the phone
  // line plainly showed a price and its currency. Kept as a SEPARATE class rather than folded into LATIN,
  // because the majority heuristic below counts Arabic against LATIN LETTERS: widening that changed which
  // plant nodes counted as "mostly Arabic" and silently disarmed the ltr/rtl plant.
  const LATINISH = /[A-Za-z0-9]/;
  const findings = [];
  let checked = 0;
  const runsOf = (text) => {
    const runs = [];
    let current = null;
    for (const ch of text) {
      const kind = ARABIC.test(ch) ? 'ar' : LATIN.test(ch) ? 'la' : 'neutral';
      if (!current || (kind !== 'neutral' && current.kind !== kind && current.kind !== 'neutral')) {
        if (current) runs.push(current);
        current = { kind: kind === 'neutral' ? 'neutral' : kind, start: 0, text: ch };
      } else {
        current.text += ch;
      }
    }
    if (current) runs.push(current);
    let at = 0;
    for (const r of runs) { r.start = at; at += r.text.length; }
    return runs;
  };
  const rectOf = (node, start, end) => {
    const range = document.createRange();
    range.setStart(node, start);
    range.setEnd(node, end);
    const b = range.getBoundingClientRect();
    return b.width > 0 && b.height > 0 ? { l: Math.round(b.left), r: Math.round(b.right), t: Math.round(b.top) } : null;
  };
  // THE UNIT IS THE LINE, NOT THE TEXT NODE - and this is only the counting half of that change.
  //
  // Counting per node made the measurement a property of the DOM rather than of the page: the POS pay
  // button read «دفع (F4)» in one text node and counted, then the shortcut moved into its own span and
  // the same line on the same screen became pure Arabic beside pure Latin, which counted as nothing.
  // Five states fell below their floors because a refactor changed the markup and not the product.
  //
  // So a line is the inline descendants of one block element, joined. A block boundary is a line break
  // for the reader and splits. Only lines that are visible and laid out are counted, and checked
  // counts LINES - which is the number every floor in this file is a floor for.
  //
  // NOT here: whether the runs on a line sit in the right order. That needs a same-visual-line test
  // first, because two boxes on different wrapped lines have no left-right relation, and it is a
  // separate change with its own plant.
  const blockOf = (node) => {
    let el = node.parentElement;
    while (el && getComputedStyle(el).display === 'inline') el = el.parentElement;
    return el;
  };
  const lineOf = new Map();
  {
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      const t = n.textContent || '';
      if (!t.trim()) continue;
      const p = n.parentElement;
      if (!p || p.closest('svg, script, style, [aria-hidden="true"]')) continue;
      const b = blockOf(n);
      if (!b) continue;
      const rec = lineOf.get(b) ?? { text: '' };
      rec.text += (rec.text ? ' ' : '') + t;
      lineOf.set(b, rec);
    }
  }
  let lineChecked = 0;
  const lineTexts = [];
  for (const [block, rec] of lineOf) {
    if (!ARABIC.test(rec.text) || !LATINISH.test(rec.text)) continue;
    const style = getComputedStyle(block);
    if (style.visibility === 'hidden' || style.display === 'none' || style.opacity === '0') continue;
    const box = block.getBoundingClientRect();
    if (box.width === 0 || box.height === 0) continue;
    lineChecked += 1;
    lineTexts.push(rec.text.trim());
  }
  checked = lineChecked;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = node.textContent || '';
    if (!ARABIC.test(text) || !LATINISH.test(text)) continue;
    const parent = node.parentElement;
    if (!parent || parent.closest('svg, script, style, [aria-hidden="true"]')) continue;
    const style = getComputedStyle(parent);
    if (style.visibility === 'hidden' || style.display === 'none' || style.opacity === '0') continue;
    const box = parent.getBoundingClientRect();
    if (box.width === 0 || box.height === 0) continue;
    const dir = style.direction;
    const runs = runsOf(text).filter((r) => r.kind !== 'neutral');
    if (runs.length < 2) continue;
    const arabicChars = [...text].filter((c) => ARABIC.test(c)).length;
    const latinChars = [...text].filter((c) => LATIN.test(c)).length;
    if (dir === 'ltr' && arabicChars > latinChars) {
      findings.push({
        text: text.trim().slice(0, 40),
        dir,
        first: runs[0].text.slice(0, 14),
        last: runs[runs.length - 1].text.slice(0, 14),
        firstRect: null,
        lastRect: null,
        where: parent.tagName.toLowerCase() + (parent.className ? '.' + String(parent.className).split(/\\s+/).slice(0, 2).join('.') : ''),
        reason: 'mostly Arabic laid out LTR, so the line reads from its end',
      });
      continue;
    }
    // Split every run at its line breaks, so a wrapped run becomes one piece per line
    // instead of a union rect that spans the block.
    const pieces = [];
    for (const r of runs) {
      let piece = null;
      for (let i = 0; i < r.text.length; i += 1) {
        const b = rectOf(node, r.start + i, r.start + i + 1);
        if (!b) continue;
        if (!piece || piece.y !== b.t) {
          piece = { y: b.t, text: '', l: b.l, r: b.r };
          pieces.push(piece);
        }
        piece.text += r.text[i];
        piece.l = Math.min(piece.l, b.l);
        piece.r = Math.max(piece.r, b.r);
      }
    }
    const lines = new Map();
    for (const piece of pieces) {
      if (!lines.has(piece.y)) lines.set(piece.y, []);
      lines.get(piece.y).push(piece);
    }
    let wrong = null;
    for (const [y, onLine] of lines) {
      for (let i = 1; i < onLine.length && !wrong; i += 1) {
        const a = onLine[i - 1];
        const b = onLine[i];
        const aCentre = (a.l + a.r) / 2;
        const bCentre = (b.l + b.r) / 2;
        const outOfOrder = dir === 'rtl' ? aCentre < bCentre - 0.5 : aCentre > bCentre + 0.5;
        if (outOfOrder) wrong = { y, a, b };
      }
      if (wrong) break;
    }
    if (wrong) {
      findings.push({
        text: text.trim().slice(0, 40),
        dir,
        first: wrong.a.text.slice(0, 14),
        last: wrong.b.text.slice(0, 14),
        firstRect: { l: wrong.a.l, r: wrong.a.r, t: wrong.y },
        lastRect: { l: wrong.b.l, r: wrong.b.r, t: wrong.y },
        where: parent.tagName.toLowerCase() + (parent.className ? '.' + String(parent.className).split(/\\s+/).slice(0, 2).join('.') : ''),
        reason: null,
      });
    }
  }
  // THE TOKEN QUESTION, with the same rule the pack runs (harness/bidi-check.mjs). The loop
  // above measures runs of LETTERS, so it never saw a file name come apart: "(.license)" broke
  // into the run "license" - in order, so it passed - while the dot painted at the wrong end,
  // and "activate-pharmaos.bat" broke at its hyphens into three runs that each read correctly.
  // A token is a run of code characters that either starts with a dot or holds a separator
  // BETWEEN alphanumerics; a sentence's own full stop is not a separator.
  const TOKEN = /\\.?[A-Za-z0-9][A-Za-z0-9._\\-\\/]*/g;
  let tokensChecked = 0;
  const twalker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = twalker.nextNode(); node; node = twalker.nextNode()) {
    const text = node.textContent || '';
    if (!text) continue;
    const parent = node.parentElement;
    if (!parent || parent.closest('svg, script, style, [aria-hidden="true"]')) continue;
    const style = getComputedStyle(parent);
    if (style.visibility === 'hidden' || style.display === 'none' || style.opacity === '0') continue;
    const box = parent.getBoundingClientRect();
    if (box.width === 0 || box.height === 0) continue;
    TOKEN.lastIndex = 0;
    let m;
    while ((m = TOKEN.exec(text)) !== null) {
      // THE TOKEN ENDS WHERE THE DATE ENDS. The pattern's character class includes a dot so that 1.2.3 and
      // .license are one token, and that also swallowed the sentence's own full stop: 05/01/2027. was tested as
      // one string, the neutral stop painted at the left edge of an RTL run, and the monotonicity test called a
      // correct date inside-out. Measured on the about mismatch state at 1440 and 390, light and dark, on
      // 2026-12-20: the ten date characters ascend 256 to 320 and the stop sits at 253, which is where an RTL
      // paragraph puts it.
      //
      // So trailing neutral full stops are dropped before the test. NOT the looser fix: permitting a final
      // neutral to sit outside the run would teach the test that any trailing character may land anywhere, which
      // is a weaker rule than the one this gate exists for. Everything inside the date stays strict.
      const token = m[0].replace(/\\.+$/, '');
      if (!token.startsWith('.') && !/[A-Za-z0-9][._\\-\\/][A-Za-z0-9]/.test(token)) continue;
      const chars = [];
      for (let i = 0; i < token.length; i += 1) {
        const b = rectOf(node, m.index + i, m.index + i + 1);
        if (b) chars.push({ ch: token[i], x: b.l, y: b.t });
      }
      if (chars.length < 2) continue;
      tokensChecked += 1;
      const sameLine = chars.every((c) => c.y === chars[0].y);
      const ascending = chars.every((c, i) => i === 0 || c.x > chars[i - 1].x - 0.5);
      if (!sameLine || !ascending) {
        findings.push({
          kind: 'token',
          text: text.trim().slice(0, 40),
          dir: style.direction,
          token,
          xs: chars.map((c) => Math.round(c.x)),
          sameLine,
          ascending,
          first: token.slice(0, 14),
          last: token.slice(-14),
          firstRect: null,
          lastRect: null,
          where: parent.tagName.toLowerCase() + (parent.className ? '.' + String(parent.className).split(/\\s+/).slice(0, 2).join('.') : ''),
          reason: 'the name reads inside-out: its leading dot painted at the wrong end of the token',
        });
      }
    }
  }
  const splitEl = document.querySelector('[data-bidi-split]');
  const splitCounted = splitEl
    ? (() => {
        const t = splitEl.textContent || '';
        const st = getComputedStyle(splitEl);
        const b = splitEl.getBoundingClientRect();
        return ARABIC.test(t) && LATINISH.test(t) && st.display !== 'none' && b.width > 0 && b.height > 0;
      })()
    : null;
  // A CONTENT SIGNATURE, NOT ONLY A COUNT. Two states of one page can carry the same number of mixed
  // lines while showing different panels - the pos cart and the pos parked list both measure 16 - so a
  // count alone refuses legitimate pairs. The signature is the measured lines themselves.
  // The signature is the whole page's visible text, not only the mixed lines: the pos cart and the pos
  // parked list share every mixed line they carry, and what separates them is a panel of Arabic-only
  // text. A signature built from the measured lines alone called them identical.
  // The whole body, not main: a dialog or a drawer can render in a portal outside main, and a state
  // whose panel lives in a portal would otherwise look identical to the state it was opened from.
  const pageText = (document.body.innerText || '').replace(/\\s+/g, ' ').trim();
  const sample = pageText.length + ':' + pageText.slice(0, 160);
  return JSON.stringify({ checked, tokensChecked, findings, splitCounted, sample });
})()`;

// The plant: two nodes that differ only in base direction. In an RTL line, "الفرع EGP
// 12.50" puts the Arabic run rightmost, which is correct. The same text inside dir="ltr"
// puts it leftmost, so the Latin run takes the reading position of the first run - the
// defect the gate exists for, made deliberately.
//
// Latin LETTERS, not digits: the probe reads nodes that contain both scripts, and a first
// version of this plant used "12.50", which is digits, so the probe skipped it and the gate
// reported "plant not caught" - the right answer for the wrong reason.
const PLANT = `(() => {
  const wrap = document.createElement('div');
  wrap.setAttribute('data-bidi-plant', '');
  wrap.style.cssText = 'position:fixed;top:0;right:0;font-size:16px';
  const good = document.createElement('p');
  good.setAttribute('dir', 'rtl');
  good.textContent = 'الفرع EGP 12.50';
  const bad = document.createElement('p');
  bad.setAttribute('dir', 'ltr');
  bad.textContent = 'الفرع EGP 12.50';
  // THE WRAP PLANT, and it is the mirror of the other two: a correct RTL sentence with a
  // trailing Latin acronym, narrow enough to wrap. Before the per-line rule this was a
  // finding - the Arabic run's union rect spanned the block and its centre landed left of
  // the acronym on the second line - and it is the exact shape of the settings card at 390.
  // It must stay CLEAN, so the plant proves both directions: the check still complains
  // about a wrong-side line, and it no longer complains about a wrapped correct one.
  // THE SPLIT PLANT: «دفع (F4)» as the product writes it now - Arabic in one span, the shortcut in
  // another. It is one line to the eye and must count as one mixed line; under the old node unit it
  // counted as nothing, which is the defect the line unit exists for.
  const split = document.createElement('p');
  split.setAttribute('dir', 'rtl');
  split.setAttribute('data-bidi-split', '');
  const splitAr = document.createElement('span');
  splitAr.textContent = 'دفع';
  const splitLa = document.createElement('span');
  splitLa.textContent = '(F4)';
  split.append(splitAr, document.createTextNode(' '), splitLa);
  wrap.append(split);
  const wrapped = document.createElement('p');
  wrapped.setAttribute('dir', 'rtl');
  wrapped.style.width = '120px';
  wrapped.textContent = 'هذا الفرع مسجل في منظومة الإيصال الإلكتروني ETA';
  // THE TOKEN PLANT, and it is the question the letter-run measurement could not ask: a file
  // name inside an RTL sentence. The first paragraph is bare, so its leading dot is neutral and
  // takes the paragraph's direction and the name renders inside-out - it MUST fire. The second is
  // the same name inside an explicit LRI/PDI island, which is the fix the string table uses - it
  // must stay clean. Two different words open the two lines so the verdict can tell them apart
  // without reading pixels.
  const tokenBad = document.createElement('p');
  tokenBad.setAttribute('dir', 'rtl');
  tokenBad.textContent = 'الأول ملف الترخيص (.license).';
  const tokenGood = document.createElement('p');
  tokenGood.setAttribute('dir', 'rtl');
  tokenGood.textContent = 'الثاني ملف الترخيص \u2066(.license)\u2069.';
  wrap.append(good, bad, wrapped, tokenBad, tokenGood);
  document.body.appendChild(wrap);
  return 'planted';
})()`;

// STATES: the page states this gate reaches, per page. The default screen is one state
// out of several, and the content most likely to be wrong - a dropdown, a dialog, a drawer,
// an expanded row - is in the states nobody navigates to. A sweep of default states reports
// a confident pass over the part of the page that was already looked at.
//
// Each entry is the query suffix the harness understands (see harness/entry.tsx). A page
// with no extra state is swept at its default and says so, rather than looking swept.
// `min` is a floor, not a target: a state that measures two runs passes today, measures one
// tomorrow and zero next week, and every one of those rows still reads as a pass unless the
// gate fails below a number somebody chose by looking at the state. Pick the floor from what
// the state actually holds AT THAT WIDTH - a 390 screen carries fewer runs than a 1440 one and
// that is not content leaving the state. A single number would have failed every POS row at
// 390, which is how a floor teaches people to ignore it.
const STATES = {
  // THE FLOORS ARE LINE COUNTS, RE-DERIVED WHEN THE UNIT CHANGED. They were node counts: pos/default
  // expected 2 mixed runs because «دفع (F4)» was one text node. The unit is now the line, inline
  // descendants joined, so the same page measures 5 at 1440 and 4 at 390 - the label that was split
  // into two spans rejoined the population. Every number below was measured on this tree, at both
  // widths, and a floor is a minimum coverage: it may rise when the unit changes and must never be
  // lowered to make a page pass.
  pos: [
    { name: 'default', suffix: '', min: { 1440: 5, 390: 4 } },
    // THE FLOORS ARE RE-BASELINED, 2026-12-19, AND THIS IS WHY. Until commit 3068b12e the probe collapsed
    // whitespace with a regex built inside a template literal, so /\s+/ reached the page as /s+/ and every run
    // count in this file was measured on text that had never been normalized. With the regex fixed the counts
    // came down by one or two on the pos and settings rows - the runs are still there, the extra "runs" the old
    // probe counted were artefacts of unnormalized whitespace. Each floor is now the measured count, so a row
    // that stops measuring still fails; the numbers are lower because the instrument is honest, not because the
    // screens got quieter.
    { name: 'cart', suffix: '&cart=1', min: { 1440: 15, 390: 14 } },
    { name: 'customer', suffix: '&cart=1&open=customer', min: { 1440: 15, 390: 14 } },
    { name: 'parked', suffix: '&cart=1&open=parked', min: { 1440: 15, 390: 14 } },
    { name: 'fullscreen', suffix: '&cart=1&open=fullscreen', min: { 1440: 15, 390: 14 } },
    // The two states the guards never reached: the scan results panel and the alternatives
    // panel, opened through the general click/type openers rather than a named state.
    {
      name: 'results',
      suffix:
        '&cart=1&type=%5Bdata-pos-scan%5D%7C%D8%A8%D8%A7%D8%B1%D8%A7%D8%B3%D9%8A%D8%AA%D8%A7%D9%85%D9%88%D9%84',
      min: { 1440: 15, 390: 14 },
    },
    {
      name: 'alternatives',
      suffix: '&cart=1&click=%5Bdata-pos-alternatives-open%5D',
      min: { 1440: 15, 390: 14 },
    },
  ],
  // The licence screen is where the file names live, and it is not the settings page's default
  // state: a sweep of "settings" alone measured the settings card and reported a pass over a
  // screen it never opened. Both tamper states are declared here for that reason.
  // The exchange screen has no resting state that shows money: an invoice has to be looked up, and
  // ?open=exchange stops with the figures on screen while ?open=exchange-result also submits. Both
  // are declared because the default state is a search box - a sweep of "exchange" alone measured a
  // form and reported a pass over the screen that prints an invoice number beside Arabic labels.
  exchange: [
    // The default state is deliberately NOT a row: it is a search box, it carries no mixed
    // Arabic/Latin run and no code token, and a row that measures nothing is a row that either
    // refuses the gate or has to be excluded. A page's states are the states that show something.
    { name: 'figures', suffix: '&open=exchange', min: { 1440: 5, 390: 5 } },
    { name: 'result', suffix: '&open=exchange-result', min: { 1440: 5, 390: 5 } },
  ],
  // The tamper block is NOT reachable from the harness: it renders when the licence API reports
  // 'tamper' and the harness serves a fully-licensed fixture with no override. `&query=tamper` measured
  // the default card three times under three names, which is a row labelled a state it never entered.
  // One row here, and the tamper block is measured on the real route until the harness can set it.
  settings: [{ name: 'default', suffix: '', min: { 1440: 11, 390: 11 } }],
  // THE ABOUT SCREEN IS SIX STATES AND THIS GATE MEASURED ONE OF THEM. It reported `about at 390px: 1 state(s)
  // - default only` and then said so itself: a state inside a dialog, drawer or expanded row is outside the
  // sample. The scorer then found the mismatch alert's date token by driving the state this gate never
  // entered, which is the population defect and the rule question in one finding - the population is fixed
  // here, and the rule is not touched until the finding line can be shot.
  // Suffixes are the harness's own: `query=` selects the fixture variant (harness/entry.tsx), `fail=` makes a
  // path answer 500, and the default state is the licensed card.
  about: [
    // FLOORS ARE MEASURED, NOT CHOSEN: each is the count this state holds at that width on 9509c231, so a row
    // that stops measuring fails instead of passing on an empty page. They may rise with the content and must
    // never be lowered to make a row pass.
    { name: 'licensed', suffix: '', min: { 1440: 10, 390: 10 } },
    { name: 'readonly', suffix: '&query=about-readonly', min: { 1440: 9, 390: 9 } },
    { name: 'expiring', suffix: '&query=about-expiring', min: { 1440: 10, 390: 10 } },
    { name: 'grace', suffix: '&query=about-grace', min: { 1440: 10, 390: 10 } },
    { name: 'mismatch', suffix: '&query=about-mismatch', min: { 1440: 10, 390: 10 } },
    { name: 'read-failed', suffix: '&fail=/api/v1/license/status', min: { 1440: 9, 390: 9 } },
  ],
};

const statesFor = (page) => STATES[page] ?? [{ name: 'default only', suffix: '', min: {} }];

const openPage = async (page, width, state = { suffix: '' }) => {
  const height = width < 500 ? 844 : 1000;
  await send('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: 1,
    mobile: width < 500,
  });
  const url = `file://${OUT}/page.html?theme=light&page=${page}${state.suffix}`;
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

const printFindings = (findings) => {
  for (const f of findings.slice(0, 20)) {
    const where = f.where ? ` in ${f.where}` : '';
    console.log(
      f.reason
        ? `  \u2716 "${f.text}" in a ${f.dir} line${where}: ${f.reason} ("${f.first}" first)`
        : `  \u2716 "${f.text}" in a ${f.dir} line${where}: first run "${f.first}" at x ${f.firstRect.l}..${f.firstRect.r}, last run "${f.last}" at x ${f.lastRect.l}..${f.lastRect.r}`,
    );
  }
};

if (plant) {
  const data = await openPage(PLANT_PAGE, WIDTHS[0]);
  chrome.kill();
  const planted = data.findings.filter((f) => f.text.startsWith('الفرع EGP'));
  const wrappedPlanted = data.findings.filter((f) => f.text.startsWith('هذا الفرع مسجل'));
  const ltrCaught = planted.some((f) => f.dir === 'ltr');
  const rtlCaught = planted.some((f) => f.dir === 'rtl');
  const wrappedCaught = wrappedPlanted.length > 0;
  // THE UNIT PLANT: a mixed label split into an Arabic span and a Latin span must still count. Under
  // the old node unit this line counted as nothing, which is why five pos states fell below floors
  // without anything changing on screen. If this is false the gate is measuring nodes again.
  const splitCounted = data.splitCounted === true;
  console.log(
    `${PLANT_PAGE} at ${WIDTHS[0]}px: ${data.checked} mixed Arabic/Latin runs checked, plant injected`,
  );
  printFindings(planted);
  printFindings(wrappedPlanted);
  if (!splitCounted) {
    console.log(
      'PLANT FAILED: the split mixed label was not counted, so the unit is still the text node',
    );
    process.exit(2);
  }
  if (wrappedCaught) {
    console.log(
      'PLANT OVER-FIRED: the wrapped correct line was flagged, so the per-line rule regressed to the union-rect comparison it replaced',
    );
    process.exit(2);
  }
  // The token plant, both directions.
  const tokenBadCaught = data.findings.some(
    (f) => f.kind === 'token' && (f.text || '').startsWith('الأول'),
  );
  const tokenGoodCaught = data.findings.some(
    (f) => f.kind === 'token' && (f.text || '').startsWith('الثاني'),
  );
  if (tokenGoodCaught) {
    console.log(
      'TOKEN PLANT OVER-FIRED: the isolated file name was flagged, so the check cannot tell a broken token from an isolated one',
    );
    process.exit(2);
  }
  if (!tokenBadCaught) {
    console.log(
      'TOKEN PLANT NOT CAUGHT: a bare .license in an RTL sentence was not flagged, so the token measurement cannot fail',
    );
    process.exit(2);
  }
  console.log('TOKEN PLANT CAUGHT: the bare file name was flagged and the LRI/PDI twin was not');
  if (ltrCaught && !rtlCaught) {
    console.log(
      'PLANT CAUGHT: the ltr node was flagged and the rtl twin was not, so the check can fail',
    );
    console.log(
      'WRAP PLANT CLEAN: the wrapped correct line was not flagged, so the check no longer invents a finding on a second line',
    );
    process.exit(1);
  }
  console.log(
    `PLANT NOT CAUGHT (ltr flagged: ${ltrCaught}, rtl flagged: ${rtlCaught}) - the check cannot be proved, so it does not pass`,
  );
  process.exit(2);
}

let rows = 0;
let measured = 0;
let checked = 0;
// Rows that measured nothing REFUSE this gate. A row may be excluded only by a declaration here, with
// the reason - the six on returns, exchange and setup are NOT declared: they are pages whose fixture
// state carries no mixed Arabic/Latin run, and the fix is a state, not an exclusion. Until those states
// exist this gate is red, which is the honest state of a page nobody has looked at.
const EXCLUSIONS = new Map([
  [
    'receipt:default only',
    'the receipt is a print surface: on screen its content is display:none, so there is no painted text to measure at a screen width. Measured where it is read - the printed frame in the capture harness',
  ],
  [
    'returns:default only',
    'this state carries no mixed Arabic-and-Latin run and no code token, so there is nothing to order. AND THE NUMBER THIS ROW USED TO REPORT WAS NOT A MEASUREMENT: until 2026-12-19 the probe collapsed whitespace with a regex built inside a template literal, so /\\s+/ arrived as /s+/ and the "580 runs" were counted on text that had never been normalized. The row needs a fixture that puts a real mixed run on this screen before it can be measured, and until then it is unmeasured rather than 580 of nothing',
  ],
]);
const unmeasured = ledger(EXCLUSIONS, 'page-state');
// TWO DECLARED STATES THAT MEASURE IDENTICALLY DID NOT BOTH HAPPEN - see the contrast gate's note. The
// settings tamper states rendered the default card three times under three names; identical counts were
// the only tell. A declared pair is legitimate (an empty state and a loading state can match) and prints
// every run.
const IDENTICAL_PAIRS = new Map([]);
let notMeasured = 0;
let excludedRows = 0;
const allFindings = [];
// A COVERAGE SHORTFALL IS NOT A FINDING. Both used to go into `allFindings`, so a page that rendered too
// little to judge arrived in the same list as a misordered run - with empty text and `dir: '-'` - and a
// reader could not tell "we did not see enough" from "we saw something wrong". Measured on 2026-12-19: a
// settings run reported two POS sample floors (`4 runs against floor 5`, `3 against 4`, both
// `0 on the wrong side`) and they were read as two bidi defects on an Arabic settings form. The floor
// stays enforced - a gate that stops checking because it saw too little must still fail - but it says
// what it could not measure, in its own list, not in the voice of a defect.
const coverageShortfalls = [];
for (const width of WIDTHS) {
  for (const page of PAGES) {
    const states = statesFor(page);
    const signatures = new Map();
    console.log(
      `${page} at ${width}px: ${states.length} state(s) - ${states.map((st) => st.name).join(', ')}`,
    );
    for (const state of states) {
      const data = await openPage(page, width, state);
      rows += 1;
      // Identical measurements under two names: either the state was never entered, or the pair is
      // legitimately identical and declared. Silence is not an option for either.
      const signature = `${data.checked}/${data.tokensChecked ?? 0}/${data.sample ?? ''}`;
      const twin = signatures.get(signature);
      if (twin && twin !== state.name) {
        const key = `${page}:${width}:${twin}/${state.name}`;
        if (IDENTICAL_PAIRS.has(key)) {
          console.log(
            `  ${twin} and ${state.name} measure identically (${signature}) - declared: ${IDENTICAL_PAIRS.get(key)}`,
          );
        } else {
          notMeasured += 1;
          console.log(
            `  ${twin} and ${state.name} measure identically (${signature}) - a state that measures exactly like its neighbour did not happen, unless it is declared in IDENTICAL_PAIRS`,
          );
        }
      } else if (!twin) {
        signatures.set(signature, state.name);
      }
      checked += data.checked;
      const where = `${page}/${state.name} at ${width}px`;
      const tokens = data.tokensChecked ?? 0;
      if (data.checked === 0 && tokens === 0) {
        if (unmeasured.excluded(`${page}:${state.name}`)) {
          excludedRows += 1;
        } else {
          notMeasured += 1;
        }
        console.log(
          `${where}: NOT MEASURED - no text node here mixes Arabic with a Latin run and no code token to measure, so this row says nothing about painted order`,
        );
        continue;
      }
      measured += 1;
      // A screen whose file names sit in their own isolated nodes has no mixed run to measure
      // and two tokens to measure: reporting that row as "not measured" would be the same
      // false zero in the other direction. The token count is what the row measured.
      if (data.checked === 0) {
        console.log(
          `${where}: no mixed Arabic/Latin run here; ${tokens} code token(s) checked, ${data.findings.length} on the wrong side`,
        );
        printFindings(data.findings);
        for (const f of data.findings) allFindings.push({ page, state: state.name, width, ...f });
        continue;
      }
      // The count is printed per state, not summed per page: a state that measured two
      // runs is a thin sample and the reader should see that rather than a total. A state
      // under its floor is a finding, because the next thing to happen is it reaching zero
      // while the row still reads as a pass.
      const floor = typeof state.min === 'number' ? state.min : (state.min?.[width] ?? 0);
      const thin = data.checked < floor;
      console.log(
        `${where}: ${data.checked} mixed Arabic/Latin runs checked, ${data.findings.length} on the wrong side` +
          (floor > 0 ? ` (floor ${floor}${thin ? ' - BELOW FLOOR' : ''})` : ' (no floor set)'),
      );
      printFindings(data.findings);
      if (thin) {
        coverageShortfalls.push({
          page,
          state: state.name,
          width,
          measured: data.checked,
          floor,
          reason:
            `measured ${data.checked} runs, below the floor of ${floor} for this state: content ` +
            'left this state. If that was intended, re-choose the floor in the same commit and say why.',
        });
      }
      for (const f of data.findings) allFindings.push({ page, state: state.name, width, ...f });
    }
  }
}
chrome.kill();

console.log(
  `${rows} page-state-width rows, ${measured} measured, ${notMeasured} not measured, ${checked} runs checked, ${allFindings.length} findings, ${coverageShortfalls.length} coverage shortfall(s)`,
);
if (coverageShortfalls.length > 0) {
  console.log(
    '\nCOVERAGE SHORTFALLS - these rows were NOT JUDGED: too few mixed runs rendered to tell a wrong order from a thin page',
  );
  for (const c of coverageShortfalls) {
    console.log(
      `  ${c.page}/${c.state} at ${c.width}px: ${c.measured} runs measured against a floor of ${c.floor} - ${c.reason}`,
    );
  }
  console.log(
    '  a shortfall is not a defect and not a pass: the row refuses, and the next step is to find out why the content left.',
  );
}
console.log(
  "  counted per line, inline joined: a block element's inline text is one line, and a block boundary splits",
);
const unreached = PAGES.filter((page) => !STATES[page]);
if (unreached.length > 0) {
  console.log(
    `  default state only, no other state declared: ${unreached.join(', ')} - content inside a dropdown, dialog, drawer or expanded row on these pages is outside this sample`,
  );
}
if (excludedRows > 0) console.log(`  ${excludedRows} row(s) excluded by declaration`);
unmeasured.print();
if (notMeasured > 0) {
  console.log(
    '  a not-measured row refuses the gate: it says the gate had nothing to look at on that screen',
  );
}
process.exit(allFindings.length > 0 || coverageShortfalls.length > 0 || notMeasured > 0 ? 1 : 0);
