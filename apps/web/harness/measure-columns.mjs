// What width does a table column actually get, and how much of it does the figure use?
//
// A column's box boundary is invisible in a screenshot, so a judge reading a capture cannot tell a
// narrow column with a tight figure from a wide column with an empty band - two honest readers
// measured the same frame as 40px and 145px. This is the measurement instead: the box width, the
// ink width of the widest figure, and the ratio between them, per width and per theme.
//
// Usage: node harness/measure-columns.mjs [--widths 1440,390] [--themes light,dark]
import { spawn } from 'node:child_process';
import { assertFreshBundle } from './bundle-fresh.mjs';
import { attachFetch } from './net.mjs';

assertFreshBundle();

const argv = process.argv.slice(2);
const at = (flag, fallback) =>
  argv.indexOf(flag) === -1 ? fallback : argv[argv.indexOf(flag) + 1];
const WIDTHS = at('--widths', '1440,390').split(',').map(Number);
const THEMES = at('--themes', 'light,dark').split(',');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const PROBE = `(() => {
  // The taller table is the one with thirty rows; that is the scrolling demo, which is where the
  // narrow-screen widths matter.
  const tables = Array.from(document.querySelectorAll('table'));
  const table = tables.sort((a, b) => b.querySelectorAll('tbody tr').length - a.querySelectorAll('tbody tr').length)[0];
  if (!table) return JSON.stringify({ error: 'no table on the page' });
  const headers = Array.from(table.querySelectorAll('thead th'));
  const firstRow = table.querySelector('tbody tr');
  const cells = firstRow ? Array.from(firstRow.querySelectorAll('td')) : [];
  const ink = (cell) => {
    const node = cell.querySelector('span') || cell;
    const text = node.firstChild;
    if (!text || text.nodeType !== 3) return null;
    const range = document.createRange();
    range.selectNodeContents(node);
    const rect = range.getBoundingClientRect();
    return Math.round(rect.width * 10) / 10;
  };
  const th = headers[0];
  const rect = th ? th.getBoundingClientRect() : null;
  const pageY = rect ? Math.round(rect.bottom + window.scrollY) : null;
  const xSpan = rect ? [Math.round(rect.left + window.scrollX), Math.round(rect.right + window.scrollX)] : null;
  const bandColor = th ? getComputedStyle(th).backgroundColor : null;
  const rowCell = table.querySelector('tbody td');
  const rowColor = rowCell ? getComputedStyle(rowCell).backgroundColor : null;
  const bandShadow = th ? getComputedStyle(th, '::after').boxShadow : null;
  const bandStrip = th ? getComputedStyle(th, '::after').backgroundColor : null;
  const priceTh = headers[headers.length - 1];
  return JSON.stringify({
    pageY,
    xSpan,
    bandColor,
    bandStrip,
    bandShadow,
    rowColor,
    headerBottom: th ? Math.round(th.getBoundingClientRect().bottom + window.scrollY) : null,
    priceRight: priceTh ? Math.round(priceTh.getBoundingClientRect().right) : null,
    priceLeft: priceTh ? Math.round(priceTh.getBoundingClientRect().left) : null,
    table: Math.round(table.getBoundingClientRect().width),
    columns: headers.map((th, i) => ({
      header: (th.textContent || '').trim(),
      box: Math.round(th.getBoundingClientRect().width),
      ink: cells[i] ? ink(cells[i]) : null,
    })),
  });
})()`;

for (const theme of THEMES) {
  for (const W of WIDTHS) {
    const PORT = 9550 + Math.floor(Math.random() * 40);
    const chrome = spawn(
      process.env.CHROME ?? '/usr/bin/google-chrome-stable',
      [
        '--headless=new',
        '--no-sandbox',
        '--disable-gpu',
        '--disable-dev-shm-usage',
        `--remote-debugging-port=${PORT}`,
        `--window-size=${W},900`,
        `file:///tmp/harness/dist/page.html?theme=${theme}&page=design`,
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
    for (let i = 0; i < 60; i += 1) {
      try {
        const list = await (await attachFetch(`http://127.0.0.1:${PORT}/json/list`)).json();
        const target = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
        if (target) {
          ws = new WebSocket(target.webSocketDebuggerUrl);
          break;
        }
      } catch {
        /* chrome not up yet */
      }
      await sleep(250);
    }
    if (!ws) {
      chrome.kill();
      console.log(`${W}px ${theme}: no chrome target`);
      continue;
    }
    await new Promise((r) => ws.addEventListener('open', r));
    ws.addEventListener('message', (event) => {
      const message = JSON.parse(event.data);
      if (message.id && pending.has(message.id)) {
        pending.get(message.id)(message.result);
        pending.delete(message.id);
      }
    });
    await send('Runtime.enable');
    await send('Emulation.setDeviceMetricsOverride', {
      width: W,
      height: 900,
      deviceScaleFactor: 1,
      mobile: W < 500,
    });
    await sleep(2200);
    const result = await send('Runtime.evaluate', { expression: PROBE, returnByValue: true });
    chrome.kill();
    let data;
    try {
      data = JSON.parse(result.result.value);
    } catch {
      console.log(`${W}px ${theme}: probe returned nothing`);
      continue;
    }
    if (data.error) {
      console.log(`${W}px ${theme}: ${data.error}`);
      continue;
    }
    console.log(
      `${W}px ${theme}: table ${data.table}px\n    header bottom y=${data.pageY}, x ${data.xSpan}\n    band ${data.bandColor} (strip ${data.bandStrip}), row ${data.rowColor}\n    cue under the band: ${data.bandStrip}`,
    );
    for (const column of data.columns) {
      const ratio = column.ink ? (column.box / column.ink).toFixed(1) : '-';
      console.log(
        `  "${column.header}": box ${column.box}px, figure ink ${column.ink ?? '-'}px, box/ink ${ratio}`,
      );
    }
  }
}
