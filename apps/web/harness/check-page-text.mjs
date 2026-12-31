// Page-text gate: nothing on a product screen that is not product copy.
//
// This exists because a sentence I wrote as a comment in our working conversation
// was rendered into the sale screen and shipped as evidence. It was a `//` comment
// in JSX children position, so React printed it as text. The rule that catches it
// without knowing the sentence: an Arabic screen (dir=rtl, lang=ar) must not
// contain a Latin-script sentence. Plus the strings that must never appear at all -
// placeholder markers, agent identifiers, commit hashes, and the phrases from this
// programme that leaked once.
//
// Usage: node harness/check-page-text.mjs [page...] [--widths 1440,390]
// Exit 1 on any hit. HARNESS_PLANT_TEXT=1 injects a Latin paragraph first, so the
// gate can be seen going red for the reason it exists.
// PROVED TO FIRE, three plants, one per arm, because a plant that only proves one arm is coverage that does not
// exist: HARNESS_PLANT_TEXT=1 (English prose), =marker (a leaked placeholder/agent marker), =latinrun (a Latin
// script run on an Arabic screen). Each was run and each went red naming the planted sentence; the tree without the
// plant passes. Re-run with: HARNESS_PLANT_TEXT=marker node harness/check-page-text.mjs purchases
// THE OTHER ARM: the same tree with no plant passes, printing the pages and widths it examined. The three plants are
// the failing arm; the clean run is the passing one.
import { spawn } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { attachFetch } from './net.mjs';

const argv = process.argv.slice(2);
const widthArg = argv.indexOf('--widths');
const widths = (widthArg === -1 ? '1440,390' : argv[widthArg + 1]).split(',').map((n) => n.trim());
const pages = argv.filter((a, i) => !a.startsWith('--') && (widthArg === -1 || i !== widthArg + 1));
// THE PAGE LIST IS DERIVED, NOT REMEMBERED. It was five pages out of thirty-four, which is a gate that
// measures the pages someone remembered - and `inventory`, the page that printed four paragraphs of English
// on its expiry cards, was not one of them. The list now comes from harness/target-size-pages.json, which
// already has to account for every route in src/app; a page the harness cannot render fails rather than
// falling back, because the harness writes data-harness-page and a fallback says so.
const PAGE_BOOK = new URL('./target-size-pages.json', import.meta.url).pathname;
const book = existsSync(PAGE_BOOK) ? JSON.parse(readFileSync(PAGE_BOOK, 'utf8')) : { mapping: {} };
const DERIVED = [
  ...new Set([
    ...Object.values(book.mapping ?? {}).filter((v) => typeof v === 'string'),
    ...(book.harness_only ?? []),
  ]),
];
// A PAGE WHOSE CONTENT IS ON PAPER IS NOT ON SCREEN. receipt sits in harness_only, so every page sweep
// walked it, found nothing on the display and reported a pass - the exact failure harness/print-only.mjs
// was written for. The page list names the print-only pages now, each sweep subtracts them, and the run
// says so rather than counting an empty page as clean. render.mjs measures them under print emulation.
const PRINT_ONLY = new Set(book.print_only ?? []);
// `ALL_PAGES` was never defined: this line threw the moment the script loaded, so the sweep the
// comment above describes never ran. The list it means is DERIVED, the one built two lines up.
const SWEEP_PAGES = DERIVED.filter((page) => !PRINT_ONLY.has(page));
if (PRINT_ONLY.size) {
  console.log(
    `  print-only page(s) not swept here: ${[...PRINT_ONLY].join(', ')} - their content is not on the display; render.mjs measures them under print emulation`,
  );
}
const PAGES = pages.length ? pages.filter((p) => !PRINT_ONLY.has(p)) : SWEEP_PAGES;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Latin text that is legitimately on the screen, with a reason per entry. Anything
// not listed fails. A catalogue medicine's scientific name is product data; the
// /design route is the specimen page, not a product screen.
const ALLOW_FILE = 'harness/page-text.allow.json';
const ALLOW = existsSync(ALLOW_FILE) ? JSON.parse(readFileSync(ALLOW_FILE, 'utf8')) : {};

// THE FIVE REGIONS THIS GATE EXCUSES, AND WHY EACH IS NOT THE PRODUCT'S COPY TO TRANSLATE.
//
// THE RULE IS STILL "NO LATIN PROSE ON AN ARABIC SCREEN". What changed is that a handful of sentences on this
// tree are not interface copy: an authority's refusal text (at two responsive positions), a registered product
// name, an audit record of what a server said, and a licence notice the library requires verbatim. None of them
// can be translated without inventing something, and rewriting the fixtures into Arabic would make the screen
// unrepresentative - a gate passed by lying about the product.
//
// SCOPE IS AN ELEMENT IDENTITY, NOT A PAGE, A ROUTE OR AN ATTRIBUTE. Each entry names the page it applies to and
// the element's position in that page's tree, with no index on a repeated element (a table row, a list item) so
// the region follows the row rather than one row's number. NO ENTRY IS ANCHORED ON dir="ltr" OR ANY OTHER
// ATTRIBUTE: a developer who wanted a Latin label past this gate would only have to write dir="ltr" on it, and
// the declaration is evidence about the text, never a licence for it. Every path below was read off the rendered
// DOM with a probe (chrome + CDP, the same mechanism this gate uses), attributes stripped.
const EXEMPT_REGIONS = [
  {
    id: 'about-nlm-notice',
    page: 'about',
    path: 'div > div > div:nth-of-type(1) > div > main > div > div:nth-of-type(5) > div:nth-of-type(2) > ul > li:nth-of-type(2) > p:nth-of-type(2)',
    reason:
      "the NLM licence notice, which the library requires shown verbatim; THE PRODUCT ALREADY TELLS THE READER SO IN ARABIC on the line above it (src/lib/i18n.ts:1952-1953), so this region is the product's own decision rather than an exemption we invented",
    source: 'src/app/(app)/about/page.tsx:336-341; src/lib/i18n.ts:1952-1955',
  },
  {
    id: 'compliance-eta-refusal',
    page: 'compliance',
    path: 'div > div > div:nth-of-type(1) > div > main > div > div:nth-of-type(4) > div:nth-of-type(2) > div > table > tbody > tr > td:nth-of-type(3) > div > div > p:nth-of-type(2)',
    reason:
      "the Egyptian Tax Authority's own refusal text, rendered as the authority returned it; the product cannot translate an authority's response without inventing one",
    source: 'src/components/ereceipt-reason.tsx:32; harness/fixtures/compliance.ts:172 and :177',
  },
  {
    id: 'compliance-eta-refusal-390',
    page: 'compliance',
    path: 'div > div > div:nth-of-type(1) > div > main > div > div:nth-of-type(4) > div:nth-of-type(2) > div > ul > li > div:nth-of-type(3) > div > div > p:nth-of-type(2)',
    reason:
      'THE SAME AUTHORITY TEXT AT 390, where the responsive layout puts it in a card list rather than a table cell. A second entry rather than a looser path: a path matching both positions would have to stop naming the element, and would then exempt whatever else landed there. li carries no index so the region follows the row; if the layout moves again this row goes RED and says so rather than passing silently.',
    source: 'src/components/ereceipt-reason.tsx:32; harness/fixtures/compliance.ts:172 and :177',
  },
  {
    id: 'audit-record-sentence',
    page: 'audit',
    path: 'div > div > div:nth-of-type(1) > div > main > div > div:nth-of-type(5) > div > div:nth-of-type(1) > table > tbody > tr > td:nth-of-type(7) > div > span',
    reason:
      'a sentence recorded IN an audit entry - what a server said about an event, kept as the record; translating the record would falsify it',
    source: 'src/app/(app)/audit/page.tsx:1018-1019 (GLOSS_TEXT_KEYS decision/note/reason/error); harness/audit-data.ts:106',
  },
  {
    id: 'catalog-product-name',
    page: 'catalog',
    path: 'div > div > div:nth-of-type(1) > div > main > div > div:nth-of-type(3) > div > div:nth-of-type(1) > div > table > tbody > tr > td:nth-of-type(1) > div > div > span:nth-of-type(2)',
    reason:
      'the registered trade name of a medicine as the pharmacy stocks it; a product name in Latin is a property of the catalogue data, and the Arabic name is rendered beside it',
    source: 'src/app/(app)/catalog/page.tsx:39-40 (trade_name / trade_name_ar)',
  },
];

// WHAT MAKES A LATIN RUN A SENTENCE RATHER THAN A NAME.
//
// The rule this gate enforces is "no English prose on an Arabic screen", and the population it used to
// read was "three or more Latin words in a row". That flagged «Salbutamol / Ventolin inhaler» - a
// catalogue medicine's names, product data, on the one screen where product data belongs. A gate that
// reports correct work stops being able to report the defect it exists for, so the population is prose:
//
//   a function word (the, is, from, with, you, that ...) - prose is built from them and names are not, or
//   a run that ends in a full stop, question or exclamation - a sentence has a terminator, or
//   a run with a comma and four or more words - a clause, not a name.
//
// Measured both ways in SELF_TEST below, which runs on every invocation.
const FUNCTION_WORD =
  /\b(the|an|is|are|was|were|be|been|being|this|that|these|those|from|with|and|or|but|not|you|your|we|our|it|its|to|of|in|on|at|by|as|has|have|had|will|would|can|could|should|do|does|did|if|when|while|for|so|than|then|there|here|my|me|he|she|they|them|his|her|their|what|which|who|how|why|all|any|some|no|more|most|only|also|just)\b/i;

function looksLikeProse(run) {
  const text = run.replace(/\s+/g, ' ').trim();
  const words = text.split(' ').filter(Boolean);
  if (words.length < 3) return false;
  if (FUNCTION_WORD.test(text)) return true;
  if (/[.!?]$/.test(text)) return true;
  if (text.includes(',') && words.length >= 4) return true;
  return false;
}

const SELF_TEST = [
  ['This is a leaked sentence from a working conversation', true, 'the plant: English prose'],
  ['Salbutamol / Ventolin inhaler', false, 'a catalogue medicine name, which is product data'],
  ['Clavulanic acid', false, 'a scientific name'],
  ['Insulin glargine', false, 'a scientific name'],
  ['Pay now please.', true, 'prose with no function word, caught by its terminator'],
  ['Batch A-3A, 12 packs, expiry 2027', true, 'a data row that reads as a clause'],
  ['PharmaOS', false, 'the product name'],
  ['Vitamin D', false, 'a supplement name'],
];
for (const [sample, expected, why] of SELF_TEST) {
  const got = looksLikeProse(sample);
  if (got !== expected) {
    console.log(
      `page-text self-test FAILED: "${sample}" classified ${got ? 'prose' : 'a name'}, expected ${expected ? 'prose' : 'a name'} - ${why}`,
    );
    process.exit(1);
  }
}

// Strings that must never be visible on a product screen.
const FORBIDDEN = ['TODO', 'FIXME', 'lorem ipsum', 'agent-01', 'chat_events', 'inbound_agent_chat'];

async function measure(page, W, H) {
  // Only this page's regions travel into the page: an exemption that named no page would exempt the same element
  // position on every screen, which is a route-wide allowance wearing a region's clothes.
  const REGIONS_HERE = EXEMPT_REGIONS.filter((r) => r.page === page).map((r) => ({ id: r.id, path: r.path }));
  const PORT = 9450 + Math.floor(Math.random() * 40);
  const chrome = spawn(
    process.env.CHROME ?? '/usr/bin/google-chrome-stable',
    [
      '--headless=new',
      '--no-sandbox',
      '--disable-gpu',
      '--disable-dev-shm-usage',
      '--hide-scrollbars',
      `--remote-debugging-port=${PORT}`,
      `--window-size=${W},${H}`,
      `--user-data-dir=/tmp/chrome-text-${W}-${page}`,
      `file:///tmp/harness/dist/page.html?theme=light&page=${page}${page === 'pos' ? '&cart=1' : ''}`,
    ],
    { stdio: 'ignore' },
  );
  let ws;
  let id = 0;
  const pending = new Map();
  const send = (m, p = {}) =>
    new Promise((res) => {
      const n = ++id;
      pending.set(n, res);
      ws.send(JSON.stringify({ id: n, method: m, params: p }));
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
      /* not listening yet */
    }
    await sleep(250);
  }
  if (!ws) {
    chrome.kill();
    return { error: 'no chrome target' };
  }
  await new Promise((r) => ws.addEventListener('open', r));
  ws.addEventListener('message', (event) => {
    const m = JSON.parse(event.data);
    if (m.id && pending.has(m.id)) {
      pending.get(m.id)(m.result);
      pending.delete(m.id);
    }
  });
  await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', {
    width: Number(W),
    height: Number(H),
    deviceScaleFactor: 1,
    mobile: Number(W) < 500,
  });
  await sleep(2200);
  // THREE PLANTS, because this gate has three arms and a plant that only proves one of them is coverage that
  // looks like coverage. `1` is English prose; `marker` is a comment marker that reached rendered text;
  // `latinrun` is seven Latin words with no punctuation and no function word, so the prose heuristic cannot
  // see it and only the language-independent codepoint arm can.
  const plantText =
    process.env.HARNESS_PLANT_TEXT === '1'
      ? 'This is a leaked sentence from a working conversation'
      : process.env.HARNESS_PLANT_TEXT === 'marker'
        ? 'ملاحظة /* داخل النص المرئي'
        : process.env.HARNESS_PLANT_TEXT === 'latinrun'
          ? 'Salbutamol Ventolin inhaler packs expiry batch price label'
          : null;
  if (plantText) {
    await send('Runtime.evaluate', {
      expression: `(() => { const p = document.createElement('p'); p.textContent = ${JSON.stringify(plantText)}; document.body.appendChild(p); })()`,
    });
    await sleep(200);
  }
  const out = await send('Runtime.evaluate', {
    expression: `(() => {
      const rtl = getComputedStyle(document.documentElement).direction === 'rtl';
      const text = document.body.innerText;
      // THE REGION SPLIT HAPPENS PER TEXT NODE, NOT PER PAGE. A sentence inside an excused region is recorded as
      // excused with its region name and the text it matched; everything else is measured by the rule. Moving a
      // sentence out of a region therefore puts it straight back under the rule, which is the whole point.
      const REGIONS = ${JSON.stringify(REGIONS_HERE)};
      const seg = (el) => {
        const sibs = el.parentElement ? [...el.parentElement.children].filter((s) => s.tagName === el.tagName) : [];
        const i = sibs.length > 1 ? ':nth-of-type(' + (sibs.indexOf(el) + 1) + ')' : '';
        return el.tagName.toLowerCase() + i;
      };
      const pathOf = (node) => {
        const parts = [];
        let el = node.nodeType === 3 ? node.parentElement : node;
        while (el && el !== document.body && el !== document.documentElement) {
          parts.unshift(seg(el));
          el = el.parentElement;
        }
        return parts;
      };
      const bare = (s) => s.replace(/:nth-of-type\\(\\d+\\)$/, '');
      const matches = (path, region) => {
        const want = region.path.split(' > ');
        if (path.length !== want.length) return false;
        return want.every((w, i) => w === path[i] || (w.indexOf(':nth-of-type(') === -1 && bare(path[i]) === w));
      };
      const latinSentences = [];
      const excused = [];
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      while (walker.nextNode()) {
        const n = walker.currentNode;
        const t = n.nodeValue || '';
        if (!/[A-Za-z]/.test(t)) continue;
        const path = pathOf(n);
        const region = REGIONS.find((r) => matches(path, r));
        for (const m of t.matchAll(/[A-Za-z][A-Za-z'’,.:-]*(?:\\s+[A-Za-z][A-Za-z'’,.:-]*){2,}/g)) {
          const s = m[0].slice(0, 90);
          if (region) excused.push({ region: region.id, text: s });
          else latinSentences.push(s);
        }
      }
      return JSON.stringify({ rtl, lang: document.documentElement.lang, latinSentences, excused, text: text.slice(0, 4000) });
    })()`,
    returnByValue: true,
  });
  chrome.kill();
  if (!out.result?.value) return { error: 'no measurement' };
  return JSON.parse(out.result.value);
}

let failures = 0;
let notMeasured = 0;
let checked = 0;
for (const page of PAGES) {
  for (const W of widths) {
    const d = await measure(page, W, 900);
    if (d.error) {
      console.log(`${page} at ${W}px: ${d.error}`);
      failures += 1;
      continue;
    }
    checked += 1;
    // THE PAGE'S OWN DECLARATION IS NOT THE PREMISE. A gate that asks the page what it is and then checks
    // whether it is that can pass on a page that lies about itself - which is exactly what happened: this gate
    // evaluated `inventory` as `dir ltr, lang en`, so its rule never applied and it reported zero on a screen
    // with English paragraphs on it. Two language-independent checks below close that, and a page that does not
    // declare Arabic is NOT MEASURED rather than passed.
    const arabic = d.rtl && (d.lang ?? '').startsWith('ar');
    const allow = ALLOW[`${page}@${W}`] ?? {};
    const latin = arabic
      ? d.latinSentences.filter((sentence) => {
          if (allow['*']) return false;
          if (Object.keys(allow).some((allowed) => sentence.includes(allowed))) return false;
          return looksLikeProse(sentence);
        })
      : [];
    const excused = d.excused ?? [];
    const forbidden = FORBIDDEN.filter((f) => d.text.toLowerCase().includes(f.toLowerCase()));
    console.log(`${page} at ${W}px, dir ${d.rtl ? 'rtl' : 'ltr'}, lang ${d.lang || 'unset'}`);
    console.log(`  Latin sentences on an Arabic page: ${latin.length}`);
    for (const s of latin.slice(0, 8)) console.log(`    ${s}`);
    // WHAT WAS EXCUSED IS PRINTED WITH THE TEXT IT MATCHED. A row that quietly excused a region would be the same
    // defect as a scope line that reads like a clean row: the reader has to see what the exemption took out of the
    // measurement, and a selector that swept in more than it should shows up here instead of going green.
    if (excused.length) {
      const byRegion = new Map();
      for (const e of excused) byRegion.set(e.region, (byRegion.get(e.region) ?? 0) + 1);
      console.log(
        `  exempt region(s), ${excused.length} sentence(s) excused: ${[...byRegion].map(([id, n]) => `${id} (${n})`).join(', ')}`,
      );
      for (const e of excused.slice(0, 4)) console.log(`    [${e.region}] ${e.text}`);
    }
    console.log(
      `  forbidden strings present: ${forbidden.length}${forbidden.length ? ` (${forbidden.join(', ')})` : ''}`,
    );
    // LANGUAGE-INDEPENDENT, so neither depends on the page telling the truth about itself.
    //
    // 1. A comment marker in rendered text. `/*` or `*/` on a screen is a leak whatever language the page
    //    claims - and a JSX comment in children position prints as text, which is the defect this file was
    //    written for.
    // 2. A Latin run of more than six words on a page whose visible text is more than 80% Arabic by codepoint.
    //    No dir and no lang: the text itself says which language the page is.
    const markers = (d.text.match(/\/\*|\*\//g) ?? []).length;
    const arabicChars = (d.text.match(/[\u0600-\u06FF]/g) ?? []).length;
    const latinLetters = (d.text.match(/[A-Za-z]/g) ?? []).length;
    // Printed as a whole percent, so it is compared as a whole percent: a page at 0.804 and one at 0.796 both
    // print "80%", and a note that fires for one and not the other is a note the reader cannot reconcile.
    const arabicRatio =
      arabicChars + latinLetters === 0
        ? 0
        : Math.round((arabicChars / (arabicChars + latinLetters)) * 100) / 100;
    const longRuns =
      arabicRatio > 0.8
        ? (d.text.match(/[A-Za-z][A-Za-z'’-]*(?:[ ,.]+[A-Za-z][A-Za-z'’-]*){6,}/g) ?? []).filter(
            // THE SAME EXCUSED SET AS THE OTHER ARM, NOT A SECOND DERIVATION. This arm reads the page's whole
            // text, so it sees the sentences the regions already took out of the prose arm; charging them here
            // would let a region be excused in one arm and charged in the other. One computation, two arms.
            (run) => !excused.some((e) => run.includes(e.text) || e.text.includes(run)),
          )
        : [];
    if (markers) {
      console.log(`  comment markers in rendered text: ${markers}`);
      failures += 1;
    }
    if (longRuns.length) {
      console.log(
        `  Latin runs over six words on a page that is ${Math.round(arabicRatio * 100)}% Arabic by codepoint: ${longRuns.length}`,
      );
      for (const run of longRuns.slice(0, 4)) console.log(`    ${run.slice(0, 120)}`);
      failures += 1;
    }
    if (!arabic) {
      console.log(
        `  NOT MEASURED for the Arabic-page rule: this page reports dir ${d.rtl ? 'rtl' : 'ltr'}, lang ${d.lang || 'unset'} - the rule could not apply, so this row is not a pass`,
      );
      notMeasured += 1;
    }
    if (latin.length > 0 || forbidden.length > 0) failures += 1;
  }
}
console.log(
  `pages checked ${checked}, failures ${failures}, not measured for the Arabic rule ${notMeasured}`,
);
process.exit(failures > 0 ? 1 : 0);
