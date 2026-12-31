// DOES THE CONTROL THAT HAS FOCUS DRAW AN INDICATOR, AND DOES IT STAND OFF THE CONTROL?
//
// A class list is a claim; this reads the computed style of the element that actually holds focus, in a real
// browser, after real key events. The question it answers: on a surface a cashier reaches by keyboard, is there
// an outline, is it 2px, is it offset 2px so the gap is the backdrop rather than the fill, and is it absent on
// a pointer click.
//
// The plant: with `focus-visible:outline-2` removed from packages/ui/src/button.tsx the ring assertions fail;
// with `focus-visible:outline-offset-2` removed the offset assertion fails. Both measured before this shipped.
import { spawn } from 'node:child_process';

import { assertFreshBundle } from './bundle-fresh.mjs';
import { attachFetch } from './net.mjs';

assertFreshBundle();

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const CONFIGS = [
  { theme: 'light', width: 390 },
  { theme: 'dark', width: 390 },
  { theme: 'light', width: 1440 },
];
let failures = 0;

const READ = `(() => {
  const parse = (c) => { const m = String(c).match(/rgba?\\(([^)]+)\\)/); if (!m) return null; const p = m[1].split(',').map(parseFloat); return { r: p[0], g: p[1], b: p[2], a: p[3] === undefined ? 1 : p[3] }; };
  const outlineOf = (el) => { if (!el) return null; const s = getComputedStyle(el); return { style: s.outlineStyle, width: s.outlineWidth, offset: s.outlineOffset, colour: s.outlineColor, alpha: (parse(s.outlineColor) || { a: 0 }).a, textColour: s.color, fill: s.backgroundColor, shadow: String(s.boxShadow) }; };
  const d = document.querySelector('[role="dialog"]');
  const active = document.activeElement;
  const field = d && d.querySelector('input');
  return JSON.stringify({
    activeTag: active ? active.tagName : null,
    activeLabel: active ? (active.getAttribute('aria-label') || active.textContent || '').trim().slice(0, 24) : null,
    active: outlineOf(active),
    field: outlineOf(field),
    fieldFocused: active === field,
    focusVisible: active ? active.matches(':focus-visible') : null,
  });
})()`;

for (const { theme, width } of CONFIGS) {
  const PORT = 9860 + Math.floor(Math.random() * 60);
  const chrome = spawn(
    process.env.CHROME ?? '/usr/bin/google-chrome-stable',
    [
      '--headless=new',
      '--no-sandbox',
      '--disable-gpu',
      '--disable-dev-shm-usage',
      `--remote-debugging-port=${PORT}`,
      `--window-size=${width},900`,
      `file:///tmp/harness/dist/page.html?theme=${theme}&page=pos&cart=payable2`,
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
  for (let i = 0; i < 80; i += 1) {
    try {
      const list = await (await attachFetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const t = list.find((x) => x.type === 'page' && x.webSocketDebuggerUrl);
      if (t) {
        ws = new WebSocket(t.webSocketDebuggerUrl);
        break;
      }
    } catch {
      /* not up */
    }
    await sleep(250);
  }
  if (!ws) {
    chrome.kill();
    console.log(`${theme} ${width}: no chrome target`);
    failures += 1;
    continue;
  }
  await new Promise((r) => ws.addEventListener('open', r));
  ws.addEventListener('message', (e) => {
    const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) {
      pending.get(m.id)(m.result);
      pending.delete(m.id);
    }
  });
  await send('Runtime.enable');
  await send('Page.enable');
  await send('Emulation.setDeviceMetricsOverride', {
    width,
    height: 900,
    deviceScaleFactor: 1,
    mobile: width < 500,
  });
  await sleep(2600);
  const ev = async (expr) => {
    const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true });
    if (!r || !r.result || r.result.value === undefined) return null;
    return JSON.parse(r.result.value);
  };
  // No settle time on purpose: the outline colour has to be right at the instant focus arrives, because the
  // control carries `transition-colors` and that property list includes outline-color unless it is excluded.
  const tab = async () => {
    await send('Input.dispatchKeyEvent', {
      type: 'keyDown',
      key: 'Tab',
      code: 'Tab',
      windowsVirtualKeyCode: 9,
    });
    await send('Input.dispatchKeyEvent', {
      type: 'keyUp',
      key: 'Tab',
      code: 'Tab',
      windowsVirtualKeyCode: 9,
    });
    await sleep(40);
  };

  // open the dialog with a synthetic click, so the page has seen no pointer and the effect focuses the field
  // THE STATE MUST BE ONE THE PAY CONTROL IS ENABLED IN, AND THE CLICK MUST SAY WHETHER IT LANDED.
  // This gate drove `cart=payable`, which the harness documents as NOT payable: it seeds m4, the row
  // the fixture gives an expired batch, so «دفع» is drawn disabled there and no dialog can open. The
  // click then hit nothing, and the gate reported "the dialog did not focus its amount field" - a
  // sentence about the product, for a measurement that never happened. `cart=payable2` is the state
  // built from the counted, sellable medicines, and it is where a payment dialog exists at all.
  // The click now reports itself, so a future state change fails with the truth instead of with a
  // sentence about focus.
  const clicked = await ev(
    `(() => { const b = Array.from(document.querySelectorAll('button')).find((x) => /(دفع|تحصيل)/.test(x.textContent || '') && !x.disabled); if (!b) return JSON.stringify({ clicked: false }); b.click(); return JSON.stringify({ clicked: true }); })()`,
  );
  await sleep(1200);
  const atField = await ev(READ);
  // Tab until the sale button holds focus
  let atButton = atField;
  for (let i = 0; i < 8; i += 1) {
    await tab();
    atButton = await ev(READ);
    if (atButton && atButton.activeLabel && /إتمام/.test(atButton.activeLabel)) break;
  }

  const label = `${theme} ${width}`;
  const problems = [];
  if (!clicked || !clicked.clicked)
    problems.push('no enabled pay control in this state, so nothing was measured');
  if (!atField || !atField.fieldFocused) problems.push('the dialog did not focus its amount field');
  else {
    if (atField.field.style !== 'solid')
      problems.push(`field outline-style ${atField.field.style}`);
    if (parseFloat(atField.field.width) !== 2)
      problems.push(`field outline-width ${atField.field.width}`);
    if (parseFloat(atField.field.offset) !== 2)
      problems.push(`field outline-offset ${atField.field.offset}`);
    if (!atField.field.alpha) problems.push('field outline colour is transparent');
    if (atField.field.colour === atField.field.textColour)
      problems.push(`field outline colour is its own ink (${atField.field.colour})`);
  }
  if (!atButton || !/إتمام/.test(atButton.activeLabel ?? ''))
    problems.push('Tab never reached the sale button');
  else {
    if (atButton.active.style !== 'solid')
      problems.push(`button outline-style ${atButton.active.style}`);
    if (parseFloat(atButton.active.width) !== 2)
      problems.push(`button outline-width ${atButton.active.width}`);
    if (parseFloat(atButton.active.offset) !== 2)
      problems.push(`button outline-offset ${atButton.active.offset}`);
    if (!atButton.active.alpha) problems.push('button outline colour is transparent');
    if (atButton.active.colour === atButton.active.textColour)
      problems.push(
        `button outline colour is its own ink (${atButton.active.colour}) - a transition or a missing token`,
      );
    if (atButton.fieldFocused) problems.push('the field still holds focus when the button should');
    if (atButton.field.style !== 'none')
      problems.push(`field still draws an outline (${atButton.field.style}) after focus left it`);
  }
  // the pointer negative: a real click on a button must not draw the keyboard indicator
  await send('Input.dispatchKeyEvent', {
    type: 'keyDown',
    key: 'Escape',
    code: 'Escape',
    windowsVirtualKeyCode: 27,
  });
  await send('Input.dispatchKeyEvent', {
    type: 'keyUp',
    key: 'Escape',
    code: 'Escape',
    windowsVirtualKeyCode: 27,
  });
  await sleep(600);
  const spot = await ev(
    `(() => { const b = Array.from(document.querySelectorAll('button')).find((x) => /^\\+$/.test((x.textContent || '').trim()) && !x.disabled && x.getClientRects().length); if (!b) return JSON.stringify({ ok: false }); b.scrollIntoView({ block: 'center' }); const r = b.getBoundingClientRect(); return JSON.stringify({ ok: true, x: r.x + r.width / 2, y: r.y + r.height / 2 }); })()`,
  );
  if (spot && spot.ok) {
    await send('Input.dispatchMouseEvent', {
      type: 'mousePressed',
      x: spot.x,
      y: spot.y,
      button: 'left',
      clickCount: 1,
    });
    await send('Input.dispatchMouseEvent', {
      type: 'mouseReleased',
      x: spot.x,
      y: spot.y,
      button: 'left',
      clickCount: 1,
    });
    await sleep(400);
    const clicked = await ev(READ);
    if (clicked && clicked.active && clicked.active.style !== 'none')
      problems.push(`a pointer-clicked button drew an outline (${clicked.active.style})`);
    if (clicked && clicked.focusVisible)
      problems.push('a pointer-clicked button matched :focus-visible');
  }
  chrome.kill();
  await sleep(200);
  if (problems.length) {
    failures += 1;
    console.log(`FAIL ${label}: ${problems.join('; ')}`);
  } else
    console.log(
      `PASS ${label}: field outline ${atField.field.width} ${atField.field.style} offset ${atField.field.offset}; button outline ${atButton.active.width} ${atButton.active.style} offset ${atButton.active.offset}; pointer click drew none`,
    );
}

if (failures) {
  console.log(`focus-ring: ${failures} configuration(s) failed`);
  process.exit(1);
}
console.log(
  'focus-ring: every focused control draws a 2px outline, 2px off its edge, and a pointer click draws none',
);
