// THE SCREEN A SCREEN READER MEETS - AND THE TWO THINGS THAT CAN BE PROVEN ABOUT IT.
//
// A static lint cannot see either of them: whether a table reaches the accessibility tree as a
// table a person can navigate (rows, column headers, cells that know which row and column they
// sit in), and the order the tree is walked in, which is what a screen reader follows. Both are
// readable from `Accessibility.getFullAXTree`.
//
// What this CANNOT do is hear a screen reader. Listening to NVDA or a real assistive technology is
// a manual act by a human at a machine; nothing here substitutes for it, and the report says so.
//
//   HARNESS_A11Y_STATES=PR2access node harness/privacy-a11y.mjs
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { STATES } from './states.mjs';
import { attachFetch } from './net.mjs';

const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome-stable';
const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
const PACK = process.env.HARNESS_A11Y_PACK ?? '/downloads/privacy-a11y';
const PORT = Number(process.env.HARNESS_A11Y_PORT ?? 9511);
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
        const list = await (await attachFetch(`http://127.0.0.1:${port}/json/list`)).json();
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

/** The tree's own order: a depth-first walk of childIds from the root. This is what a screen reader follows. */
function inTreeOrder(nodes) {
  const byId = new Map(nodes.map((n) => [n.nodeId, n]));
  const root = nodes.find((n) => !n.parentId) ?? nodes[0];
  const out = [];
  const seen = new Set();
  const visit = (node) => {
    if (!node || seen.has(node.nodeId)) return;
    seen.add(node.nodeId);
    out.push(node);
    for (const childId of node.childIds ?? []) visit(byId.get(childId));
  };
  visit(root);
  return out;
}

const nameOf = (n) => (n.name?.value ?? '').replace(/\s+/g, ' ').trim();
const roleOf = (n) => n.role?.value ?? '';
const prop = (n, key) => n.properties?.find((p) => p.name === key)?.value?.value;

mkdirSync(PACK, { recursive: true });

for (const state of STATES_TO_READ) {
  const nodes = await readTree(state);
  const ordered = inTreeOrder(nodes);
  const live = ordered.filter((n) => !n.ignored && roleOf(n));

  // ---- the outline, in tree order
  const outline = live
    .filter((n) => ['heading', 'table', 'grid'].includes(roleOf(n)))
    .map((n, index) => ({
      index,
      role: roleOf(n),
      level: roleOf(n) === 'heading' ? Number(prop(n, 'level') ?? 1) : null,
      name: nameOf(n),
    }));

  // ---- table semantics
  const tables = live.filter((n) => ['table', 'grid'].includes(roleOf(n)));
  const tableReports = tables.map((table) => {
    const rows = [];
    const walkRows = (node) => {
      for (const childId of node.childIds ?? []) {
        const child = nodes.find((c) => c.nodeId === childId);
        if (!child) continue;
        if (roleOf(child) === 'row') rows.push(child);
        else walkRows(child);
      }
    };
    walkRows(table);
    const described = rows.map((row) => {
      const cells = (row.childIds ?? [])
        .map((cid) => nodes.find((c) => c.nodeId === cid))
        .filter((c) => c && ['cell', 'gridcell', 'columnheader', 'rowheader'].includes(roleOf(c)))
        .map((cell) => ({
          role: roleOf(cell),
          name: nameOf(cell),
          rowIndex: prop(cell, 'rowIndex') ?? null,
          colIndex: prop(cell, 'colIndex') ?? null,
          colspan: prop(cell, 'colspan') ?? null,
        }));
      return { cells };
    });
    return {
      name: nameOf(table),
      role: roleOf(table),
      rows: rows.length,
      headers: described.flatMap((r) => r.cells).filter((c) => c.role === 'columnheader').map((c) => c.name),
      grid: described.map((r) => r.cells.map((c) => `${c.role}[r${c.rowIndex}c${c.colIndex}] ${c.name}`)),
    };
  });

  // ---- where the table sits relative to the headings around it
  const retentionHeadingAt = outline.findIndex((o) => o.name.includes('مدد الاحتفاظ'));
  const tableAt = outline.findIndex((o) => o.role === 'table' || o.role === 'grid');
  const afterRetentionHeading = retentionHeadingAt !== -1 && tableAt > retentionHeadingAt;

  const lines = [
    `${state}: ${live.length} exposed nodes, walked in tree order`,
    '',
    'OUTLINE IN TREE ORDER:',
    ...outline.map((o) => `  ${o.role === 'heading' ? '#'.repeat(o.level) : `[${o.role}]`} ${o.name}`),
    '',
    `TABLE SEMANTICS (${tableReports.length} table(s)):`,
    ...tableReports.flatMap((t) => [
      `  role=${t.role} name="${t.name}" rows=${t.rows}`,
      `  column headers: ${t.headers.join(' | ') || '(none)'}`,
      ...t.grid.map((cells, i) => `  row ${i}: ${cells.join(' ; ')}`),
    ]),
    '',
    `the table comes after «مدد الاحتفاظ»: ${afterRetentionHeading} (heading at ${retentionHeadingAt}, table at ${tableAt})`,
  ];

  writeFileSync(`${PACK}/${state}-a11y.txt`, `${lines.join('\n')}\n`);
  writeFileSync(
    `${PACK}/${state}-a11y.json`,
    `${JSON.stringify({ state, live: live.length, outline, tables: tableReports, afterRetentionHeading }, null, 2)}\n`,
  );
  console.log(lines.join('\n'));
}
