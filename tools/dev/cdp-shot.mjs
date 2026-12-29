// Capture screenshots AND the rendered text of a page through Chrome DevTools
// Protocol. Node 22 has fetch and WebSocket globally, so this needs no packages.
//
// usage: node cdp-shot.mjs <cookieHeader> <outDir> <url> <name> [<url> <name> ...]
//
// Two files per page: <name>.png is what it looked like, <name>.txt is what it
// actually said. Read the text before reporting a copy defect - on 2026-12-12
// three "copy bugs" were reported from a reading of the pixels and all three
// were misreadings: the build said البيع, the image looked like السبل. A
// screenshot is evidence of layout, not of wording.
// usage: node cdp-shot.mjs <cookieHeader> <outDir> <url> <name> [<url> <name> ...]
import { writeFileSync, mkdirSync } from 'node:fs';

const [cookieHeader, outDir, ...pairs] = process.argv.slice(2);
mkdirSync(outDir, { recursive: true });

const targets = await (await fetch('http://127.0.0.1:9222/json/list')).json();
const page = targets.find((t) => t.type === 'page');
if (!page) throw new Error('no page target');
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r, { once: true }));

let id = 0;
const pending = new Map();
const consoleErrors = [];
const failedRequests = [];

ws.addEventListener('message', (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    pending.get(msg.id)(msg.result ?? {});
    pending.delete(msg.id);
    return;
  }
  if (msg.method === 'Runtime.consoleAPICalled' && ['error', 'warning'].includes(msg.params.type)) {
    consoleErrors.push(
      `[${msg.params.type}] ${msg.params.args.map((a) => a.value ?? a.description ?? '').join(' ')}`,
    );
  }
  if (msg.method === 'Runtime.exceptionThrown') {
    consoleErrors.push(`[exception] ${msg.params.exceptionDetails.text}`);
  }
  if (msg.method === 'Network.loadingFailed') {
    failedRequests.push(`${msg.params.errorText} ${msg.params.type}`);
  }
  if (msg.method === 'Network.responseReceived' && msg.params.response.status >= 400) {
    failedRequests.push(`HTTP ${msg.params.response.status} ${msg.params.response.url}`);
  }
});

const send = (method, params = {}) =>
  new Promise((resolve) => {
    const mid = ++id;
    pending.set(mid, resolve);
    ws.send(JSON.stringify({ id: mid, method, params }));
  });

await send('Page.enable');
await send('Runtime.enable');
await send('Network.enable');
await send('Emulation.setDeviceMetricsOverride', {
  width: 1280,
  height: 800,
  deviceScaleFactor: 1,
  mobile: false,
});
await send('Emulation.setLocaleOverride', { locale: 'ar' });

for (const kv of (cookieHeader || '')
  .split(';')
  .map((s) => s.trim())
  .filter(Boolean)) {
  const eq = kv.indexOf('=');
  await send('Network.setCookie', {
    name: kv.slice(0, eq),
    value: kv.slice(eq + 1),
    domain: '127.0.0.1',
    path: '/',
  });
}

const results = [];
for (let i = 0; i < pairs.length; i += 2) {
  const url = pairs[i];
  const name = pairs[i + 1];
  consoleErrors.length = 0;
  failedRequests.length = 0;
  await send('Page.navigate', { url });
  await new Promise((r) => setTimeout(r, 3500));
  const shot = await send('Page.captureScreenshot', { format: 'png' });
  if (!shot.data) {
    results.push({ name, url, error: 'no screenshot data' });
    continue;
  }
  writeFileSync(`${outDir}/${name}.png`, Buffer.from(shot.data, 'base64'));
  // The rendered text next to the image: a screenshot is evidence of layout,
  // but reading copy off pixels is how you report a defect that is not there.
  // This file is what the page actually said.
  const bodyText = await send('Runtime.evaluate', {
    expression: 'document.body.innerText',
    returnByValue: true,
  });
  writeFileSync(`${outDir}/${name}.txt`, bodyText.result?.value ?? '');
  const title = await send('Runtime.evaluate', {
    expression: 'document.title',
    returnByValue: true,
  });
  const bodyLen = await send('Runtime.evaluate', {
    expression: 'document.body.innerText.length',
    returnByValue: true,
  });
  results.push({
    name,
    url,
    title: title.result?.value,
    textChars: bodyLen.result?.value,
    consoleErrors: [...consoleErrors],
    failedRequests: [...failedRequests],
  });
}
ws.close();
console.log(JSON.stringify(results, null, 2));
