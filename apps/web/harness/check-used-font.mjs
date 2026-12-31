// THE PAGE MUST LAY OUT IN THE FAMILY IT DECLARES - the second half of the font split.
//
// The first half asks whether the harness can make the product's faces available (render.mjs, faces 7 loaded 7).
// It cannot answer this question: a face that is available and never applied leaves the page in a fallback, and
// the declaration still reads correct. When the single-Arabic-face work closed, the real answer was measured by
// hand - 118 runs in Segoe UI against 2 in Inter - and nothing in this harness could produce those numbers.
//
// This gate produces them from the browser: every element whose computed font-family names a member of the
// product stack is tagged, and CDP's CSS.getPlatformFontsForNode answers which family was ACTUALLY used to draw
// it. A node drawn in a family that is not in its own declared stack is a finding with its selector and both
// names - the page falling back, which is invisible to every declaration-based check.
//
// Usage: node harness/check-used-font.mjs [--pages home,pos,inventory,reports,catalog] [--widths 1440]
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';

import { assertFreshBundle } from './bundle-fresh.mjs';
import { attachFetch } from './net.mjs';

const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
if (!existsSync(`${OUT}/page.html`)) throw new Error('run render.mjs first to build the bundle');
assertFreshBundle();

const argv = process.argv.slice(2);
const at = (flag, fallback) =>
  argv.indexOf(flag) === -1 ? fallback : argv[argv.indexOf(flag) + 1];
const PAGES = at('--pages', 'home,pos,inventory,reports,catalog').split(',');
// --plant makes the page declare a family nothing can draw, so the drawn face is a fallback by construction.
// If the gate still reports the nodes as inside the stack, it is reading the declaration and not the pixels.
const PLANT = argv.includes('--plant');
const WIDTHS = at('--widths', '1440').split(',').map(Number);
const SAMPLE = Number(at('--sample', '6'));

// A DRAWN FACE IS A WEIGHT VARIANT OF ITS FAMILY, NOT A DIFFERENT FAMILY. Chrome reports the resolved face -
// "Noto Naskh Arabic Semi Bold", "Noto Naskh Arabic Medium" - so an exact membership test flagged three correct
// nodes on the first run of this gate, which is the instrument-reading-the-wrong-property class this programme
// keeps finding. A family is in the stack when it IS a member or begins with a member and a space.
const inStack = (family, members) =>
  members.some((m) => family === m || family.startsWith(`${m} `));

// AN ALIAS IS NOT A FALLBACK. On Linux, Chrome resolves a declared "Arial" to Liberation Sans, "Times New Roman"
// to Liberation Serif and "Courier New" to Liberation Mono - metric-compatible substitutes for the names the
// stack asks for. The first full sweep reported settings and design as laying out in a fallback when they were
// drawn in exactly what they asked for, under the name this platform gives it. Without this map the gate would
// cry wolf on every Latin page on Linux, and a gate that cries wolf teaches the ignore reflex.
const ALIASES = {
  'Liberation Sans': ['Arial', 'Helvetica', 'sans-serif'],
  'Liberation Serif': ['Times New Roman', 'Times', 'serif'],
  'Liberation Mono': ['Courier New', 'Courier', 'monospace'],
  'DejaVu Sans': ['sans-serif', 'Verdana'],
  'DejaVu Serif': ['serif'],
  'DejaVu Sans Mono': ['monospace'],
};
const drawnIsDeclared = (family, members) =>
  inStack(family, members) || (ALIASES[family] ?? []).some((alias) => members.includes(alias));

const SELF_TEST = [
  [
    'Noto Naskh Arabic Semi Bold',
    ['Segoe UI', 'Tahoma', 'Noto Naskh Arabic', 'Arial', 'sans-serif'],
    true,
  ],
  ['Noto Naskh Arabic', ['Noto Naskh Arabic'], true],
  ['Segoe UI', ['Segoe UI', 'Arial'], true],
  // DejaVu Sans IS what generic sans-serif resolves to on Linux, so it is declared when the stack names
  // sans-serif - and is a fallback only for a stack that names no generic.
  ['DejaVu Sans', ['sans-serif'], true],
  ['DejaVu Sans', ['Noto Naskh Arabic'], false],
  ['Inter Variable', ['Segoe UI', 'Arial'], false],
  ['Arial Narrow', ['Arial'], true],
  // The Linux alias cases, which the first full sweep produced as false findings.
  ['Liberation Sans', ['Segoe UI', 'Tahoma', 'Noto Naskh Arabic', 'Arial', 'sans-serif'], true],
  ['Liberation Mono', ['ui-monospace', 'SFMono-Regular', 'monospace'], true],
  ['Liberation Sans', ['Noto Naskh Arabic'], false],
];
for (const [family, members, want] of SELF_TEST) {
  if (drawnIsDeclared(family, members) !== want) {
    console.log(
      `used-font self-test FAILED: ${family} against ${members.join(' | ')} should be ${want ? 'in' : 'not in'} the stack`,
    );
    process.exit(1);
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PORT = 9600 + Math.floor(Math.random() * 90);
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
await send('DOM.enable');
await send('CSS.enable');

// The product stack, read from the page rather than typed here: body's computed family is the stack the product
// declares, and the members are its quoted names plus its bare fallbacks.
const PROBE = `(() => {
  // THE PRODUCT'S STACK, CAPTURED BEFORE THE PLANT TOUCHES ANYTHING. Under --plant every node carries the
  // injected family, body included, so reading body here would print the stack the plant wrote and call it
  // the product's - an instrument reporting its own edit as evidence about the product.
  const stack = window.__productStack ?? getComputedStyle(document.body).fontFamily;
  const members = stack.split(',').map((s) => s.trim().replace(/^["']|["']$/g, ''));
  const tag = [];
  for (const el of document.querySelectorAll('main *, body > div')) {
    const own = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim().length > 1);
    if (!own) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) continue;
    el.setAttribute('data-used-font', String(tag.length));
    // THE NODE'S OWN STACK, NOT THE BODY'S. A <code> element legitimately declares a mono stack, and comparing
    // it against the body's stack flagged three correct nodes on the first full sweep - the instrument reading a
    // property the product does not use, again. The question is whether a node is drawn in the family IT declares.
    // own is already the has-text check above; this is the node's own stack, named so the two cannot collide.
    const ownStack = getComputedStyle(el).fontFamily.split(',').map((v) => v.trim().replace(/^["']|["']$/g, ''));
    tag.push({ i: tag.length, own: ownStack, sel: el.tagName.toLowerCase() + (typeof el.className === 'string' && el.className ? '.' + el.className.split(' ')[0] : '') });
  }
  return JSON.stringify({ stack, members, tagged: tag });
})()`;

let rows = 0;
let failures = 0;
let measuredNodes = 0;
let noGlyphs = 0;
const familyTotals = {};
// How much of the judged population the plant actually reached, per page-width. A plant that reports only
// its verdict cannot tell you it covered half the sample; a count can.
const plantCoverage = [];
let plantStack = '';
for (const W of WIDTHS) {
  for (const page of PAGES) {
    await send('Emulation.setDeviceMetricsOverride', {
      width: W,
      height: W < 500 ? 844 : 1000,
      deviceScaleFactor: 1,
      mobile: W < 500,
    });
    await send('Page.navigate', { url: `file://${OUT}/page.html?theme=light&page=${page}` });
    await sleep(2600);
    if (PLANT) {
      // THE PLANT MUST REACH EVERY NODE THE GATE JUDGES. The first version set the family on body, so any
      // element declaring its own stack - the <code> nodes with a mono family that this file's own comment
      // names - kept its declaration and could never be flagged under --plant. A plant that fires on the
      // inheriting half proves the gate for the inheriting half, and the nodes where a missing face hides
      // are the self-declaring ones.
      //
      // So: capture the product's stack first (PROBE reads it back from there), then set the family on EVERY
      // element with !important, then count how many of the nodes the gate tags actually carry it. The count
      // is the point. "exit 1 with findings" is satisfied by one node; "reached 412 of 412" cannot be.
      const product = await send('Runtime.evaluate', {
        expression: `window.__productStack = getComputedStyle(document.body).fontFamily;
          // COUNTED BEFORE THE INJECTION, because after it every node agrees and the subset is invisible:
          // these are the nodes that declared their own family and so were never reachable by a plant that
          // only set the family on body.
          let tagged = 0, selfDeclaring = 0;
          for (const el of document.querySelectorAll('main *, body > div')) {
            const own = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim().length > 1);
            if (!own) continue;
            const rect = el.getBoundingClientRect();
            if (rect.width < 1 || rect.height < 1) continue;
            tagged += 1;
            if (getComputedStyle(el).fontFamily !== window.__productStack) selfDeclaring += 1;
          }
          const injected = document.createElement('style');
          injected.textContent = '*{font-family:"No Such Face XYZ","Also Missing" !important}';
          document.head.appendChild(injected);
          JSON.stringify({ tagged, selfDeclaring, stack: window.__productStack })`,
        returnByValue: true,
      });
      await sleep(300);
      const reach = await send('Runtime.evaluate', {
        expression: `(() => {
          let tagged = 0, reached = 0;
          for (const el of document.querySelectorAll('main *, body > div')) {
            const own = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim().length > 1);
            if (!own) continue;
            const rect = el.getBoundingClientRect();
            if (rect.width < 1 || rect.height < 1) continue;
            tagged += 1;
            if (/No Such Face XYZ/.test(getComputedStyle(el).fontFamily)) reached += 1;
          }
          return JSON.stringify({ tagged, reached });
        })()`,
        returnByValue: true,
      });
      let coverage = null;
      try {
        coverage = JSON.parse(reach?.result?.value ?? 'null');
      } catch {
        coverage = null;
      }
      let before = null;
      try {
        before = JSON.parse(product?.result?.value ?? 'null');
      } catch {
        before = null;
      }
      plantCoverage.push({
        page,
        width: W,
        ...(coverage ?? { tagged: 0, reached: 0 }),
        selfDeclaring: before?.selfDeclaring ?? 0,
      });
      if (!plantStack && before?.stack) {
        plantStack = before.stack;
        console.log(
          `plant: injecting "No Such Face XYZ", "Also Missing" on every element with !important; the product stack is ${plantStack}`,
        );
      }
    }
    const probe = await send('Runtime.evaluate', { expression: PROBE, returnByValue: true });
    let data;
    try {
      data = JSON.parse(probe?.result?.value ?? 'null');
    } catch {
      data = null;
    }
    if (!data || !data.tagged.length) {
      console.log(
        `${page} at ${W}px: NOT MEASURED - no text node was tagged, so this row measured nothing`,
      );
      continue;
    }
    const doc = await send('DOM.getDocument', { depth: -1 });
    const root = doc?.root?.nodeId;
    const families = {};
    const offenders = [];
    for (const t of data.tagged.slice(0, SAMPLE)) {
      const found = await send('DOM.querySelectorAll', {
        nodeId: root,
        selector: `[data-used-font="${t.i}"]`,
      });
      const nodeId = found?.nodeIds?.[0];
      if (!nodeId) continue;
      const used = await send('CSS.getPlatformFontsForNode', { nodeId });
      const list = used?.fonts ?? [];
      const drawn = list
        .sort((a, b) => (b.glyphCount ?? 0) - (a.glyphCount ?? 0))
        .map((f) => f.familyName);
      // NO GLYPHS IS NOT A FALLBACK. An icon or an empty anchor reports no platform font at all; calling that a
      // finding says the page fell back when it drew nothing, which is the empty-versus-unknown confusion in
      // another gate. Counted separately and printed.
      if (!drawn.length) {
        noGlyphs += 1;
        continue;
      }
      const family = drawn[0];
      families[family] = (families[family] ?? 0) + 1;
      familyTotals[family] = (familyTotals[family] ?? 0) + 1;
      measuredNodes += 1;
      if (!drawnIsDeclared(family, t.own)) offenders.push({ ...t, family });
    }
    rows += 1;
    if (offenders.length) {
      failures += 1;
      console.log(
        `${page} at ${W}px: FINDING - ${offenders.length} of ${Math.min(SAMPLE, data.tagged.length)} sampled nodes were drawn in a family that is not in the declared stack (${data.members.join(' | ')})`,
      );
      for (const o of offenders.slice(0, 5))
        console.log(`  ✖ ${o.sel} drawn in ${o.family}, declared ${o.own.join(' | ')}`);
    } else {
      console.log(
        `${page} at ${W}px: ${Math.min(SAMPLE, data.tagged.length)} node(s) sampled, all drawn in the declared stack (${Object.entries(
          families,
        )
          .map(([f, n]) => `${f} x${n}`)
          .join(', ')})`,
      );
    }
  }
}
chrome.kill();
console.log(
  `\nused font: ${rows} page-width row(s), ${measuredNodes} node(s) drawn and measured, ${noGlyphs} node(s) drew no glyph (icons, empty anchors - not a fallback), families ${JSON.stringify(familyTotals)}`,
);
if (PLANT) {
  const tagged = plantCoverage.reduce((n, r) => n + r.tagged, 0);
  const reached = plantCoverage.reduce((n, r) => n + r.reached, 0);
  const pct = tagged ? Math.round((reached / tagged) * 100) : 0;
  const selfDeclaring = plantCoverage.reduce((n, r) => n + r.selfDeclaring, 0);
  console.log(
    `plant coverage: ${reached} of ${tagged} node(s) the gate tags carry the injected stack (${pct}%); ${selfDeclaring} of them declared their own family before the injection, which is the subset a body-only plant could never reach`,
  );
  if (tagged === 0 || reached !== tagged) {
    console.log(
      'plant COVERAGE INCOMPLETE: the injected family did not reach every node this gate judges, so a finding here speaks for a sample the plant never touched',
    );
    process.exit(1);
  }
}
if (PLANT && failures === 0) {
  console.log(
    'plant NOT CAUGHT: the page declared a family nothing can draw and every node was still reported inside the stack, so this gate is reading the declaration rather than the drawn face',
  );
  process.exit(1);
}
process.exit(failures > 0 ? 1 : 0);
