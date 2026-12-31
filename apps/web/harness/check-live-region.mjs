// ANNOUNCED GATE: a live region that renders nothing announces nothing.
//
// THE INSTANCE, 2026-12-20. The settings screen's error state renders <QueryError>, which carries
// role="status" aria-live="polite" and, in the failure state, no text at all: `S8setError` measured
// `visible: false, textLength: 0` in all four arms and both themes, while the failure sentence was painted
// on screen. A manager using a screen reader got silence from the one state that exists to tell them
// something went wrong. The element was there, with the right role, and it said nothing.
//
// THE RULE: every element that carries role="status", role="alert", aria-live or aria-atomic, and is
// rendered, must have non-empty text content at the moment it renders.
//
// PRESENCE IS NOT ANNOUNCEMENT, so the probe reads TEXT, and it reads it after the page has painted and
// after two animation frames - a region that gets its text on a later tick must be given that tick, or the
// gate fails a correct screen. What it cannot see is whether the text arrives after that: an announcement
// that lands a second later passes here and may still be too late for a person. That limit is stated rather
// than hidden.
//
// VISUALLY HIDDEN IS NOT UNRENDERED. A live region is allowed to be sr-only - that is the standard pattern
// for an announcement nobody needs to see twice - so this gate does not require a visible box. It requires
// that the element is in the accessibility tree: not display:none, not visibility:hidden, not [hidden], and
// not inside anything that is.
//
// A PAGE WITH NO LIVE REGION IS NOT A PASS. It is NOT MEASURED, printed with its reason, because a gate that
// counts silence on a page that never speaks as a clean result is the defect it was written for.
//
// THE PLANT, BOTH WAYS. `--plant` injects a filled role="status" (must not be flagged) and then empties it
// (must be flagged). A gate that has only ever said "clean" cannot be told from one that is broken.
//
// Usage: node harness/check-live-region.mjs [--pages a,b] [--widths 390,1440] [--plant] [--fail-pass]

import { spawn } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { attachFetch } from './net.mjs';

const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = argv.indexOf(flag);
  return at === -1 ? fallback : argv[at + 1];
};
const WIDTHS = value('--widths', '390,1440')
  .split(',')
  .map(Number)
  .filter((n) => Number.isFinite(n) && n > 0);
const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
const CHROME = process.env.CHROME || '/usr/bin/google-chrome-stable';
const PORT = Number(process.env.LIVE_REGION_PORT || 9447);
const PLANT = argv.includes('--plant');
// The failure pass costs a second navigation per page. It is on by default because the state this gate was
// written for only exists when a request fails; --no-fail-pass turns it off for a quick look.
const FAIL_PASS = !argv.includes('--no-fail-pass');

const pageBook = JSON.parse(
  readFileSync(new URL('./target-size-pages.json', import.meta.url), 'utf8'),
);
const ALL_PAGES = [
  ...new Set([
    ...Object.values(pageBook.mapping).filter((v) => typeof v === 'string'),
    ...(pageBook.harness_only ?? []),
  ]),
];
const PRINT_ONLY = new Set(pageBook.print_only ?? []);
const SWEEP_PAGES = ALL_PAGES.filter((page) => !PRINT_ONLY.has(page));
const requested = value('--pages', '');
const unknown = requested
  ? requested
      .split(',')
      .map((p) => p.trim())
      .filter((p) => p && !ALL_PAGES.includes(p))
  : [];
if (unknown.length) {
  console.error(
    `NOT RUN  unknown page(s): ${unknown.join(', ')} - they are not harness pages, and ?page=<x> falls back to home`,
  );
  process.exit(2);
}
const PAGES = requested
  ? SWEEP_PAGES.filter((p) =>
      requested
        .split(',')
        .map((x) => x.trim())
        .includes(p),
    )
  : SWEEP_PAGES;

const PROBE = `(() => {
  const SEL = '[role="status"],[role="alert"],[aria-live],[aria-atomic]';
  const inTree = (el) => {
    for (let n = el; n && n !== document.documentElement; n = n.parentElement) {
      if (n.nodeType !== 1) continue;
      const cs = getComputedStyle(n);
      if (cs.display === 'none' || cs.visibility === 'hidden') return false;
      if (n.hasAttribute('hidden')) return false;
    }
    return true;
  };
  const regions = [];
  for (const el of document.querySelectorAll(SEL)) {
    if (!inTree(el)) continue;
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    const text = (el.textContent || '').replace(/\\s+/g, ' ').trim();
    // sr-only is a legitimate way to announce: a 1px clipped box, not a display:none one.
    const clipped =
      (r.width <= 1 || r.height <= 1 || cs.clip !== 'auto' || cs.clipPath !== 'none') &&
      cs.position === 'absolute';
    regions.push({
      tag: el.tagName.toLowerCase(),
      cls: String(el.className || '').slice(0, 50),
      role: el.getAttribute('role') || '',
      live: el.getAttribute('aria-live') || '',
      atomic: el.getAttribute('aria-atomic') || '',
      len: text.length,
      text: text.slice(0, 60),
      box: Math.round(r.width) + 'x' + Math.round(r.height),
      srOnly: clipped,
      children: el.children.length,
    });
  }
  // WHAT THE SCREEN PAINTS AS A FAILURE. The product's convention is text-danger for a refusal or a failed
  // read, and a state that paints one and announces nothing is the defect this gate exists for: the settings
  // error state renders <QueryError>'s sentence in a <p class="text-danger"> with no live region carrying it,
  // so the only live region on the page is the toast host, empty because nothing was toasted.
  // NOT EVERY RED WORD IS A FAILURE. text-danger is the product's colour for a delete control, a zero count
  // and a status badge as well as for a refusal, so the arm asks for a failure SENTENCE: a phrase that says
  // something did not work. Without this the state arm fired on «حذف» and on «0» and would have taught every
  // reader to skip it.
  const FAILURE = /تعذر|تعذّر|فشل|لم يتم|لم نتمك|غير متاح|خطأ|أعد المحاولة|لا يمكن/;
  const danger = [];
  for (const el of document.querySelectorAll('[class*="text-danger"]')) {
    if (!inTree(el)) continue;
    const text = (el.textContent || '').replace(/\\s+/g, ' ').trim();
    if (text.length < 12 || !FAILURE.test(text)) continue;
    if (el.closest('button, a')) continue;
    danger.push({ tag: el.tagName.toLowerCase(), len: text.length, text: text.slice(0, 80) });
  }
  // A SUMMARY IS THE ONE DISCLOSURE THE BROWSER ANNOUNCES FOR FREE, and it announces the summary's own text -
  // so a summary that says «التفاصيل» tells a screen-reader user there are details without saying what they
  // are about, and an empty one tells them nothing at all. This gate cannot judge whether the words are the
  // right words; it can require that there are words, and it prints every summary so a reader can judge the
  // rest. A summary with no text is a failure.
  const summaries = [];
  for (const el of document.querySelectorAll('summary')) {
    if (!inTree(el)) continue;
    const text = (el.textContent || '').replace(/\\s+/g, ' ').trim();
    const r = el.getBoundingClientRect();
    summaries.push({
      text: text.slice(0, 80),
      len: text.length,
      box: Math.round(r.width) + 'x' + Math.round(r.height),
      cls: String(el.className || '').slice(0, 40),
    });
  }
  return JSON.stringify({ regions, danger, summaries, paths: (window.__allPaths || []).slice(-12) });
})()`;

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const chrome = spawn(CHROME, [
  '--headless=new',
  '--disable-gpu',
  '--no-sandbox',
  '--hide-scrollbars',
  `--user-data-dir=/tmp/chrome-live-${process.pid}`,
  '--allow-file-access-from-files',
  `--remote-debugging-port=${PORT}`,
  'about:blank',
]);
chrome.stderr.on('data', () => {});
process.on('exit', () => chrome.kill('SIGKILL'));
const json = async (p) => (await attachFetch(`http://127.0.0.1:${PORT}${p}`)).json();
let wsUrl;
for (let i = 0; i < 80 && !wsUrl; i += 1) {
  try {
    const v = await json('/json/version');
    if (v.webSocketDebuggerUrl) wsUrl = v.webSocketDebuggerUrl;
  } catch {
    /* Chrome is not listening yet; the loop polls until it is. */
  }
  if (!wsUrl) await wait(250);
}
if (!wsUrl) {
  console.error('NOT RUN  chrome never answered, so no live region was read');
  process.exit(2);
}
const sock = new WebSocket(wsUrl);
await new Promise((r) => sock.addEventListener('open', r, { once: true }));
let id = 0;
const pending = new Map();
sock.addEventListener('message', (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) {
    pending.get(m.id)(m);
    pending.delete(m.id);
  }
});
const send = (method, params = {}, sessionId) => {
  id += 1;
  const msg = { id, method, params };
  if (sessionId) msg.sessionId = sessionId;
  sock.send(JSON.stringify(msg));
  return new Promise((r) => pending.set(id, r));
};
const { result: target } = await send('Target.createTarget', { url: 'about:blank' });
const { result: attached } = await send('Target.attachToTarget', {
  targetId: target.targetId,
  flatten: true,
});
const S = attached.sessionId;
await send('Page.enable', {}, S);
await send('Runtime.enable', {}, S);

const read = async (url, width) => {
  await send(
    'Emulation.setDeviceMetricsOverride',
    { width, height: width < 500 ? 844 : 1000, deviceScaleFactor: 1, mobile: width < 500 },
    S,
  );
  await send('Page.navigate', { url }, S);
  // PAINT, THEN TWO FRAMES. A region that fills on the next tick gets its tick; the settings defect survives
  // both, because nothing ever fills it.
  await wait(1600);
  await send(
    'Runtime.evaluate',
    {
      expression: 'new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))',
      awaitPromise: true,
    },
    S,
  );
  const ev = await send('Runtime.evaluate', { expression: PROBE, returnByValue: true }, S);
  return JSON.parse(ev.result.result.value || '{"regions":[],"paths":[]}');
};

if (PLANT) {
  const url = `file://${OUT}/page.html?theme=light&page=home`;
  await send(
    'Emulation.setDeviceMetricsOverride',
    { width: 390, height: 844, deviceScaleFactor: 1, mobile: true },
    S,
  );
  await send('Page.navigate', { url }, S);
  await wait(1600);
  const filled = `(() => {
    const d = document.createElement('div');
    d.setAttribute('role', 'status');
    d.setAttribute('aria-live', 'polite');
    d.id = 'plant-live';
    d.textContent = 'plant: the record was saved';
    document.body.appendChild(d);
    return true;
  })()`;
  await send('Runtime.evaluate', { expression: filled, returnByValue: true }, S);
  await wait(120);
  const afterFill = await send('Runtime.evaluate', { expression: PROBE, returnByValue: true }, S);
  const fillRegions = JSON.parse(afterFill.result.result.value || '{}').regions ?? [];
  const plantFilled = fillRegions.find((r) => r.text.startsWith('plant:'));
  const empty = `(() => { const d = document.getElementById('plant-live'); d.textContent = ''; return true; })()`;
  await send('Runtime.evaluate', { expression: empty, returnByValue: true }, S);
  await wait(120);
  const afterEmpty = await send('Runtime.evaluate', { expression: PROBE, returnByValue: true }, S);
  const emptyRegions = JSON.parse(afterEmpty.result.result.value || '{}').regions ?? [];
  const plantEmpty = emptyRegions.find((r) => r.len === 0 && r.role === 'status');
  const filledOk = Boolean(plantFilled && plantFilled.len > 0);
  const emptyOk = Boolean(plantEmpty);
  console.log(
    `  plant filled: wanted a region with text, got ${plantFilled ? plantFilled.len + ' char(s)' : 'nothing'} - ${filledOk ? 'caught' : 'MISSED'}`,
  );
  console.log(
    `  plant emptied: wanted the same region flagged empty, got ${plantEmpty ? 'flagged' : 'nothing'} - ${emptyOk ? 'caught' : 'MISSED'}`,
  );
  chrome.kill('SIGKILL');
  const ok = filledOk && emptyOk;
  console.log(
    ok
      ? '\nPLANT CAUGHT: the gate reads text, not presence'
      : '\nPLANT NOT CAUGHT: the gate cannot tell a filled region from an empty one',
  );
  process.exit(ok ? 0 : 2);
}

// A LIVE REGION WITH NO CHILDREN AND NO TEXT IS A HOST, NOT A MESSAGE. The toaster is
// <div role="status" aria-live="polite" className="contents">: empty at rest, filled when a toast fires.
// Failing it would fail every page for a design that is correct, so it is printed as CONTAINER and counted
// separately - the exclusion is visible on the page, not hidden in a filter.
const isHost = (r) => r.len === 0 && r.children === 0;

const judge = (where, state, data) => {
  const regions = data.regions ?? [];
  const danger = data.danger ?? [];
  if (!regions.length) {
    notMeasured.push(`${where} (${state}): no live region rendered`);
    return;
  }
  measured += 1;
  regionsSeen += regions.length;
  const bad = regions.filter((r) => !isHost(r) && r.len === 0);
  const hosts = regions.filter(isHost);
  const spoken = regions.filter((r) => r.len > 0);
  console.log(
    `  ${where} (${state}): ${regions.length} live region(s) - ${spoken.length} with text, ${hosts.length} host(s) empty at rest, ${bad.length} empty`,
  );
  for (const b of regions) {
    console.log(
      `     ${b.len ? 'OK ' : isHost(b) ? 'HOST' : 'EMPTY'} ${b.tag}${b.cls ? '.' + b.cls.split(' ')[0] : ''} ` +
        `role=${b.role || '-'} live=${b.live || '-'} ${b.box}${b.srOnly ? ' sr-only' : ''} «${b.text}»`,
    );
  }
  for (const b of bad) empty.push({ where, state, kind: 'empty-region', ...b });
  for (const sm of data.summaries ?? []) {
    if (sm.len === 0) {
      empty.push({
        where,
        state,
        kind: 'silent-summary',
        tag: 'summary',
        text: sm.text,
        box: sm.box,
        cls: sm.cls,
        role: '',
        live: '',
        len: 0,
      });
    } else {
      summariesSeen.push(`${where} (${state}): summary «${sm.text}» ${sm.box}`);
    }
  }
  // THE STATE ARM: a failure is painted and nothing announces it.
  if (danger.length && spoken.length === 0) {
    empty.push({
      where,
      state,
      kind: 'painted-not-announced',
      text: danger[0].text,
      len: danger[0].len,
      box: '',
      tag: danger[0].tag,
      cls: '',
      role: '',
      live: '',
    });
  }
};

let rows = 0;
let measured = 0;
let regionsSeen = 0;
const empty = [];
const summariesSeen = [];
const notMeasured = [];
for (const width of WIDTHS) {
  for (const page of PAGES) {
    const base = `file://${OUT}/page.html?theme=light&page=${page}`;
    rows += 1;
    const data = await read(base, width);
    const where = `${page} at ${width}px`;
    judge(where, 'default', data);
    if (!FAIL_PASS) continue;
    // THE FAILURE PASS: make the page's own last request answer 500, then read again. The state this gate was
    // written for exists only there.
    // WHICH REQUEST TO FAIL IS THE PAGE'S ANSWER, NOT MINE. The page records every path it asked for; the gate
    // tries them newest first and stops at the first that actually produces a failure state (painted danger
    // text, or a live region that changed). A gate that hardcodes one path measures whatever that path happens
    // to drive, which is how a settings error state gets measured as a licence error.
    const candidates = [...new Set(data.paths.filter((p) => /^\/api\//.test(p)))]
      .reverse()
      .slice(0, 4);
    if (!candidates.length) {
      notMeasured.push(`${where}: failure state not attempted - the page recorded no API path`);
      continue;
    }
    let tried = null;
    for (const path of candidates) {
      const failed = await read(`${base}&fail=${encodeURIComponent(path)}`, width);
      const produced = (failed.danger ?? []).length > 0;
      tried = { path, failed, produced };
      if (produced) break;
    }
    const { path, failed, produced } = tried;
    if (!produced) {
      notMeasured.push(
        `${where}: failure state not reached - none of ${candidates.join(', ')} produced a painted failure`,
      );
      continue;
    }
    judge(`${where} with ${path} failing`, `fail ${path}`, failed);
  }
}

chrome.kill('SIGKILL');
console.log(
  `\nannounced: ${measured} state(s) measured over ${rows} page-width row(s), ${regionsSeen} live region(s) read, ` +
    `${empty.length} empty`,
);
if (notMeasured.length) {
  console.log(
    `  ${notMeasured.length} state(s) NOT MEASURED - a page with no live region is not a pass:`,
  );
  for (const n of notMeasured) console.log(`    ${n}`);
}
if (empty.length) {
  console.error(
    `\nFAIL: ${empty.length} live region(s) render with no text, so they announce nothing:`,
  );
  for (const e of empty) {
    if (e.kind === 'silent-summary') {
      console.error(
        `  ${e.where} (${e.state}): SILENT SUMMARY - a <summary> with no text, so the browser announces nothing when it opens`,
      );
      continue;
    }
    if (e.kind === 'painted-not-announced') {
      console.error(
        `  ${e.where} (${e.state}): PAINTED AND NOT ANNOUNCED - ${e.tag} carries «${e.text}» and no live region on this state has text`,
      );
      continue;
    }
    console.error(
      `  ${e.where} (${e.state}): ${e.tag}${e.cls ? '.' + e.cls.split(' ')[0] : ''} role=${e.role || '-'} ` +
        `live=${e.live || '-'} ${e.box}${e.srOnly ? ' sr-only' : ''} - rendered with no text`,
    );
  }
  process.exit(1);
}
if (!measured) {
  console.error(
    '\nFAIL: no live region was measured at all - a gate that read nothing is not a pass',
  );
  process.exit(2);
}
if (summariesSeen.length) {
  console.log(
    `\n${summariesSeen.length} disclosure(s) read - the text a <summary> announces, for a reader to judge:`,
  );
  for (const sm of summariesSeen.slice(0, 20)) console.log(`  ${sm}`);
}
console.log(
  'announced gate OK: every rendered live region carries text and every summary says something',
);
process.exit(0);
