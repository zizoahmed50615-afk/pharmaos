// FIXTURE SUBJECTS: a fixture must answer the page its name claims, and no other page.
//
// THE DEFECT THIS EXISTS FOR, TWICE IN ONE NIGHT.
//   1. check-tabs measured a page's own tablist and reported the shell's strip clean - an instrument
//      answering a question about the wrong element.
//   2. The four licence answers (read-only, expiring, grace, device mismatch) were selected by a fixture
//      guarded on page=about, so `?page=settings&query=about-grace` rendered an ACTIVE licence with a green
//      badge: the settings card reported health for a state nobody asked it about, and every gate that read
//      the settings card in that state was reading a screen that was not the state.
// Both are the same class: an instrument reporting green about a subject it was not asked about.
//
// WHAT IT ASSERTS, PER VARIANT, FROM BEHAVIOUR AND NOT FROM THE LABEL:
//   - the page it names renders DIFFERENTLY with the variant than without it (the variant is real there);
//   - a page it does not name renders IDENTICALLY with the variant (it does not leak across subjects).
// The name only decides WHICH pages are compared. It cannot make the check pass: renaming a fixture that
// only works on /about to `settings-grace` fails the first rule, and widening its guard until it answers
// everywhere fails the second. That is what "not satisfiable by renaming" has to mean.
//
// Usage: node harness/check-fixture-subjects.mjs [--variants about-grace,...] [--plant] [--width 1440]

import { execSync, spawn } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { attachFetch } from './net.mjs';

const argv = process.argv.slice(2);
const value = (flag, fallback) => {
  const at = argv.indexOf(flag);
  return at === -1 ? fallback : argv[at + 1];
};
const DIST = process.env.HARNESS_DIST || '/tmp/harness/dist';
const WIDTH = Number(value('--width', 1440));
const CHROME = process.env.CHROME || '/usr/bin/google-chrome-stable';
const PORT = Number(process.env.FIXTURE_SUBJECTS_PORT || 9453);

if (!existsSync(`${DIST}/page.html`)) {
  console.error(
    `NOT MEASURED  fixture subjects: no harness bundle at ${DIST}/page.html. Nothing was measured, so this is not a pass - run render.mjs first.`,
  );
  process.exit(78);
}

// A BUNDLE BUILT FROM ANOTHER COMMIT IS NOT THIS TREE, and the first version of this gate measured one:
// a plant that renamed a fixture changed the source, the bundle was 40 seconds old, and the run reported
// "changed nothing" about a variant the bundle had never heard of - a true sentence about the wrong tree.
// The same rule the other bundle gates use: a stale bundle is COULD-NOT-RUN, not a verdict.
if (!process.argv.includes('--allow-stale')) {
  const build = JSON.parse(readFileSync(`${DIST}/build.json`, 'utf8'));
  // A SHELL-OUT WITH NO NOT RUN BRANCH IS A PASS ON A MACHINE THAT HAS NO GIT. check:gate-subjects named
  // exactly that on this gate: execSync throwing would have killed the run with a stack trace, and a gate
  // that dies has not measured. The failure to answer is a refusal, said in words.
  let head = '';
  try {
    head = execSync('git rev-parse HEAD', {
      cwd: new URL('..', import.meta.url),
      encoding: 'utf8',
    }).trim();
  } catch {
    console.error(
      `NOT MEASURED  fixture subjects: git could not name the commit this tree is on (no git on this machine, or this is not a checkout), so the bundle's provenance cannot be compared with the source. Nothing was measured, so this is not a pass.`,
    );
    process.exit(78);
  }
  if (build.sourceCommit && build.sourceCommit !== head) {
    console.error(
      `NOT MEASURED  fixture subjects: the bundle at ${DIST} was built from ${build.sourceCommit.slice(0, 8)} and this tree is ${head.slice(0, 8)}. Nothing was measured, so this is not a pass - re-run render.mjs, or pass --allow-stale to measure the older bundle on purpose.`,
    );
    process.exit(78);
  }
}

const pageBook = JSON.parse(
  readFileSync(new URL('./target-size-pages.json', import.meta.url), 'utf8'),
);
const PAGES = new Set([
  ...Object.values(pageBook.mapping).filter((v) => typeof v === 'string'),
  ...(pageBook.harness_only ?? []),
]);

// THE VARIANTS ARE READ FROM THE SOURCE THAT DECLARES THEM, because a list kept in this file would be a
// second copy of the truth and would drift the moment someone adds a sixth licence state.
const source = readFileSync(new URL('./entry/variants.ts', import.meta.url), 'utf8');
const declared = [...source.matchAll(/'([a-z][a-z0-9]*(?:-[a-z0-9]+)+)'\s*:/g)]
  .map((m) => m[1])
  .filter((key) => PAGES.has(key.split('-')[0]))
  .filter((key, at, all) => all.indexOf(key) === at);
const requested = value('--variants');
const VARIANTS = requested
  ? requested
      .split(',')
      .map((v) => v.trim())
      .filter(Boolean)
  : declared;

if (!VARIANTS.length) {
  console.error(
    'REFUSING: no variant in harness/entry/variants.ts carries a page prefix, so this gate would measure nothing.',
  );
  process.exit(2);
}
for (const v of VARIANTS) {
  if (!PAGES.has(v.split('-')[0])) {
    console.error(
      `REFUSING: "${v}" does not start with a page the harness has, so its subject cannot be proved.`,
    );
    process.exit(2);
  }
}

// THE LEAK TEST IS AGAINST EVERY OTHER PAGE IN THE SET, NOT ONE. The first version compared against a single
// page - home - and a plant proved it was too narrow: renaming the grace fixture from `about-grace` to
// `settings-grace` PASSED, because by then the variant really did apply on settings (rule 1 held) and it
// left home alone (rule 2 held) while still answering /about, which the run never asked it about. A fixture
// that answers two pages reports on whichever one it was not asked about; the only way to catch that is to
// ask it about the others.
const SUBJECT_PAGES = ['about', 'settings', 'home'].filter((p) => PAGES.has(p));

const chrome = spawn(
  CHROME,
  [
    `--remote-debugging-port=${PORT}`,
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--user-data-dir=/tmp/chrome-fixture-subjects',
    'about:blank',
  ],
  { stdio: 'ignore' },
);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let ws;
for (let i = 0; i < 80; i += 1) {
  try {
    const list = await (await attachFetch(`http://127.0.0.1:${PORT}/json/list`)).json();
    const page = list.find((t) => t.type === 'page');
    if (page) {
      ws = new WebSocket(page.webSocketDebuggerUrl);
      break;
    }
  } catch {
    /* not up yet */
  }
  await sleep(250);
}
if (!ws) {
  console.error('NOT MEASURED  fixture subjects: Chrome did not expose a page target.');
  process.exit(78);
}
await new Promise((r) => ws.addEventListener('open', r, { once: true }));
let id = 0;
const pending = new Map();
ws.addEventListener('message', (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) {
    pending.get(m.id)(m);
    pending.delete(m.id);
  }
});
const send = (method, params = {}) =>
  new Promise((res) => {
    id += 1;
    pending.set(id, res);
    ws.send(JSON.stringify({ id, method, params }));
  });
const evalJs = async (expression) => {
  const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
  return r.result?.result?.value;
};

await send('Emulation.setDeviceMetricsOverride', {
  width: WIDTH,
  height: 1200,
  deviceScaleFactor: 1,
  mobile: WIDTH < 500,
});

// WHAT A PERSON SEES, NOT WHAT THE DOM CONTAINS. A fixture that changes a hidden attribute and nothing on
// screen has not answered a state, and comparing innerText is the cheapest honest subject.
const render = async (page, query) => {
  const url = `file://${DIST}/page.html?theme=light&page=${page}${query ? `&query=${query}` : ''}`;
  await send('Page.navigate', { url });
  for (let i = 0; i < 80; i += 1) {
    const ready = await evalJs(
      `(() => { const r = document.getElementById('root'); return !!r && r.children.length > 0 && document.readyState === 'complete'; })()`,
    );
    if (ready === true) break;
    await sleep(200);
  }
  await evalJs('document.fonts.ready.then(() => true)');
  await sleep(500);
  const facts = await evalJs(`JSON.stringify({
    rendered: document.documentElement.dataset.harnessPage ?? null,
    missing: document.documentElement.dataset.harnessPageMissing ?? null,
    text: (document.body.innerText || '').replace(/\\s+/g, ' ').trim(),
  })`);
  return JSON.parse(facts);
};

const baselines = new Map();
const baseline = async (page) => {
  if (!baselines.has(page)) baselines.set(page, await render(page, ''));
  return baselines.get(page);
};

const rows = [];
for (const variant of VARIANTS) {
  const page = variant.split('-')[0];
  const others = SUBJECT_PAGES.filter((p) => p !== page);
  const own = await baseline(page);
  const ownWith = await render(page, variant);

  const problems = [];
  // THE PAGE ASKED FOR AND THE PAGE RENDERED ARE TWO FACTS. A fallback to home would otherwise let every
  // comparison below be a comparison of home with itself.
  if (own.rendered !== page)
    problems.push(
      `page ${page} did not render (asked for ${page}, got ${own.rendered ?? 'nothing'}${own.missing ? `, missing ${own.missing}` : ''})`,
    );
  // RULE 1: the variant is real on the page it names.
  if (ownWith.text === own.text) {
    problems.push(
      `changed nothing on ${page} - the page it names renders identically with and without it, so a frame shot in this state shows a different state`,
    );
  }
  // RULE 2: it answers no page it does not name.
  for (const other of others) {
    const otherBase = await baseline(other);
    if (otherBase.rendered !== other) {
      problems.push(
        `comparison page ${other} did not render (got ${otherBase.rendered ?? 'nothing'})`,
      );
      continue;
    }
    const otherWith = await render(other, variant);
    if (otherWith.text !== otherBase.text) {
      problems.push(
        `changed ${other}, a page it does not name - a fixture that answers two subjects reports on whichever one it was not asked about`,
      );
    }
  }
  rows.push({ variant, page, other: others.join('/'), problems });
}

ws.close();
chrome.kill();

let failed = 0;
for (const row of rows) {
  if (row.problems.length === 0) {
    console.log(`  PASS  ${row.variant}: changes ${row.page}, leaves ${row.other} alone`);
  } else {
    failed += 1;
    console.log(`  FAIL  ${row.variant}: ${row.problems.join('; ')}`);
  }
}
console.log(
  `fixture subjects: ${rows.length} variant(s) read from harness/entry/variants.ts, ${rows.length - failed} answer the page they name and no other, ${failed} do not. Subject: the rendered text at ${WIDTH}px, light.`,
);
process.exit(failed === 0 ? 0 : 1);
