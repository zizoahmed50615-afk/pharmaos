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
import { attachFetch } from './net.mjs';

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
// ("runs" here and in the other comments below is the word this file used until 31 Dec 2026, when the unit
// was named for what it counts - a LINE. The comments are history and are left as written; every string
// this gate PRINTS says lines, and a printed string that says runs is a defect.)
// zero findings, so the widening cost a third of a minute and bought coverage of nine screens.
const PAGES = value(
  '--pages',
  // 'about' IS HERE BECAUSE ITS SIX ROWS WERE MEASURED BY NOTHING. STATES declared the group and PAGES did not
  // list the page, so six states carried floors of 9 and 10 that no run ever touched - the same shape as a guard
  // that exists and nothing invokes. Measured before the page was added, on a97cf38: every one of the twelve
  // rows carries exactly its floor at both widths. That equality is NOT evidence the floor was measured - all
  // twelve were inherited from the initial import with no derivation - it is the tightest lower bound the row
  // can have, and therefore also the first thing to red on a harmless content change.
  'home,pos,catalog,settings,design,cashier,returns,inventory,reports,receipt,exchange,compliance,prescriptions,finance,receivables,shortages,purchases,tills,trust,setup,about',
).split(',');
const PLANT_PAGE = value('--plant-page', 'pos');
const plant = argv.includes('--plant');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// THE RENDER RUNS IN THE PRODUCT'S ZONE, AND THE PAGE IS ASKED WHICH ZONE THAT IS.
// formatDateTime (src/lib/format.ts) formats a timestamp in the READER'S zone, which is right for a
// pharmacy in Egypt and is not right for a runner in UTC. Measured 28 Dec 2026 on 93012fed: quarter a
// in CI reported "returns/default at 1440px: no longer shows 1 of its 4 declared fact(s):
// 19 ديسمبر 2026، 6:11 م", and the same page on a Cairo box reports 4/4. The fact was two hours off,
// not gone - the row was measuring the machine's clock and calling it content loss. Pinned before the
// browser is launched, so the pin is inherited; and verified in the page, because a pin that did not
// take is indistinguishable from a page that lost a date.
const PINNED_TZ = 'Africa/Cairo';
process.env.TZ = PINNED_TZ;
let zoneChecked = false;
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
  // target", exited 1, and the register recorded a red row for a bidirectional run on a sha whose only
  // problem was that the runner had no DevTools target. check:labels already answers this way, and
  // the register's own comment knows the vocabulary: "78 is NOT MEASURED: the gate could not attach
  // to a browser".
  console.error(
    `NOT RUN  check:bidi could not attach to a browser after 90 attempts (exit 78: there is` +
      ` nothing to measure in this environment, and that is not a finding about a bidirectional run).`,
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
  // THE MEASURED LINES TRAVEL WITH THE COUNT. When a row is below its floor the reader's next question is
  // "which line left", and a count cannot answer it. Measured 28 Dec 2026: exchange/figures measures 4
  // against a floor of 5 at both widths, the floor was set in the initial import, and there was no way to
  // name the missing run without this.
  // THE STRUCTURE TRAVELS WITH THE TEXT, AND IT IS WHAT MAKES THE PAIR CHECK ABLE TO TELL TWO SCREENS FROM ONE.
  // Measured 28 Dec 2026 on 63398f6f: pos/default, pos/cart and pos/fullscreen all carry the same words - the
  // till's own labels - so a signature built from text alone called each pair identical, and the gate refused
  // two screens that really were different (check:target-size measured 12 controls on the default and 27 on
  // both others). The pair check's subject is "a state that never arrived is its neighbour", and a state that
  // never arrives matches in structure as well as in text: it IS the neighbour, so it still refuses.
  const CONTROL_SEL =
    'button, a[href], input, select, textarea, summary, [role="button"], [role="menuitem"], [role="option"], ' +
    '[role="link"], [role="tab"], [role="switch"], [role="checkbox"], [tabindex], [contenteditable="true"]';
  const controls = document.querySelectorAll(CONTROL_SEL).length;
  const elements = document.querySelectorAll('*').length;
  return JSON.stringify({
    checked,
    tokensChecked,
    findings,
    splitCounted,
    sample,
    pageText,
    lineTexts,
    controls,
    elements,
  });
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
    {
      name: 'default',
      suffix: '',
      min: { 1440: 10, 390: 4 },
      derived: {
        1440: 'derived 28 Dec 2026: the default POS screen measures 10 lines at 1440 on this tree, twice the 5 the floor asked for - the population doubled since the floor was taken, and a floor at 5 would let half the screen leave before the row said anything',
        // THE WIDTH NOBODY WROTE A NOTE FOR. The rule that every floor carries a derivation found this one on
        // its first run, which is the point of it: the 1440 half of this row was re-derived on 28 Dec 2026 and
        // the 390 half was left as it came, so a reader could not tell a measurement from a habit at 390.
        390: 'derived 31 Dec 2026: the default POS screen measures 5 lines at 390 on a97cf38, one run of this gate with the pinned browser - the floor of 4 came from the initial import and is kept as it stands rather than moved in the pass that starts asking for derivations',
      },
    },
    // THE FLOORS ARE RE-BASELINED, 2026-12-19, AND THIS IS WHY. Until commit 3068b12e the probe collapsed
    // whitespace with a regex built inside a template literal, so /\s+/ reached the page as /s+/ and every run
    // count in this file was measured on text that had never been normalized. With the regex fixed the counts
    // came down by one or two on the pos and settings rows - the runs are still there, the extra "runs" the old
    // probe counted were artefacts of unnormalized whitespace. Each floor is now the measured count, so a row
    // that stops measuring still fails; the numbers are lower because the instrument is honest, not because the
    // screens got quieter.
    { name: 'cart', suffix: '&cart=1', min: { 1440: 15, 390: 14 } },
    {
      name: 'customer',
      suffix: '&cart=1&open=customer',
      min: {},
      factsNote:
        'at {width} this state is a sheet that replaces the cart, so the cart row is the one that carries the cart floor',
      facts: { 1440: ['العميل (اختياري)', 'ابحث برقم الموبايل أولاً، أو بالاسم', 'Enter يختار أول نتيجة', 'إضافة عميل جديد', 'فاتورتك كما هي'], 390: ['العميل (اختياري)', 'ابحث برقم الموبايل أولاً، أو بالاسم', 'Enter يختار أول نتيجة', 'إضافة عميل جديد', 'فاتورتك كما هي'] } },
    {
      // THE OTHER HALF OF THE SAME SHEET, AS ITS OWN ROW. The found-result state above used to declare the
      // empty-state line as well, and the two cannot both be on screen: on 28 Dec 2026 the row reported "5 of
      // 6 declared facts present" and named the empty-state line as the one that left. A fact that cannot be
      // true beside the state's own subject is not a weaker measurement to drop - it is a second screen, and
      // it gets a state that reaches it.
      name: 'customer-empty',
      suffix: '&cart=1&open=customer&customer=nomatch',
      min: {},
      factsNote:
        'at {width} this state is the same sheet with a search that matches nothing, so the empty-state line is the subject',
      facts: { 1440: ['لا يوجد عميل بهذا الرقم أو الاسم'], 390: ['لا يوجد عميل بهذا الرقم أو الاسم'] } },
    {
      // THE ROWS ARRIVE AFTER THE SHEET OPENS, SO THE WAIT IS ON THE ROWS. The parked list is a useQuery the
      // modal renders, so the fixed 1600ms measured whichever moment that fetch had resolved by. On 31 Dec 2026
      // quarter a of design run 52958971558 counted 11 lines here on a97cf38 and reported "content left this
      // state"; three consecutive runs of this gate on the same tree, the same pinned browser, one machine,
      // counted 19, 19 and 19. The number was the loader, not the screen - and #26, the only difference between
      // the passing run and the failing one, touches no src and no components. The observable is the line-items
      // paragraph the component draws inside BOTH the card and the table row (parked-sales.tsx), so it exists
      // once the rows have rendered at either width and needs no product change. This is the third instance of
      // one defect in this file: the fixed sleep photographing the wrong tab for the exchange rows, then a row
      // that got the driver's handshake and not the content's own condition.
      name: 'parked',
      suffix: '&cart=1&open=parked',
      waitFor: '[data-parked-items]',
      min: { 1440: 15, 390: 14 },
      derived:
        // AND IT SAYS WHAT IT MEASURED. This gate does not render the running app: it navigates to the fixture
        // bundle harness/render.mjs builds, so `&cart=1&open=parked` is that bundle's own state driver and the
        // live app opens this panel through F7. A reader who takes the number for the shipped screen has been
        // misled by the sentence - the same defect as calling lines runs.
        'derived 31 Dec 2026, against the fixture bundle (page.html?theme=light&page=pos&cart=1&open=parked): the parked list measures 19 lines at 1440 and 17 at 390 on a97cf38, three consecutive runs with the pinned browser - the floor came from the initial import at 15/14 and the state carries more than it asks for, so the number stands and now says where it came from',
    },
    { name: 'fullscreen', suffix: '&cart=1&open=fullscreen', min: { 1440: 15, 390: 14 } },
    // The two states the guards never reached: the scan results panel and the alternatives
    // panel, opened through the general click/type openers rather than a named state.
    {
      name: 'results',
      suffix:
        '&cart=1&type=%5Bdata-pos-scan%5D%7C%D8%A8%D8%A7%D8%B1%D8%A7%D8%B3%D9%8A%D8%AA%D8%A7%D9%85%D9%88%D9%84',
      waitFor: '[data-pos-results]',
      min: { 1440: 15, 390: 14 },
    },
    {
      name: 'alternatives',
      // THE DRIVER, NOT A BUTTON THAT IS NOT ON THE CART. This used to click [data-pos-alternatives-open],
      // which only exists on a search result with no stock - so on the cart the click found nothing, the
      // driver said so, and the row measured the cart and was reported as identical to it. ?open=alternatives
      // drives the real counter path the comment below describes: type the name, press Enter, take the result
      // with no stock, then open the alternatives sheet.
      suffix: '&cart=1&open=alternatives',
      waitFor: '[data-pos-alternatives]',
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
    {
      name: 'figures',
      suffix: '&open=exchange',
      min: { 1440: 5, 390: 5 },
      derived:
        'five: the invoice-number line and four money figures - the credit, the new total and the difference in the figure block, and a unit price and a line total in the lines table. This row measured 4 for as long as it existed, and the missing fifth was read as "the credit or the difference is gone". It was neither: the driver never opened the exchange tab, so the row was photographing the RETURNS tab. With the tab opened (28 Dec 2026) it measures 5 at both widths and the floor is what it always was',
    },
    {
      name: 'result',
      suffix: '&open=exchange-result',
      // THREE, AND THE FLOOR IS RE-DERIVED RATHER THAN LOWERED. The 5 here was inherited from the figures
      // state by a state that had never run: until 28 Dec 2026 the exchange driver never opened the tab, so
      // this row measured the RETURNS tab and the 5 was never a measurement of this card. The card after a
      // completed exchange draws the credit note total, the new invoice total and the difference - three
      // money figures - and the new invoice number on its own line, which carries no Arabic beside it and so
      // is not a mixed run. Three is what the card is built to show; the floor now says so, and the reason
      // is written here so the next reader can tell a re-derived floor from a moved one.
      min: { 1440: 3, 390: 3 },
      derived:
        'three: the credit note total, the new invoice total and the difference - what a pharmacist reads off the card to know what the customer was credited, what the replacement cost and which way the money moved. The new invoice NUMBER is on its own line and is Latin-only, so it is a token rather than a mixed run',
    },
  ],
  // The tamper block is NOT reachable from the harness: it renders when the licence API reports
  // 'tamper' and the harness serves a fully-licensed fixture with no override. `&query=tamper` measured
  // the default card three times under three names, which is a row labelled a state it never entered.
  // One row here, and the tamper block is measured on the real route until the harness can set it.
  settings: [
    {
      name: 'default',
      suffix: '',
      min: { 1440: 15, 390: 15 },
      derived:
        'derived 28 Dec 2026: the settings card measures 15 lines at both widths on this tree; the floor was set at 11 and the card has grown since. The number is what the card carries, not what it carried',
    },
  ],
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
    {
      name: 'licensed',
      suffix: '',
      min: { 1440: 10, 390: 10 },
      derived:
        'inherited from the initial import (aa34d5e, 29 Dec 2026) with no derivation; measured 31 Dec 2026 on a97cf38 at both widths, this state carries exactly 10 lines, so the floor is the tightest lower bound it can have and the first thing to red on a harmless content change - the number is kept and now says what it is',
    },
    {
      name: 'readonly',
      suffix: '&query=about-readonly',
      min: { 1440: 9, 390: 9 },
      derived:
        'inherited from the initial import (aa34d5e, 29 Dec 2026) with no derivation; measured 31 Dec 2026 on a97cf38 at both widths, this state carries exactly 9 lines, so the floor is the tightest lower bound it can have and the first thing to red on a harmless content change - the number is kept and now says what it is',
    },
    {
      name: 'expiring',
      suffix: '&query=about-expiring',
      min: { 1440: 10, 390: 10 },
      derived:
        'inherited from the initial import (aa34d5e, 29 Dec 2026) with no derivation; measured 31 Dec 2026 on a97cf38 at both widths, this state carries exactly 10 lines, so the floor is the tightest lower bound it can have and the first thing to red on a harmless content change - the number is kept and now says what it is',
    },
    {
      name: 'grace',
      suffix: '&query=about-grace',
      min: { 1440: 10, 390: 10 },
      derived:
        'inherited from the initial import (aa34d5e, 29 Dec 2026) with no derivation; measured 31 Dec 2026 on a97cf38 at both widths, this state carries exactly 10 lines, so the floor is the tightest lower bound it can have and the first thing to red on a harmless content change - the number is kept and now says what it is',
    },
    {
      name: 'mismatch',
      suffix: '&query=about-mismatch',
      min: { 1440: 10, 390: 10 },
      derived:
        'inherited from the initial import (aa34d5e, 29 Dec 2026) with no derivation; measured 31 Dec 2026 on a97cf38 at both widths, this state carries exactly 10 lines, so the floor is the tightest lower bound it can have and the first thing to red on a harmless content change - the number is kept and now says what it is',
    },
    {
      name: 'read-failed',
      suffix: '&fail=/api/v1/license/status',
      min: { 1440: 9, 390: 9 },
      derived:
        'inherited from the initial import (aa34d5e, 29 Dec 2026) with no derivation; measured 31 Dec 2026 on a97cf38 at both widths, this state carries exactly 9 lines, so the floor is the tightest lower bound it can have and the first thing to red on a harmless content change - the number is kept and now says what it is',
    },
  ],
};

// EVERY DEFAULT STATE DECLARES WHAT IT MUST CARRY, AND THE DECLARATION IS A LIST OF FACTS.
//
// 33 of this file's 54 rows carried no floor at all - the default state of every page that declares no other
// state. A row with no floor cannot refuse: it printed its count, printed "no floor set", and passed whatever
// the count was, zero included. They were found by reading the register, not by any run going red.
//
// A count would not fix them either. A page's default screen is a list of content facts, and a number chosen
// from today's render is a target that hides a fact leaving tomorrow - the pos/customer row already learned
// this: a count there was satisfied by an empty panel (it measures 1). So each page names the facts its
// default screen must show, taken from its own fixture - the values the page is given and is built to
// display - and each one is present, or the row is red and names the one that left.
//
// THE LISTS SPLIT BY WIDTH WHERE THE SCREEN SPLITS. At 390 the home alert is three lines («3 تنبيهات», the
// drug name, the batch sentence) and at 1440 it is one; the same page carries the same facts in a different
// layout. A single list would report a layout as a missing fact, which is how a floor teaches people to
// ignore it.
const DEFAULT_PAGE_FACTS = {
  // home and trust render the same screen - the same six facts at 1440 and seven at 390 - and are declared
  // separately because they are two routes and either can change alone.
  home: {
    1440: [
      'تنبيهات عاجلة تحتاج انتباهك: 3',
      'باراسيتامول 500: تشغيلة منتهية (30/11/2026)، كمية 12',
      'مفتاح الاستعادة غير محفوظ خارج هذا الجهاز',
      'إخفاء لمدة 7 أيام',
      'تنتهي خلال 3 أشهر',
      '500.00 ج.م',
    ],
    390: [
      '3 تنبيهات',
      'باراسيتامول 500',
      'تشغيلة منتهية (30/11/2026)، كمية 12',
      'مفتاح الاستعادة غير محفوظ خارج هذا الجهاز',
      'إخفاء لمدة 7 أيام',
      'تنتهي خلال 3 أشهر',
      '500.00 ج.م',
    ],
  },
  trust: {
    1440: [
      'تنبيهات عاجلة تحتاج انتباهك: 3',
      'باراسيتامول 500: تشغيلة منتهية (30/11/2026)، كمية 12',
      'مفتاح الاستعادة غير محفوظ خارج هذا الجهاز',
      'إخفاء لمدة 7 أيام',
      'تنتهي خلال 3 أشهر',
      '500.00 ج.م',
    ],
    390: [
      '3 تنبيهات',
      'باراسيتامول 500',
      'تشغيلة منتهية (30/11/2026)، كمية 12',
      'مفتاح الاستعادة غير محفوظ خارج هذا الجهاز',
      'إخفاء لمدة 7 أيام',
      'تنتهي خلال 3 أشهر',
      '500.00 ج.م',
    ],
  },
  // The catalogue's own header counts its Arabic names, and the three rows that are hand-entered or stopped
  // are the ones a layout change drops first.
  catalog: {
    1440: [
      'أسماء عربية: 19 من أصل 20 صنفاً',
      'Panadol Extra 24 tabs إدخال يدوي',
      'ماء معقم للحقن 10 مل إدخال يدوي',
      'أمبيسيلين 250 مجم (موقوف) مستورد',
      'الأسهم تتنقل بين الخلايا',
      'تُعرض كل النتائج: 20 نتيجةً',
    ],
    390: [
      'أسماء عربية: 19 من أصل 20 صنفاً',
      'Panadol Extra 24 tabs إدخال يدوي',
      'ماء معقم للحقن 10 مل إدخال يدوي',
      'أمبيسيلين 250 مجم (موقوف) مستورد',
      'الأسهم تتنقل بين الخلايا',
      'تُعرض كل النتائج: 20 نتيجةً',
    ],
  },
  // The drawer's own sentences: when it opened, the movement count with its terms, the Z report it names,
  // the last-close stamp, and the cash the customers handed over.
  cashier: {
    1440: [
      'فُتحت في : 16 ديسمبر 2026',
      'حركات النقد: 19 = 15 دفعة بيع',
      'تقرير Z ليوم 16 ديسمبر 2026، هذه النقطة الورديات : 1',
      'ختم آخر إغلاق، وقت إغلاق الدرج 16 ديسمبر 2026',
      'إجمالي ما سلّمه العملاء 5,340.00 ج.م',
    ],
    390: [
      'فُتحت في : 16 ديسمبر 2026',
      'حركات النقد: 19 = 15 دفعة بيع',
      'تقرير Z ليوم 16 ديسمبر 2026، هذه النقطة الورديات : 1',
      'ختم آخر إغلاق، وقت إغلاق الدرج 16 ديسمبر 2026',
      'إجمالي ما سلّمه العملاء 5,340.00 ج.م',
    ],
  },
  // Three returns, three amounts and three dates. The 390 row measures nothing and is excluded by
  // declaration (EXCLUSIONS), so it carries no list.
  returns: {
    1440: ['124.00 ج.م', '1,240.50 ج.م', '78.00 ج.م', '19 ديسمبر 2026، 6:11 م'],
  },
  // At 1440 a stock row is one summary line; at 390 it is four lines with the on-hand, the reorder point and
  // the price each named, so the 390 list names those instead.
  inventory: {
    1440: [
      'عرض 6 من 6',
      'أموكسيسيلين 500 مجم',
      'المسجَّل 18 · بالمخزن 18 · القابل للصرف 12',
      'أوجمنتين 1 جم 14 قرص',
      'سيفيكسيم 400 مجم 10 كبسولات',
    ],
    390: [
      'عرض 6 من 6',
      'أموكسيسيلين 500 مجم',
      'المسجَّل 18 · بالمخزن 18 · القابل للصرف 12',
      'المتوفر 18 عبوة',
      'حد التنبيه 24',
      'سعر البيع 35.00 ج.م',
      'سيفيكسيم 400 مجم 10 كبسولات',
    ],
  },
  // The reorder report: the export action, the rows, and at 390 the reorder level each row carries.
  reports: {
    1440: ['تصدير CSV', 'أموكسيسيلين 500 مجم', 'أوميبرازول 20 مجم 14 كبسولة', 'فيتامين د 50000 وحدة'],
    390: [
      'تصدير CSV',
      'أموكسيسيلين 500 مجم',
      'حد إعادة الطلب 45',
      'أوميبرازول 20 مجم 14 كبسولة',
      'حد إعادة الطلب 30',
      'فيتامين د 50000 وحدة',
    ],
  },
  // The three printed items, in the same order at both widths.
  receipt: {
    1440: ['أموكسيسيلين 500', 'باراسيتامول 500', 'سيفترياكسون 1 جم'],
    390: ['أموكسيسيلين 500', 'باراسيتامول 500', 'سيفترياكسون 1 جم'],
  },
  // The two authority chips, the three counts above the queue, and the refusal sentence the queue carries.
  compliance: {
    1440: [
      'ETA: محاكي محلي',
      'EDA: غير مضبوط',
      'عمليات في الانتظار على الشبكة: 2',
      'تحتاج تدخلًا: 3',
      'بلا إيصال إلكتروني: 4',
      'لم يصل تأكيد من الهيئة بعد 3 محاولات، فأُوقف الإرسال.',
    ],
    390: [
      'ETA: محاكي محلي',
      'EDA: غير مضبوط',
      'عمليات في الانتظار على الشبكة: 2',
      'تحتاج تدخلًا: 3',
      'بلا إيصال إلكتروني: 4',
      'لم يصل تأكيد من الهيئة بعد 3 محاولات، فأُوقف الإرسال.',
    ],
  },
  // Four prescriptions, each by its date; at 390 each row also names its remaining items.
  prescriptions: {
    1440: ['18 ديسمبر 2026', '17 ديسمبر 2026', '2 نوفمبر 2026', '11 أكتوبر 2026'],
    390: [
      'تاريخ الوصفة : 18 ديسمبر 2026',
      'بنود متبقية: 2',
      'تاريخ الوصفة : 2 نوفمبر 2026',
      'بنود متبقية: 1',
    ],
  },
  // The expenses card: its count, its total, and two of the amounts it lists.
  finance: {
    1440: ['عدد المصروفات: 5', '12,546.00 ج.م', '3,500.00 ج.م', '8,200.00 ج.م'],
    390: ['عدد المصروفات: 5', '12,546.00 ج.م', '3,500.00 ج.م', '8,200.00 ج.م'],
  },
  // The outstanding balances, and at 390 the credit limit each one is measured against.
  receivables: {
    1440: ['2,286.25 ج.م', '1,240.50 ج.م', '5,000.00 ج.م', '90.00 ج.م'],
    390: ['2,286.25 ج.م', 'الحد الائتماني 3,000.00 ج.م', 'الحد الائتماني 1,500.00 ج.م', '90.00 ج.م'],
  },
  // The shortage log: its export action, two logged drugs, and two rows with who logged them and when.
  shortages: {
    1440: [
      'تصدير CSV',
      'أموكسيسيلين 500 مجم كبسولات',
      'سجّله مصطفى · 17 ديسمبر 2026، 11:21 ص',
      'إنسولين لانتوس سولوستار 100 وحدة/مل',
      'فولتارين 50 مجم أقماع',
    ],
    390: [
      'تصدير CSV',
      'أموكسيسيلين 500 مجم كبسولات',
      'سجّله مصطفى · 17 ديسمبر 2026',
      'إنسولين لانتوس سولوستار 100 وحدة/مل',
      'فولتارين 50 مجم أقماع',
    ],
  },
  // Four purchase totals: at 1440 the amount stands alone in its row, at 390 the row says what it is.
  purchases: {
    1440: ['4,830.00 ج.م', '2,127.50 ج.م', '13,800.00 ج.م', '900.00 ج.م'],
    390: [
      'الإجمالي: 4,830.00 ج.م',
      'الإجمالي: 2,127.50 ج.م',
      'الإجمالي: 13,800.00 ج.م',
      'الإجمالي: 900.00 ج.م',
    ],
  },
  // The terminal register: the listening address, the allowed-address count, a live operation number, and
  // the sentence that says the setup moved with the till.
  tills: {
    1440: [
      'النشط: 2 من 3',
      'مفعّلة. تستمع على 0.0.0.0:9100',
      'عدد العناوين المسموحة: 2',
      'تعمل. رقم العملية 4121',
      'انتقل الإعداد مع نقطة البيع من العنوان 192.168.1.33',
    ],
    390: [
      'النشط: 2 من 3',
      'مفعّلة. تستمع على 0.0.0.0:9100',
      'عدد العناوين المسموحة: 2',
      'تعمل. رقم العملية 4121',
      'انتقل الإعداد مع نقطة البيع من العنوان 192.168.1.33',
    ],
  },
  // A wizard step: the step counter and the step's name are the whole mixed population of this screen.
  setup: {
    1440: ['الخطوة 3 من 5 · طابعة الفواتير'],
    390: ['الخطوة 3 من 5 · طابعة الفواتير'],
  },
};

// A ROW WITH NO POPULATION IS NOT FLOORED AT ZERO. The design specimen sheet renders one shop-name sample
// sixty times - thirty in each column - so its count is the length of a loop, not coverage of content. It is
// named instead: the row cannot refuse, and it says so on every run rather than printing "no floor set".
const NOT_A_COVERAGE_ROW = new Map([
  [
    'design',
    'the specimen sheet renders one shop-name sample 60 times (30 per column): the count is the length of a loop, not coverage of content. The specimens are the sample, and a specimen that changed is caught by the sample itself, not by a count',
  ],
]);

const statesFor = (page) =>
  STATES[page] ?? [
    {
      name: 'default only',
      suffix: '',
      min: {},
      facts: DEFAULT_PAGE_FACTS[page],
      notCoverage: NOT_A_COVERAGE_ROW.get(page),
    },
  ];

const openPage = async (page, width, state = { suffix: '' }) => {
  const height = width < 500 ? 844 : 1000;
  await send('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: 1,
    mobile: width < 500,
  });
  // THE DEVICE'S OWN DRAFT LEAKED FROM ONE ROW INTO THE NEXT. The till persists its cart
  // (lib/cart-persistence.ts), so after a row that opened the cart the storage still held it - and the next
  // row that navigated with no state at all restored it. Measured 29 Dec 2026 on 1fd945c3: pos/default at 390
  // measured 5 mixed runs on its own, but 14 - the cart's count - when 1440 had been measured first, and at
  // 1440 it measured 26 - again the cart's - when 390 had been measured first. The first width a page was
  // measured at was right and every width after it measured the previous width's last state, which is why the
  // gate refused pos/default against pos/cart in CI and nowhere else.
  //
  // CLEARED PER ROW, NOT PER WIDTH, AND IT COSTS A COMMAND RATHER THAN A RELOAD. The leak is a value in
  // storage, so the reset is one CDP call before the navigation - not a second page load (which would add a
  // page load to all 328 rows and eat the 900s ceiling). Per row is also strictly stronger than per width: it
  // makes a row's measurement independent of what ran before it, whichever order the widths are given in.
  await send('Storage.clearDataForOrigin', { origin: 'file://', storageTypes: 'local_storage' });
  const url = `file://${OUT}/page.html?theme=light&page=${page}${state.suffix}`;
  await emulateForPage(send, page);
  await send('Page.navigate', { url });
  await sleep(1600);
  // A DRIVEN STATE WAITS FOR ITS OWN HANDSHAKE, NOT FOR A DURATION. The harness sets data-open-done when a
  // driver has finished and data-open-missing when it could not do its job; a fixed 1600ms is less than the
  // exchange driver takes (tab, lookup, quantity, search, pick, tender, submit), so both exchange rows were
  // photographed mid-drive and measured the RETURNS tab - identical at both widths, one money figure short.
  // Measured 28 Dec 2026 on 01c382ba: 4/7/925 at 1440 for both rows. The wait is a condition now.
  // AND WHEN THE STATE NAMES ITS OWN OBSERVABLE, THAT IS WHAT IS WAITED FOR. The handshake below says the
  // DRIVER finished; for a state whose content arrives from a fetch after the driver's last action (the POS
  // results list, an alternatives sheet), the driver is done before the state exists. A row that names its
  // observable is measured after the observable appears, which is a condition about the page rather than
  // about the instrument.
  if (state.waitFor) {
    let arrived = false;
    for (let i = 0; i < 240; i += 1) {
      const seen = await send('Runtime.evaluate', {
        expression: `!!document.querySelector(${JSON.stringify(state.waitFor)})`,
        returnByValue: true,
      });
      if (seen.result?.value === true) {
        arrived = true;
        break;
      }
      await sleep(50);
    }
    // A STATE THAT NEVER ARRIVES REFUSES THE ROW, BY NAME. Measuring it anyway is how the exchange rows
    // photographed the RETURNS tab for as long as they existed: a state that did not happen looks exactly
    // like a state that did, and only the count disagreed.
    if (!arrived) return { __waitForMissing: state.waitFor };
  }
  if (/[?&](open|type|click)=/.test(url)) {
    for (let i = 0; i < 200; i += 1) {
      const done = await send('Runtime.evaluate', {
        expression: "document.body.getAttribute('data-open-done') !== null",
        returnByValue: true,
      });
      if (done.result?.value === true) break;
      await sleep(50);
    }
  }
  // THE BROWSER'S OWN ANSWER, ONCE. Not Node's: the page is what formats the timestamp, so the page is
  // what has to be in the product's zone. A render in another zone refuses here rather than reporting a
  // missing fact that is really the runner's clock.
  if (!zoneChecked) {
    const zone = await send('Runtime.evaluate', {
      expression: 'Intl.DateTimeFormat().resolvedOptions().timeZone',
      returnByValue: true,
    });
    const seen = zone.result?.value;
    if (seen !== PINNED_TZ) {
      console.log(
        `RENDER ZONE REFUSED: this browser renders in ${seen}, and the product's zone is ${PINNED_TZ}. A date fact measured here would be two hours off and would read as content that left the page. Nothing below this line was judged.`,
      );
      chrome.kill();
      process.exit(1);
    }
    zoneChecked = true;
  }
  // A FACT-BEARING STATE WAITS FOR ITS FIRST FACT, NOT FOR A DURATION. Measured 28 Dec 2026: at 390 the
  // customer sheet's empty-state line arrives after the fixture fetch, and the fixed 1600ms read it as absent
  // on every run while an independent probe of the same URL at 2500ms found it every time. A row that declares
  // facts has to wait until they can be seen, or it reports a race as a missing fact.
  const factsToWaitFor = state.facts?.[width];
  if (factsToWaitFor) {
    for (let i = 0; i < 14; i += 1) {
      const seen = await send('Runtime.evaluate', {
        expression: `(() => { const t = document.body.innerText || ''; return ${JSON.stringify(factsToWaitFor)}.every((f) => t.includes(f)); })()`,
        returnByValue: true,
      });
      if (seen.result?.value === true) break;
      await sleep(250);
    }
  }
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
    `${PLANT_PAGE} at ${WIDTHS[0]}px: ${data.checked} mixed Arabic/Latin lines checked, plant injected`,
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
// THE ROWS THEMSELVES, not just how many. On 28 Dec 2026 this gate exited 1 in CI and the register's
// only account of it was "exited 1 after 151363ms WITHOUT A REASON - it printed no FAIL line": the
// rows were printed one by one far above, and the refusal at the bottom counted them without naming
// them. A refusal that does not say what refused is the same defect as a status line that contradicts
// its own count.
const notMeasuredRows = [];
// THE THREE NUMBERS ON THE SUMMARY LINE HAVE TO DESCRIBE ONE POPULATION. On 5e6c4690 the line read
// "54 page-state-width rows, 53 measured, 9 not measured" - 53 + 9 = 62 against 54 rows, and a reader
// cannot tell which of the three to distrust. The 9 were not a complement: four were identical-pair
// refusals about rows that WERE measured, and five were rows with nothing to look at. Counted apart now,
// and the line says which is which.
let notMeasuredIdenticalPairs = 0;
let notMeasuredNothingToLookAt = 0;
let notMeasuredNeverArrived = 0;
// A ROW THAT CANNOT REFUSE IS NOT A ROW: no floor, no facts, no declaration. 33 of them passed for
// months by printing "no floor set", so a new one refuses on the run that adds it.
let unrefusable = 0;
// EVERY FLOOR SAYS WHERE IT CAME FROM, AND EVERY SHEET SAYS WHAT IT WAITS FOR. Two rules, one cause: a number
// with no provenance is how a wrong floor gets in, and a row with no observable is how a right floor gets
// blamed on the content. On 31 Dec 2026 both were in this file at once - the parked row carried a floor of 15
// with no note beside it, and nothing in it waited for the list its own fetch draws, so a slow runner counted
// 11 and the gate said "content left this state" about a screen that was holding 19. Neither rule is a target:
// a floor listed here as an initial-import floor is a number inherited from aa34d5e (29 Dec 2026) that nobody
// derived, kept as it stands rather than moved in the same pass that starts asking for derivations. Moving a
// floor still needs its own reason in its own commit.
const INITIAL_IMPORT_FLOORS = new Set([
  'cart',
  'fullscreen',
  'results',
  'alternatives',
]);
// A ROW THAT OPENS A SHEET NAMES WHAT IT WAITS FOR, unless the sheet it opens arrives with no fetch: the
// fullscreen state toggles the layout of the cart already on the page, so the driver's handshake is the whole
// condition and there is nothing after it to wait for. Every other sheet state names a waitFor selector or its
// own facts, and a new one that names neither refuses on the run that adds it.
const OBSERVABLE_EXEMPT = {
  // The exchange driver waits for its own conditions inside itself - it clicks the exchange tab, waits for
  // [data-exchange-invoice] to appear, and stops only once the figures are on screen (harness/entry.tsx:5270) -
  // and it sets data-open-done when it is finished. Nothing arrives from a fetch after that handshake, so the
  // handshake IS the content condition for these two rows.
  figures:
    'the exchange driver waits for [data-exchange-invoice] and stops with the figures on screen, then sets data-open-done - the handshake is the content condition',
  result:
    'the exchange driver submits and stops with the result card on screen, then sets data-open-done - the handshake is the content condition',
  fullscreen:
    'the fullscreen state toggles the layout of the cart already on the page - nothing arrives from a fetch after the driver, so the handshake is the whole condition',
};
const unexplainedFloors = [];
const sheetsWithoutObservable = [];
let derivedFloors = 0;
let initialFloors = 0;
let sheetsWithObservable = 0;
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
      if (data.__waitForMissing) {
        notMeasured += 1;
        notMeasuredNeverArrived += 1;
        notMeasuredRows.push(
          `${page}/${state.name} at ${width}px - the state never arrived: waited for ${data.__waitForMissing}`,
        );
        console.log(
          `FAIL  ${page}/${state.name} at ${width}px: NOT MEASURED - the state never arrived: waited for ${data.__waitForMissing}`,
        );
        continue;
      }
      // Identical measurements under two names: either the state was never entered, or the pair is
      // legitimately identical and declared. Silence is not an option for either.
      // THE SIGNATURE IS TEXT AND STRUCTURE. Text alone called pos/default, pos/cart and pos/fullscreen one
      // screen measured twice (they share every word); the control and element counts are what separate them,
      // and a state that never arrived still matches on all four numbers because it is the neighbour.
      const signature = `${data.checked}/${data.tokensChecked ?? 0}/${data.sample ?? ''}/${data.controls ?? 0}ctl/${data.elements ?? 0}el`;
      const twin = signatures.get(signature);
      if (twin && twin !== state.name) {
        const key = `${page}:${width}:${twin}/${state.name}`;
        if (IDENTICAL_PAIRS.has(key)) {
          console.log(
            `  ${twin} and ${state.name} measure identically (${signature}) - declared: ${IDENTICAL_PAIRS.get(key)}`,
          );
        } else {
          notMeasured += 1;
          notMeasuredIdenticalPairs += 1;
          notMeasuredRows.push(
            `${page}/${twin} and ${page}/${state.name} at ${width}px measure identically (${signature}) - a state that measures exactly like its neighbour did not happen, unless it is declared in IDENTICAL_PAIRS`,
          );
          // EVERY REFUSAL THAT EXITS NON-ZERO PRINTS ITS FIRST LINE WITH THE FAIL PREFIX. This line used to be
          // indented prose, and the register's own detector - a line matching ^(FAIL|✖)(\s|:|$) - reported the
          // whole gate as "exited 1 ... WITHOUT A REASON - it printed no FAIL line", then truncated this
          // sentence mid-clause. A red with an unlabelled reason is indistinguishable from a crash, and this one
          // cost several attempts to reproduce. The prefix is the fix; the sentence is unchanged.
          console.log(
            `FAIL  ${page}/${twin} and ${page}/${state.name} at ${width}px measure identically (${signature}) - a state that measures exactly like its neighbour did not happen, unless it is declared in IDENTICAL_PAIRS`,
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
          notMeasuredNothingToLookAt += 1;
          notMeasuredRows.push(
            `${where} - no text node on this screen mixes Arabic with a Latin run, and it carries no code token, so there is no painted order here to judge`,
          );
        }
        // THE LABEL FOLLOWS THE VERDICT. This line used to print with the FAIL prefix whatever the row was:
        // a DECLARED exclusion (counted as excluded, refusing nothing, the gate exiting 0) still printed
        // "FAIL ... NOT MEASURED", and the register's detector reads ^(FAIL|✖) - so a run whose own summary
        // said "1 of them declared exclusions, 0 undeclared" arrived at the register as a red with a reason
        // that contradicted its count. Measured 28 Dec 2026 on 63398f6f, run 52386302141, quarter a.
        // A declared row now prints NOT MEASURED and the declaration's own words; an UNDECLARED row still
        // prints FAIL, because that one does refuse the gate and the label has to say so.
        if (unmeasured.excluded(`${page}:${state.name}`)) {
          console.log(
            `NOT MEASURED  ${where} - declared: no text node on this screen mixes Arabic with a Latin run and it carries no code token, so there is nothing here to judge`,
          );
        } else {
          console.log(
            `FAIL  ${where}: NOT MEASURED - no text node on this screen mixes Arabic with a Latin run, and it carries no code token, so there is no painted order here to judge (and this row is not declared unmeasurable, so it refuses the gate)`,
          );
        }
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
      // THE PANEL ROW MEASURES ITS DECLARED FACTS, NOT A MIXED-RUN COUNT. At 390 the customer state is a
      // full-width sheet that REPLACES the cart, so the cart's mixed runs are not in this DOM at all - the
      // floor of 14 was measured on a layout where the cart stayed visible beside the panel. A count here
      // would be satisfied by an empty panel (it measures 1), so the row names six facts instead and each one
      // is present or the row is red. The mixed-run count is printed beside them and is not the verdict.
      // The cart row at 390 keeps floor 14 and still measures only the cart: it is the row that protects what
      // the old floor was protecting.
      const facts = state.facts?.[width];
      if (facts) {
        // A FACT IS PRESENT IF IT IS IN THE PAGE'S TEXT OR IN A MEASURED LINE. innerText does not put a
        // space at an inline element boundary, so a fact whose Arabic and Latin sit in sibling spans - the
        // catalogue's hand-entered rows, the drawer's «فُتحت في :» line - reads as absent from innerText while
        // being one painted line. The measured lines join with a space, which is what a reader sees.
        // WHITESPACE IS NORMALIZED ON BOTH SIDES, AND ONLY HERE. The measured lines keep their raw text - that
        // is what the count is a count of - but a fact is a run of words, and the DOM indents between two
        // sibling spans, so «فُتحت في : 16 ديسمبر 2026» is one painted line whose source is three text nodes
        // with a newline between them. Measured 28 Dec 2026: two cashier facts read as absent for exactly
        // that reason while the probe printed both lines.
        const norm = (t) => t.replace(/\s+/g, ' ').trim();
        const haystack = norm(`${data.pageText ?? ''}\n${(data.lineTexts ?? []).join('\n')}`);
        const missing = facts.filter((f) => !haystack.includes(norm(f)));
        const note = state.factsNote
          ? ` - ${state.factsNote.replace('{width}', String(width))}`
          : state.name === 'default only'
            ? ' - each fact is a value this page is given and is built to show, so a missing one is content that left the page'
            : '';
        console.log(
          `${where}: declared facts ${facts.length - missing.length}/${facts.length} present` +
            ` (${data.checked} mixed line(s) beside them, not the verdict)${note}`,
        );
        if (missing.length) {
          console.log(`  MISSING  ${missing.join(' / ')}`);
          coverageShortfalls.push({
            page,
            state: state.name,
            width,
            measured: facts.length - missing.length,
            floor: facts.length,
            reason:
              `the panel no longer shows ${missing.length} of its ${facts.length} declared fact(s): ` +
              `${missing.join(' / ')}. A declared fact that left the screen is a finding, not a thin sample.`,
          });
        }
        for (const f of data.findings) allFindings.push({ page, state: state.name, width, ...f });
        continue;
      }
      // The count is printed per state, not summed per page: a state that measured two
      // runs is a thin sample and the reader should see that rather than a total. A state
      // under its floor is a finding, because the next thing to happen is it reaching zero
      // while the row still reads as a pass.
      const floor = typeof state.min === 'number' ? state.min : (state.min?.[width] ?? 0);
      const thin = data.checked < floor;
      // THE DERIVATION PRINTS BESIDE THE NUMBER. A floor without one is a number somebody chose; the next
      // reader cannot tell a measurement from a habit, and that is how a floor gets "tidied" down.
      const derivation = typeof state.derived === 'string' ? state.derived : state.derived?.[width];
      if (floor > 0) {
        if (derivation) derivedFloors += 1;
        else if (INITIAL_IMPORT_FLOORS.has(state.name)) initialFloors += 1;
        else unexplainedFloors.push(`${where} (floor ${floor})`);
      }
      if (/(^|&)(open|type|click)=/.test(state.suffix ?? '')) {
        if (state.waitFor || state.facts || OBSERVABLE_EXEMPT[state.name]) sheetsWithObservable += 1;
        else sheetsWithoutObservable.push(`${where} - names no waitFor and declares no facts`);
      }
      console.log(
        `${where}: ${data.checked} mixed Arabic/Latin lines checked, ${data.findings.length} on the wrong side` +
          (floor > 0
            ? ` (floor ${floor}${thin ? ' - BELOW FLOOR' : ''}${derivation ? ` - ${derivation}` : ''})`
            : state.notCoverage
              ? ` (no floor - NOT A COVERAGE ROW: ${state.notCoverage})`
              : ' (NO FLOOR AND NO DECLARATION - this row cannot refuse)'),
      );
      if (floor === 0 && !state.notCoverage) unrefusable += 1;
      printFindings(data.findings);
      if (thin) {
        // WHICH LINES IT DID MEASURE, so "one run left" can be named instead of guessed.
        for (const line of (data.lineTexts ?? []).slice(0, 12)) console.log(`    measured «${line.slice(0, 70)}»`);
        coverageShortfalls.push({
          page,
          state: state.name,
          width,
          measured: data.checked,
          floor,
          // THE SENTENCE NAMED ONE CAUSE AND THERE ARE TWO. It said "content left this state" for every
          // shortfall; on 31 Dec 2026 the parked row was below its floor because the probe counted before the
          // list's own fetch resolved, and three runs of the same tree then counted 19 where CI had counted 11.
          // A shortfall is a fact about the count; which of the two causes it is has to be found out, and the
          // next step says so rather than asserting the answer.
          reason:
            `measured ${data.checked} lines, below the floor of ${floor} for this state: too few mixed lines ` +
            'rendered. Find out which of the two it is - the content left the state, or the row measured before ' +
            'its content arrived (name the observable it waits for) - and re-choose the floor in the same ' +
            'commit only if it is the first, saying why.',
        });
      }
      for (const f of data.findings) allFindings.push({ page, state: state.name, width, ...f });
    }
  }
}
chrome.kill();

console.log(
  // THE THREE NUMBERS DESCRIBE ONE POPULATION, AND THE EXCLUSIONS ARE THE MISSING TERM. Measured
  // 28 Dec 2026 on cashier,returns,exchange at 390: the line read "4 page-state-width rows: 3 measured
  // and 1 measured nothing; 0 refusal(s) = 0 identical + 0 nothing to look at + 0 never arrived" - a row
  // counted as not measured with no refusal anywhere, and the reader left to work out from the
  // exclusions block far below that the missing term was a declaration. A summary line whose terms do
  // not add up to its own row count is the defect this file already fixed once; this closes the last gap.
  `${rows} page-state-width rows: ${measured} measured and ${rows - measured} measured nothing ` +
    `(${excludedRows} of them declared exclusions, named below; ${rows - measured - excludedRows} undeclared, and an undeclared row that measured nothing refuses this gate); ` +
    `${notMeasured} refusal(s) = ${notMeasuredIdenticalPairs} identical pair(s) among the measured rows + ` +
    `${notMeasuredNothingToLookAt} row(s) with nothing to look at + ${notMeasuredNeverArrived} state(s) that never arrived; ${checked} lines checked, ` +
    `${allFindings.length} findings, ${coverageShortfalls.length} coverage shortfall(s), ` +
    `${unrefusable} row(s) with no floor and no declaration`,
);
console.log(
  `render timezone: ${PINNED_TZ} (pinned; the page reported it back)`,
);
console.log(
  `  floor provenance: ${derivedFloors + initialFloors + unexplainedFloors.length} floor(s) - ` +
    `${derivedFloors} carry a derivation, ${initialFloors} are listed as initial-import floors ` +
    `(aa34d5e, 29 Dec 2026), ${unexplainedFloors.length} unexplained`,
);
if (unexplainedFloors.length > 0) {
  console.log(
    '  UNEXPLAINED FLOORS - a floor with no note is a floor nobody can defend. Say when and from what it was derived, or list it as an initial-import floor with its date:',
  );
  for (const f of unexplainedFloors) console.log(`    ${f}`);
}
console.log(
  `  sheet observables: ${sheetsWithObservable + sheetsWithoutObservable.length} row(s) open a sheet - ` +
    `${sheetsWithObservable} name an observable (a waitFor selector or their own facts), ` +
    `${sheetsWithoutObservable.length} do not`,
);
if (sheetsWithoutObservable.length > 0) {
  console.log(
    '  SHEETS WITH NO OBSERVABLE - a row that opens a sheet and waits only for a duration measures the loader, not the screen:',
  );
  for (const f of sheetsWithoutObservable) console.log(`    ${f}`);
}
if (coverageShortfalls.length > 0) {
  console.log(
    '\nCOVERAGE SHORTFALLS - these rows were NOT JUDGED: too few mixed lines rendered to tell a wrong order from a thin page',
  );
  for (const c of coverageShortfalls) {
    console.log(
      `  ${c.page}/${c.state} at ${c.width}px: ${c.measured} lines measured against a floor of ${c.floor} - ${c.reason}`,
    );
  }
  console.log(
    '  a shortfall is not a defect and not a pass: the row refuses, and the next step is to find out which of the two it is - the content left the state, or the row measured before its content arrived.',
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
  console.log(`  the ${notMeasuredRows.length} row(s) that refused, by name:`);
  for (const row of notMeasuredRows) console.log(`    ${row}`);
}
process.exit(
  allFindings.length > 0 ||
  coverageShortfalls.length > 0 ||
  notMeasured > 0 ||
  unrefusable > 0 ||
  unexplainedFloors.length > 0 ||
  sheetsWithoutObservable.length > 0
    ? 1
    : 0,
);
