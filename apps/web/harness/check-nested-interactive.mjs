#!/usr/bin/env node
/**
 * NO INTERACTIVE ELEMENT INSIDE ANOTHER INTERACTIVE ELEMENT.
 *
 * Two screens, two instances, one rule. The POS screen rendered every Popover trigger as a <button> inside
 * the Popover's own <button>: invalid nesting, two focusable stops for one control, and two announced names.
 * The home screen put a <details> inside the strip's <Link>, so clicking «تفاصيل فنية» navigated to /alerts
 * instead of opening it. Neither is a visual defect, so no frame and no contrast gate could see either; both
 * are DOM shapes, which is what makes one render-time check cover every page at once.
 *
 * WHAT IS LEGITIMATE NESTING, and it is skipped rather than excused by a list somebody maintains:
 *   details > summary        the only way a <details> works
 *   label > its control      a label exists to wrap one
 *   select > option, datalist > option, a > img/svg/span (non-interactive descendants)
 * Everything else - button in button, a in a, details in a, a in button, button in a - is a finding.
 *
 * Usage: node harness/check-nested-interactive.mjs [--widths 390,1440] [--pages home,pos,...] [--plant]
 */
import { requireProductFace } from './font-guard.mjs';
import { spawn } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { measuredOn } from './measured-on.mjs';
import { attachFetch } from './net.mjs';

let faceChecked = false;
let faceLine = '';
const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = argv.indexOf(flag);
  return at === -1 ? fallback : argv[at + 1];
};
const WIDTHS = value('--widths', '390,1440')
  .split(',')
  .map(Number)
  .filter((n) => Number.isFinite(n) && n > 0);
const DIST = process.env.HARNESS_DIST || '/tmp/harness/dist';
const CHROME = process.env.CHROME || '/usr/bin/google-chrome-stable';
const PORT = Number(process.env.NESTED_PORT || 9600 + Math.floor(Math.random() * 60));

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
const requested = value('--pages');
if (requested) {
  const unknown = requested
    .split(',')
    .map((p) => p.trim())
    .filter(Boolean)
    .filter((p) => !ALL_PAGES.includes(p));
  if (unknown.length) {
    console.error(
      `REFUSING: --pages named ${unknown.join(', ')}, which the harness does not have.`,
    );
    process.exit(2);
  }
}
const PAGES = requested
  ? SWEEP_PAGES.filter((p) =>
      requested
        .split(',')
        .map((x) => x.trim())
        .includes(p),
    )
  : SWEEP_PAGES;

const EXPR = `(() => {
  const INTERACTIVE = 'button, a[href], details, summary, input, select, textarea, [role="button"], [role="link"], [role="tab"], [role="menuitem"], [role="switch"], [role="checkbox"]';
  const interactive = (el) => el.matches && el.matches(INTERACTIVE);
  // THE LEGITIMATE PAIRS, as a predicate on the two tags rather than a list of paths.
  const allowed = (outer, inner) => {
    const o = outer.tagName.toLowerCase();
    const i = inner.tagName.toLowerCase();
    if (o === 'details' && i === 'summary') return true;
    if (o === 'label') return true;
    if (o === 'select' || o === 'datalist') return i === 'option';
    return false;
  };
  const path = (el) => {
    const parts = [];
    for (let n = el; n && n.nodeType === 1 && parts.length < 6; n = n.parentElement) {
      let part = n.tagName.toLowerCase();
      if (n.id) { parts.unshift(part + '#' + n.id); break; }
      const cls = (n.className || '').toString().trim().split(/\\s+/).filter(Boolean).slice(0, 2).join('.');
      if (cls) part += '.' + cls;
      parts.unshift(part);
    }
    return parts.join(' > ');
  };
  const nodes = Array.from(document.querySelectorAll(INTERACTIVE)).filter((el) => {
    const b = el.getBoundingClientRect();
    return b.width > 0 && b.height > 0;
  });
  const nested = [];
  for (const inner of nodes) {
    for (let outer = inner.parentElement; outer; outer = outer.parentElement) {
      if (!interactive(outer)) continue;
      if (allowed(outer, inner)) break;
      // A <details> IS INTERACTIVE ONLY THROUGH ITS <summary>. The summary is the control; the panel
      // below it is content, and a select, a link or a button inside the panel is not nested in a
      // control - it is nested in a disclosure. Counting the container as the control reported four
      // catalog controls as defects, which is the gate failing correct markup, and a gate that fails
      // correct markup is one whose reds get read as noise.
      //
      // THE TWO CASES THAT MUST STILL TRIP, and both do: a <details> INSIDE an interactive element is
      // still a finding (the walk meets the anchor, not the details, as the outer), and a button
      // inside a <summary> is still a finding (the summary is the outer and nothing allows it).
      if (outer.tagName.toLowerCase() === 'details') continue;
      nested.push({
        outer: outer.tagName.toLowerCase(),
        inner: inner.tagName.toLowerCase(),
        outerPath: path(outer),
        innerPath: path(inner),
        outerName: (outer.getAttribute('aria-label') || outer.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 40),
        innerName: (inner.getAttribute('aria-label') || inner.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 40),
      });
      break;
    }
  }
  return JSON.stringify({ interactive: nodes.length, nested });
})()`;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const chrome = spawn(
  CHROME,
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
    // chrome is not listening yet
  }
  await sleep(200);
}
if (!ws) {
  chrome.kill();
  throw new Error('no chrome target');
}
let id = 0;
const pending = new Map();
const send = (method, params = {}, sessionId) =>
  new Promise((resolve) => {
    const mine = ++id;
    pending.set(mine, resolve);
    ws.send(JSON.stringify({ id: mine, method, params, ...(sessionId ? { sessionId } : {}) }));
  });
await new Promise((r) => ws.addEventListener('open', r));
ws.addEventListener('message', (event) => {
  const message = JSON.parse(event.data);
  if (message.id && pending.has(message.id)) {
    pending.get(message.id)(message);
    pending.delete(message.id);
  }
});
const { result: target } = await send('Target.createTarget', { url: 'about:blank' });
const { result: attached } = await send('Target.attachToTarget', {
  targetId: target.targetId,
  flatten: true,
});
const S = attached.sessionId;
await send('Page.enable', {}, S);
await send('Runtime.enable', {}, S);

const measure = async (url, width) => {
  await send(
    'Emulation.setDeviceMetricsOverride',
    { width, height: 900, deviceScaleFactor: 1, mobile: width < 500 },
    S,
  );
  await send('Page.navigate', { url }, S);
  await sleep(2600);
  if (!faceChecked) {
    const evaluate = async (expression) => {
      const r = await send(
        'Runtime.evaluate',
        { expression, returnByValue: true, awaitPromise: true },
        S,
      );
      return r.result.result.value;
    };
    faceLine = await requireProductFace(evaluate, 'nested-interactive');
    faceChecked = true;
  }
  const ev = await send('Runtime.evaluate', { expression: EXPR, returnByValue: true }, S);
  return JSON.parse(ev.result.result.value || '{}');
};

if (argv.includes('--plant')) {
  // THE PLANT IS THE DEFECT ITSELF, in a data: URL: a <button> inside a <button> and a <details> inside an
  // <a>. Both are what shipped; both must be caught. A legitimate details>summary and a label>input sit
  // beside them and must NOT be, or the gate would fail correct markup.
  // THE NESTING HAS TO BE BUILT WITH THE DOM, NOT PARSED FROM HTML. An HTML parser closes a <button> before
  // the next one - nested buttons are not representable in source - so a fixture written as markup proves
  // nothing about the defect React actually produces. createElement + appendChild makes the same DOM React
  // made on the POS screen.
  const fixture = `<!doctype html><html dir="rtl"><body>
    <div id="host"></div>
    <a href="#x" id="link">رابط<details><summary>تفاصيل</summary>نص</details></a>
    <details><summary>مشروع</summary>نص</details>
    <label>الكمية<input value="1"></label>
    <details><summary id="sum">مشروع<button id="insum">داخلي</button></summary>نص</details>
    <script>
      const host = document.getElementById('host');
      const outer = document.createElement('button');
      outer.textContent = 'المزيد';
      const inner = document.createElement('button');
      inner.textContent = 'داخلي';
      outer.appendChild(inner);
      host.appendChild(outer);
    </script>
  </body></html>`;
  const data = await measure(`data:text/html;charset=utf-8,${encodeURIComponent(fixture)}`, 390);
  const found = data.nested ?? [];
  const caughtButton = found.some((n) => n.outer === 'button' && n.inner === 'button');
  const caughtDetails = found.some((n) => n.outer === 'a' && n.inner === 'details');
  // A BUTTON INSIDE A SUMMARY IS STILL A CONTROL INSIDE A CONTROL. The model change makes a <details>
  // a disclosure rather than a control, and the obvious way to over-apply that is to stop reporting
  // what sits inside the summary - which is the toggle itself, and is exactly where a button does not
  // belong. This case is here so the change cannot be read as "details is free".
  const caughtInSummary = found.some((n) => n.outer === 'summary' && n.inner === 'button');
  // EXACTLY TWO FINDINGS: the planted button in a button and the details in an anchor. The legitimate
  // details>summary and label>input beside them must produce none, or the gate would fail correct markup.
  const legit = found.length === 3;
  console.log(
    `nested interactive: plant ${caughtButton && caughtDetails && caughtInSummary && legit ? 'caught' : 'NOT CAUGHT'} - button in button ${caughtButton ? 'caught' : 'MISSED'}, details in a ${caughtDetails ? 'caught' : 'MISSED'}, button in a summary ${caughtInSummary ? 'caught' : 'MISSED'}, legitimate details>summary and label>input ${legit ? 'not reported' : 'REPORTED (false positive)'}`,
  );
  chrome.kill('SIGKILL');
  process.exit(caughtButton && caughtDetails && caughtInSummary && legit ? 0 : 2);
}

let rows = 0;
console.log(measuredOn('nested interactive'));
let interactive = 0;
let findings = 0;
for (const page of PAGES) {
  for (const width of WIDTHS) {
    const data = await measure(
      `file://${DIST}/page.html?theme=light&page=${encodeURIComponent(page)}`,
      width,
    );
    if (data.pageMissing) {
      console.error(
        `  ${page} @${width}: NOT RUN - the harness has no page called "${data.pageMissing}"`,
      );
      continue;
    }
    rows += 1;
    interactive += data.interactive ?? 0;
    const nested = data.nested ?? [];
    findings += nested.length;
    console.log(
      `  ${page} @${width}: ${data.interactive ?? 0} interactive element(s), ${nested.length} nested inside another`,
    );
    for (const n of nested) {
      console.log(
        `      ${n.inner} inside ${n.outer}: «${n.innerName}» in «${n.outerName}»  ${n.innerPath}`,
      );
    }
  }
}
chrome.kill('SIGKILL');
if (rows === 0) {
  console.error('NOT RUN  no page rendered, so "nothing is nested" would mean nothing');
  process.exit(2);
}
const verdict = findings > 0 ? 'FAIL' : 'PASS';
console.log(
  `${verdict}  ${findings} interactive element(s) nested inside another, of ${interactive} measured over ${rows} page/width row(s) - ${faceLine}`,
);
process.exit(findings > 0 ? 1 : 0);
