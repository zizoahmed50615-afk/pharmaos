// THE SCREEN A SCREEN READER MEETS.
//
// Every gate on this page reads the source (a static check for clickable divs, an aria lint) or the
// pixels. Neither is the accessibility tree: the browser's own computation of what each node is,
// what it is called and what it is nested in. A control can be a perfectly good `<button>` in the
// source and still reach a screen reader with no name; a heading can be styled to look like one and
// be a `<div>`; a landmark can be missing so the whole page is one undifferentiated block.
//
// This reads `Accessibility.getFullAXTree` from the harness page and reports the facts a person
// needs: the heading outline in order, the controls with their computed names, and every interactive
// node the browser could not name. It judges nothing beyond that - a name of "…" or a heading level
// that skips is for a person to read.
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { STATES } from './states.mjs';

const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome-stable';
const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
const PACK = process.env.HARNESS_A11Y_PACK ?? '/downloads/privacy-a11y';
const PORT = Number(process.env.HARNESS_A11Y_PORT ?? 9471);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const STATES_TO_READ = (process.env.HARNESS_A11Y_STATES ?? 'PR2access').split(',');

function url(state) {
  const s = STATES[state];
  const params = new URLSearchParams({ theme: 'light', page: s.page });
  if (s.router) params.set('router', '1');
  if (s.route) params.set('route', s.route);
  if (s.role) params.set('role', s.role);
  if (s.id) params.set('id', s.id);
  if (s.tab) params.set('tab', s.tab);
  return `file://${OUT}/page.html?${params.toString()}`;
}

async function readTree(state, width = 1440, height = 1000) {
  const port = PORT + STATES_TO_READ.indexOf(state);
  const profile = `/tmp/chrome-a11y-${port}`;
  rmSync(profile, { recursive: true, force: true });
  const chrome = spawn(
    CHROME,
    [
      '--headless=new',
      '--disable-gpu',
      '--no-sandbox',
      '--hide-scrollbars',
      '--allow-file-access-from-files',
      `--remote-debugging-port=${port}`,
      `--user-data-dir=${profile}`,
      `--window-size=${width},${height}`,
      'about:blank',
    ],
    { stdio: 'ignore' },
  );
  let ws;
  let id = 0;
  const pending = new Map();
  const send = (method, params = {}) =>
    new Promise((resolve) => {
      const mine = ++id;
      pending.set(mine, resolve);
      ws.send(JSON.stringify({ id: mine, method, params }));
    });
  try {
    for (let i = 0; i < 60 && !ws; i += 1) {
      try {
        const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
        const target = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
        if (target) ws = new WebSocket(target.webSocketDebuggerUrl);
      } catch {
        // chrome is not listening yet
      }
      if (!ws) await sleep(250);
    }
    if (!ws) throw new Error('no chrome target');
    await new Promise((r) => ws.addEventListener('open', r));
    ws.addEventListener('message', (event) => {
      const message = JSON.parse(event.data);
      if (message.id && pending.has(message.id)) {
        pending.get(message.id)(message.result);
        pending.delete(message.id);
      }
    });
    await send('Page.enable');
    await send('Accessibility.enable');
    await send('Page.navigate', { url: url(state) });
    await sleep(4000);
    const tree = await send('Accessibility.getFullAXTree');
    return tree?.nodes ?? [];
  } finally {
    if (ws) ws.close();
    chrome.kill();
  }
}

const INTERACTIVE = new Set([
  'button',
  'link',
  'textbox',
  'searchbox',
  'combobox',
  'listbox',
  'checkbox',
  'radio',
  'tab',
  'switch',
  'slider',
  'spinbutton',
  'menuitem',
]);

mkdirSync(PACK, { recursive: true });
for (const state of STATES_TO_READ) {
  const nodes = await readTree(state);
  const live = nodes.filter((n) => !n.ignored && n.role?.value);
  const nameOf = (n) => (n.name?.value ?? '').trim();
  const headings = live
    .filter((n) => n.role.value === 'heading')
    .map((n) => `${'#'.repeat(Number(n.properties?.find((p) => p.name === 'level')?.value?.value ?? 1))} ${nameOf(n)}`);
  const controls = live
    .filter((n) => INTERACTIVE.has(n.role.value))
    .map((n) => `${n.role.value}: ${nameOf(n) || '(NO NAME)'}`);
  const unnamed = controls.filter((c) => c.endsWith('(NO NAME)'));
  const landmarks = live
    .filter((n) => ['main', 'navigation', 'banner', 'contentinfo', 'complementary', 'region'].includes(n.role.value))
    .map((n) => `${n.role.value}: ${nameOf(n) || '(unnamed)'}`);

  const lines = [
    `${state}: ${live.length} exposed nodes`,
    `HEADINGS (${headings.length}):`,
    ...headings.map((h) => `  ${h}`),
    `CONTROLS (${controls.length}, ${unnamed.length} without a name):`,
    ...controls.map((c) => `  ${c}`),
    `LANDMARKS (${landmarks.length}):`,
    ...landmarks.map((l) => `  ${l}`),
  ];
  writeFileSync(`${PACK}/${state}-a11y.txt`, `${lines.join('\n')}\n`);
  writeFileSync(
    `${PACK}/${state}-a11y.json`,
    `${JSON.stringify({ state, live: live.length, headings, controls, unnamed, landmarks }, null, 2)}\n`,
  );
  console.log(lines.join('\n'));
}
