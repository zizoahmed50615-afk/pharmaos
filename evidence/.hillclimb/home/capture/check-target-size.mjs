// The target-size gate: every control the user presses, measured as a box.
// Two lanes measured the same drawer with two rulers and got 34 and 44; neither was wrong - one
// measured the row that renders, the other a class string that does not. A gate that reads the
// rendered element and prints the box settles it.
// Usage: node check-target-size.mjs <cookies.json> [width] [theme]
// Exit 1 when any control is under the floor: 44 on a phone width (<768), 32 above it.
import { readFileSync } from 'node:fs';
const [cookiesPath, widthArg, themeArg] = process.argv.slice(2);
const width = Number(widthArg ?? 390);
const theme = themeArg ?? 'light';
const cookies = JSON.parse(readFileSync(cookiesPath, 'utf8'));
const floor = width < 768 ? 44 : 32;
const targets = await (await fetch('http://127.0.0.1:9222/json/list')).json();
const page = targets.find((t) => t.type === 'page');
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener('open', r, { once: true }));
let id = 0; const pending = new Map();
ws.addEventListener('message', (e) => { const m = JSON.parse(e.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m.result ?? m.error); pending.delete(m.id); } });
const send = (method, params = {}) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (expression) => (await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })).result?.value;
await send('Page.enable'); await send('Network.enable'); await send('Network.clearBrowserCookies');
for (const c of cookies) await send('Network.setCookie', { name: c.name, value: c.value, domain: '127.0.0.1', path: '/', httpOnly: c.httpOnly ?? true, sameSite: 'Strict' });
await send('Network.setCookie', { name: 'pharmaos_theme', value: theme, domain: '127.0.0.1', path: '/', httpOnly: false, sameSite: 'Lax' });
await send('Emulation.setDeviceMetricsOverride', { width, height: 900, deviceScaleFactor: 1, mobile: width < 768 });
await send('Page.navigate', { url: 'http://127.0.0.1:3100/' });
await new Promise((r) => setTimeout(r, 6000));
const EXPR = `(() => {
  const out = []; const seen = new Set();
  document.querySelectorAll('a,button,[role="button"],[role="switch"],input,select,summary').forEach((el) => {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) return;
    const label = (el.getAttribute('aria-label') || el.textContent || '').trim().slice(0, 28);
    const key = label + '|' + Math.round(r.width) + 'x' + Math.round(r.height);
    if (seen.has(key)) return; seen.add(key);
    out.push({ label, tag: el.tagName.toLowerCase(), attr: [...el.attributes].filter(a=>a.name.startsWith('data-')).map(a=>a.name).join(','), w: Math.round(r.width), h: Math.round(r.height) });
  });
  return JSON.stringify(out);
})()`;
const controls = JSON.parse(await ev(EXPR));
const under = controls.filter((c) => c.h < floor);
console.log(JSON.stringify({ width, theme, floor, controls: controls.length, under }, null, 1));
ws.close();
process.exit(under.length === 0 ? 0 : 1);
