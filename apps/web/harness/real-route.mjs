// The real route, from a production build.
//
// The page programme's evidence rule: a page's evidence is the real route served by
// `next start` from a clean build - not the design stage, not the harness's page
// entry, not a dev server, and never a crop. This script is that instrument.
//
// It exists because a harness frame and a real frame can disagree: the harness mounts
// the page component with fixture data and a shimmed router, so it can show a page the
// build does not serve. A frame from here cannot.
//
// Everything runs in one process, because the server and Chrome are tied to the shell
// that started them: a detached server is killed when the call returns and the capture
// then documents nothing.
//
// Usage:
//   node harness/real-route.mjs /pos --widths 390x844:phone,1440x1000:desktop [--themes light,dark]
//        [--out /downloads] [--settle 1500] [--scroll-end] [--tag NAME]
//        [--assert '<js expression that must be true in the page for this state>']
//
// Output: <out>/real-<tag?-><path>-<width>-<theme>[-end].png, plus a JSON line per frame
// on stdout carrying the path, the sha256 and the document height, so a report can cite
// the file it actually wrote.
import { execSync, spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdirSync, readFileSync, rmSync } from 'node:fs';
import { attachFetch } from './net.mjs';

const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome-stable';
const PORT = Number(process.env.REAL_PORT ?? 3100);
const argv = process.argv.slice(2);
const opt = (name, fallback) => {
  const i = argv.indexOf(`--${name}`);
  return i === -1 ? fallback : argv[i + 1];
};
const flag = (name) => argv.includes(`--${name}`);
const route = argv.find((a) => a.startsWith('/')) ?? '/pos';
const OUT = opt('out', '/downloads');
const SETTLE = Number(opt('settle', 1500));
const TAG = opt('tag', '');
const THEMES = opt('themes', 'light,dark').split(',');
const WIDTHS = opt('widths', '390x844:phone,1440x1000:desktop')
  .split(',')
  .map((s) => {
    const [size, name] = s.split(':');
    const [w, h] = size.split('x').map(Number);
    return { w, h, name };
  });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const sha = (file) => createHash('sha256').update(readFileSync(file)).digest('hex');

// ---------------- provenance the rig reads for itself ----------------

// The commit the served build came from, with `+dirty` when the worktree it was built in was not
// clean - a frame whose tree differs from the commit is a frame whose commit does not describe it.
function treeCommit() {
  try {
    const cwd = new URL('../..', import.meta.url).pathname;
    const sha = execSync('git rev-parse HEAD', { cwd, stdio: ['ignore', 'pipe', 'ignore'] })
      .toString()
      .trim();
    const dirty = execSync('git status --porcelain', { cwd, stdio: ['ignore', 'pipe', 'ignore'] })
      .toString()
      .trim();
    return dirty ? `${sha}+dirty` : sha;
  } catch {
    return null;
  }
}

// What the API behind the served build says about its licence: status, hwid and validity. Read from
// the API rather than from an environment variable, because the frame's licence is a property of the
// process that answered it.
async function licenceFacts() {
  const base = process.env.PHARMAOS_API_INTERNAL_URL ?? 'http://127.0.0.1:8000';
  try {
    const r = await Promise.race([
      fetch(`${base}/api/v1/license/status`),
      new Promise((_, reject) =>
        setTimeout(() => reject(new Error('licence status timed out')), 4000),
      ),
    ]);
    if (!r.ok) return { error: `status ${r.status}` };
    const body = await r.json();
    const d = body?.data ?? {};
    return { status: d.status ?? null, hwid: d.hwid ?? null, validUntil: d.valid_until ?? null };
  } catch (e) {
    return { error: String(e?.message ?? e) };
  }
}

// ---------------- the server ----------------

const server = spawn('npx', ['next', 'start', '-p', String(PORT)], {
  cwd: new URL('..', import.meta.url).pathname,
  stdio: ['ignore', 'ignore', 'pipe'],
});
let serverLog = '';
server.stderr.on('data', (c) => {
  serverLog += String(c);
});
const killAll = () => {
  try {
    server.kill('SIGTERM');
  } catch {
    /* already gone */
  }
};
process.on('exit', killAll);

let up = false;
for (let i = 0; i < 60 && !up; i++) {
  up = await attachFetch(`http://127.0.0.1:${PORT}/`)
    .then((r) => r.ok)
    .catch(() => false);
  if (!up) await sleep(500);
}
if (!up) {
  console.error(`real-route: next start did not answer on ${PORT}\n${serverLog.slice(-800)}`);
  process.exit(1);
}
console.log(`server up on ${PORT}`);

// ---------------- one frame ----------------

// THE PACK THE SEAT CAN MEASURE, not one it has to read by eye.
//
// A sidecar that carries a file name, a commit and a viewport is a picture with a receipt. The
// audit pack proved the difference: a frame whose sidecar carries the page's own text, a count of
// controls under the 44px floor and a count of clipped text can be scanned mechanically, and one
// that carries none of them is scored by eye - which is how two packs tonight passed with raw
// keys printed in label positions and one passed with a hit-area failure nobody could see.
//
// Four facts, all read from the page rather than inferred:
//   bodyText  what the page says, so a key-shaped token in a label position is findable
//   controls  how many interactive elements there are, and how many are under the 44px floor
//   clipped   how many text-bearing boxes cut their own content off
//   assertion the caller's own claim about this state, evaluated in the page and recorded
// The last one is a SLOT, not a policy: a frame with no assertion says so ("none") rather than
// implying the state was verified.
async function auditPage(send, assertExpr) {
  const res = await send('Runtime.evaluate', {
    expression: `(() => {
      const name = (el) => (el.getAttribute('aria-label') || el.textContent || el.getAttribute('placeholder') || el.getAttribute('name') || '').replace(/\\s+/g, ' ').trim().slice(0, 60);
      const visible = (el) => {
        const r = el.getBoundingClientRect();
        if (!r.width || !r.height) return false;
        const cs = getComputedStyle(el);
        return cs.visibility !== 'hidden' && cs.display !== 'none' && Number(cs.opacity) > 0;
      };
      const SEL = 'a[href], button, input, select, textarea, [role="button"], [role="tab"], [role="link"], [role="switch"], [role="checkbox"], [tabindex]:not([tabindex="-1"])';
      // A CHECKBOX IS NOT A 16px TAP TARGET. The control a finger aims at is the label around
      // it, so the hit area of a checkbox or radio is the union of the box and its label. Without
      // this the first run reported 62 of 96 controls under the floor on a screen whose only
      // small boxes were checkboxes inside 44px rows - a number that makes every screen look
      // broken, and a seat that learns to ignore it.
      const hitBox = (el) => {
        let r = el.getBoundingClientRect();
        const type = (el.getAttribute('type') || '').toLowerCase();
        if (el.tagName === 'INPUT' && (type === 'checkbox' || type === 'radio')) {
          const label = el.closest('label');
          if (label) {
            const lr = label.getBoundingClientRect();
            if (lr.width && lr.height) r = lr;
          }
        }
        return r;
      };
      const controls = [...document.querySelectorAll(SEL)].filter(visible).map((el) => {
        const r = hitBox(el);
        return { tag: el.tagName.toLowerCase(), name: name(el), w: Math.round(r.width), h: Math.round(r.height) };
      });
      const under = controls.filter((c) => c.w < 44 || c.h < 44);
      // CLIPPED TEXT. An element that scrolls by design (overflow auto/scroll) is not clipping,
      // it is scrolling; anything else whose scroll box exceeds its client box is cutting words.
      const clipped = [];
      for (const el of document.querySelectorAll('body *')) {
        if (!el.textContent || !el.textContent.trim()) continue;
        if (el.children.length > 0 && [...el.children].some((c) => (c.textContent || '').trim())) continue;
        const cs = getComputedStyle(el);
        if (/(auto|scroll)/.test(cs.overflowX + cs.overflowY)) continue;
        // CLIPPED means CUT, not merely overflowing. Content that spills visibly is overflow, and
        // a heading whose glyph box is 3px taller than its line box is a rounding artefact, not a
        // word a reader cannot see. Only an element that hides or clips its own content can cut
        // text off, so only those are counted.
        if (!/(hidden|clip)/.test(cs.overflowX + cs.overflowY)) continue;
        if (cs.visibility === 'hidden' || cs.display === 'none') continue;
        // A 1x1 client box is the visually-hidden idiom (clip-path or text-indent), not a word
        // being cut off. The first run counted five of those on /roles and every one was a
        // tooltip label nobody can see.
        if (el.clientWidth <= 1 || el.clientHeight <= 1) continue;
        const rect = el.getBoundingClientRect();
        if (!rect.width || !rect.height) continue;
        const over = el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1;
        if (!over) continue;
        clipped.push({ tag: el.tagName.toLowerCase(), text: (el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 60), sw: el.scrollWidth, cw: el.clientWidth, sh: el.scrollHeight, ch: el.clientHeight });
      }
      return JSON.stringify({
        bodyText: (document.body.innerText || '').slice(0, 40000),
        controls: { count: controls.length, under44: under.length, examples: under.slice(0, 12) },
        clipped: { count: clipped.length, examples: clipped.slice(0, 12) },
      });
    })()`,
    returnByValue: true,
  });
  const audit = JSON.parse(res.result.value);
  audit.assertion = { expr: null, value: null, passed: null };
  if (assertExpr) {
    const a = await send('Runtime.evaluate', {
      expression: `(() => { try { return { value: (${assertExpr}) }; } catch (e) { return { error: String(e) }; } })()`,
      returnByValue: true,
    });
    const out = a.result.value ?? {};
    audit.assertion = {
      expr: assertExpr,
      value: out.value === undefined ? null : out.value,
      passed: out.error ? false : out.value === true,
      ...(out.error ? { error: out.error } : {}),
    };
  }
  return audit;
}

const clippedFrames = [];

async function frame({ w, h, name }, theme, scrollEnd) {
  const profile = `/tmp/chrome-real-${name}-${theme}-${scrollEnd ? 'end' : 'top'}`;
  rmSync(profile, { recursive: true, force: true });
  // Headless refuses requestFullscreen because there is no display, not because the API is
  // unavailable. REAL_HEADED=1 drops the flag so the run can be wrapped in xvfb-run and the
  // fullscreen state becomes judgeable.
  const headed = process.env.REAL_HEADED === '1';
  const chrome = spawn(
    CHROME,
    [
      ...(headed
        ? ['--no-first-run', '--no-default-browser-check', '--disable-dev-shm-usage']
        : ['--headless=new']),
      // THE BROWSER'S LOCALE IS PART OF THE STATE UNDER TEST. A native date input renders its
      // segments in the browser's locale, so a CI box that speaks en-US shows mm/dd/yyyy to a
      // cashier in Cairo who would see dd/mm/yyyy - and the frame would then be evidence of the
      // instrument, not of the page. REAL_LANG defaults to the market's locale.
      `--lang=${process.env.REAL_LANG ?? 'ar-EG'}`,
      '--disable-gpu',
      '--no-sandbox',
      '--hide-scrollbars',
      '--remote-debugging-port=0',
      `--user-data-dir=${profile}`,
      `--window-size=${w},${h}`,
      'about:blank',
    ],
    { stdio: ['ignore', 'ignore', 'pipe'] },
  );
  let wsUrl = '';
  let stderr = '';
  await new Promise((resolve, reject) => {
    chrome.stderr.on('data', (c) => {
      stderr += String(c);
      const m = /DevTools listening on (ws:\/\/\S+)/.exec(stderr);
      if (m && !wsUrl) {
        wsUrl = m[1];
        resolve();
      }
    });
    chrome.on('exit', (code) => {
      if (!wsUrl) reject(new Error(`chrome exited ${code}: ${stderr.slice(-300)}`));
    });
  });

  let target;
  for (let i = 0; i < 40 && !target; i++) {
    const list = await attachFetch(`http://127.0.0.1:${new URL(wsUrl).port}/json/list`)
      .then((r) => r.json())
      .catch(() => []);
    target = list.find((t) => t.type === 'page');
    if (!target) await sleep(250);
  }
  if (!target) throw new Error('no page target');

  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((res, rej) => {
    ws.onopen = res;
    ws.onerror = rej;
  });
  let id = 0;
  const pending = new Map();
  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.id && pending.has(msg.id)) {
      const { res, rej } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) rej(new Error(JSON.stringify(msg.error)));
      else res(msg.result);
    }
  };
  const send = (method, params = {}) =>
    new Promise((res, rej) => {
      const mid = ++id;
      pending.set(mid, { res, rej });
      ws.send(JSON.stringify({ id: mid, method, params }));
    });

  await send('Page.enable');
  await send('Network.enable');
  // screenWidth/screenHeight, not just the viewport: without them a headless browser
  // reports an 800x600 screen behind a 1440x1000 viewport, and a fullscreen request has
  // no screen to fill. That is a fact about the instrument, and it was reported as a fact
  // about the page until it was measured.
  // THE POINTER IS PART OF THE STATE UNDER TEST, exactly like the locale.
  //
  // The product's own touch floor lives in `@media (pointer: coarse)` - a finger gets 44 from
  // --control-h-sm and a mouse keeps 36 - so a 390-wide frame shot by a browser with a mouse
  // measures the DESKTOP rule at a phone's width and reports a hit-area failure that no finger
  // would meet. That is what this instrument did on /users: 16 of 42 controls "under 44" at both
  // widths, every one a 36px button that a touch device renders at 44.
  //
  // So a frame whose width stands for a phone is shot with touch emulation on, and a frame whose
  // width stands for a desktop is not. `--touch` names which width names are phones; pass
  // `--touch none` to measure the mouse rule at every width on purpose.
  const TOUCH_NAMES = opt('touch', 'phone')
    .split(',')
    .map((v) => v.trim())
    .filter(Boolean);
  const coarse = TOUCH_NAMES.includes(name);
  // maxTouchPoints only goes with an ENABLED override; sending 0 with enabled:false is rejected
  // by CDP and takes the whole run down silently on the second frame - which is exactly what it
  // did, printing one frame per route and no error.
  await send(
    'Emulation.setTouchEmulationEnabled',
    coarse ? { enabled: true, maxTouchPoints: 1 } : { enabled: false },
  );

  await send('Emulation.setDeviceMetricsOverride', {
    width: w,
    height: h,
    deviceScaleFactor: 1,
    mobile: w < 600,
    screenWidth: w,
    screenHeight: h,
  });
  // The theme is a cookie the root layout reads before any JavaScript runs, which is
  // what stops the flash - so the frame is set the same way a person's choice would be.
  await send('Network.setCookie', {
    name: 'pharmaos_theme',
    value: theme,
    url: `http://127.0.0.1:${PORT}`,
  });
  // A page behind the shell's gate needs a session, and the session is the cookies the
  // login endpoint hands back - set here rather than typed into a form, so every frame is
  // the same authenticated state and no frame captures a login screen by accident.
  // The locale override is the reliable half: --lang is ignored by headless=new, and a native
  // date input takes its segment order from the browser's locale, not from the document's.
  await send('Emulation.setLocaleOverride', { locale: process.env.REAL_LANG ?? 'ar-EG' });

  for (const [name, value] of [
    ['pharmaos_access', process.env.REAL_ACCESS_TOKEN ?? ''],
    ['pharmaos_refresh', process.env.REAL_REFRESH_TOKEN ?? ''],
  ]) {
    if (!value) continue;
    await send('Network.setCookie', {
      name,
      value,
      url: `http://127.0.0.1:${PORT}`,
      httpOnly: true,
    });
  }
  // The double-submit CSRF cookie. Without it every mutation from this page is refused with
  // "مشل التحقق الأمني. أعد تحميل الصفحة" and any state that only exists after a write - an
  // opened drawer, a closed shift - cannot be photographed at all. Not httpOnly: the app reads
  // it with document.cookie and echoes it in X-CSRF-Token.
  if (process.env.REAL_CSRF) {
    await send('Network.setCookie', {
      name: 'pharmaos_csrf',
      value: process.env.REAL_CSRF,
      url: `http://127.0.0.1:${PORT}`,
      httpOnly: false,
    });
  }

  const loaded = new Promise((res) => {
    const onLoad = (event) => {
      if (JSON.parse(event.data).method === 'Page.loadEventFired') res();
    };
    ws.addEventListener('message', onLoad);
  });
  await send('Page.navigate', { url: `http://127.0.0.1:${PORT}${route}` });
  await loaded;
  await sleep(SETTLE);

  // A state a person produces rather than a state the page starts in: type the barcode
  // into the scan field and submit it, the way a cashier's scanner does. Nothing is
  // stubbed - the scan goes to the real API and the line is really in the cart.
  const scanCode = process.env.REAL_SCAN ?? '';
  if (scanCode) {
    await send('Runtime.evaluate', {
      expression: `(() => { const f = document.querySelector('[data-pos-scan]'); if (!f) return 'no-field'; f.focus(); return 'focused'; })()`,
      returnByValue: true,
    });
    await send('Input.insertText', { text: scanCode });
    for (const type of ['rawKeyDown', 'char', 'keyUp']) {
      await send('Input.dispatchKeyEvent', {
        type,
        key: 'Enter',
        code: 'Enter',
        windowsVirtualKeyCode: 13,
        nativeVirtualKeyCode: 13,
        text: '\r',
      });
    }
    await sleep(2500);
  }

  // A person typing into a field and submitting it: the catalogue's search is a submit
  // form, so its empty and its long-result states are both produced this way rather than
  // by a fixture. REAL_TYPE="<selector>|<text>".
  const typeSpec = process.env.REAL_TYPE ?? '';
  if (typeSpec) {
    const [typeSel, ...rest] = typeSpec.split('|');
    const typeText = rest.join('|');
    await send('Runtime.evaluate', {
      expression: `(() => { const f = document.querySelector(${JSON.stringify(typeSel)}); if (!f) return 'no-field'; f.focus(); const set = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set; set.call(f, ${JSON.stringify(typeText)}); f.dispatchEvent(new Event('input', { bubbles: true })); return 'typed'; })()`,
      returnByValue: true,
    });
    for (const type of ['rawKeyDown', 'char', 'keyUp']) {
      await send('Input.dispatchKeyEvent', {
        type,
        key: 'Enter',
        code: 'Enter',
        windowsVirtualKeyCode: 13,
        nativeVirtualKeyCode: 13,
        text: '\r',
      });
    }
    await sleep(2200);
  }

  const audit = await auditPage(send, opt('assert', process.env.REAL_ASSERT ?? ''));

  const metrics = await send('Runtime.evaluate', {
    expression: `JSON.stringify({
      theme: document.documentElement.getAttribute('data-theme'),
      dir: document.documentElement.getAttribute('dir'),
      scrollHeight: document.documentElement.scrollHeight,
      clientHeight: document.documentElement.clientHeight,
      // THE DOCUMENT IS NOT THE SCROLL PORT. The app shell keeps its own scroll container, so
      // documentElement.scrollHeight equals the viewport even when the page runs on for another
      // screen: a frame shot too short reports documentHeight === viewportHeight and clipped: 0,
      // and the last card is simply gone. This probe finds the port the finger actually scrolls
      // (the same one the scroll-end path uses) so the run can tell "the page ends here" from
      // "the frame ends here".
      port: (() => {
        const scrollable = (el) => el && /(auto|scroll)/.test(getComputedStyle(el).overflowY) && el.scrollHeight > el.clientHeight + 2;
        let el = document.querySelector('main') ?? document.body;
        while (el && !scrollable(el) && el !== document.documentElement) el = el.parentElement;
        if (!el) return null;
        if (el === document.documentElement) {
          const sh = Math.max(document.documentElement.scrollHeight, document.body.scrollHeight);
          if (sh <= document.documentElement.clientHeight + 2) return null;
          return { tag: 'html', scrollHeight: sh, clientHeight: document.documentElement.clientHeight };
        }
        return { tag: el.tagName.toLowerCase(), scrollHeight: el.scrollHeight, clientHeight: el.clientHeight };
      })(),
      path: location.pathname,
      title: (document.querySelector('h1')?.textContent ?? '').trim().slice(0, 60),
    })`,
    returnByValue: true,
  });
  const doc = JSON.parse(metrics.result.value);

  if (scrollEnd) {
    // Scroll the port that actually scrolls. The app shell keeps its own scroll container,
    // so scrolling the window moves nothing and the "end" frame is the top frame with a
    // different hash - which is exactly how a scroll criterion gets marked passed.
    await send('Runtime.evaluate', {
      expression: `(() => {
        const scrollable = (el) => el && /(auto|scroll)/.test(getComputedStyle(el).overflowY) && el.scrollHeight > el.clientHeight + 2;
        let port = document.querySelector('main') ?? document.body;
        while (port && !scrollable(port) && port !== document.documentElement) port = port.parentElement;
        if (scrollable(port)) { port.scrollTop = port.scrollHeight; return 'main:' + port.tagName.toLowerCase(); }
        window.scrollTo(0, document.documentElement.scrollHeight);
        return 'window:' + window.scrollY;
      })()`,
      returnByValue: true,
    });
    await sleep(400);
  }

  // Fill several fields the way a person does - native setter plus input event, so React
  // sees the change - then let the caller click the submit with REAL_CLICK. REAL_FILL is a
  // JSON array of [selector, value] pairs.
  // REAL_JS: an expression evaluated in the page after the fields are set, for the actions the
  // click path cannot express. The catalogue's search is a form with no submit button - Enter
  // submits it - so a state that needs a query in the field has to requestSubmit(). Multiple
  // expressions are joined with ||, evaluated in order.
  const jsSpec = process.env.REAL_JS ?? '';
  // A CHECK, NOT A REMINDER. REAL_JS is split on '||', so a driver that uses the JavaScript
  // or-operator has its expression cut in half and evaluates to `js: undefined` with no error -
  // which reads exactly like a page that rendered nothing. It cost four runs tonight, three of
  // them mine, so the harness now refuses the payload outright instead of trusting anyone
  // (including me) to remember. Use .some/.filter over an array instead.
  if (jsSpec.includes('||')) {
    console.error(
      'js: REFUSED - REAL_JS contains "||", which the harness splits on. Rewrite the expression ' +
        'with .some/.filter, or pass a single expression without the or-operator.',
    );
    process.exit(2);
  }
  if (jsSpec) {
    for (const one of jsSpec.split('||').filter(Boolean)) {
      const r = await send('Runtime.evaluate', {
        expression: one,
        returnByValue: true,
        awaitPromise: true,
      });
      console.log(`js: ${String(JSON.stringify(r.result?.value)).slice(0, 200)}`);
    }
    await sleep(1500);
  }

  const fillSpec = process.env.REAL_FILL ?? '';
  if (fillSpec) {
    const pairs = JSON.parse(fillSpec);
    for (const [sel, value] of pairs) {
      const res = await send('Runtime.evaluate', {
        expression: `(() => {
          const f = document.querySelector(${JSON.stringify(sel)});
          if (!f) return 'no-field';
          f.focus();
          const proto = f.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
          const set = Object.getOwnPropertyDescriptor(proto, 'value').set;
          set.call(f, ${JSON.stringify(String(value))});
          f.dispatchEvent(new Event('input', { bubbles: true }));
          return 'filled';
        })()`,
        returnByValue: true,
      });
      console.log(`fill ${sel}: ${JSON.stringify(res?.result?.value)}`);
    }
    await sleep(400);
  }

  // A real pointer click, because some APIs require user activation and a synthetic
  // element.click() does not carry it: requestFullscreen is refused to a script click and
  // granted to a mouse event, so a probe that used click() reported "fullscreen did not
  // open" about a page that opens fine when a person clicks it.
  const clickSel = process.env.REAL_CLICK ?? '';
  if (clickSel) {
    for (const one of clickSel.split('||').filter(Boolean)) {
      await clickOnce(one);
    }
  }
  async function clickOnce(clickSel) {
    // A refusal is swallowed by the page (a kiosk may refuse), so a frame alone cannot say
    // WHY fullscreen did not open. Record the rejection reason before the click, so "the
    // instrument cannot" and "the page is broken" are different answers.
    await send('Runtime.evaluate', {
      expression: `(() => {
        window.__fsErr = 'no-call';
        window.__fsCalls = 0;
        const orig = Element.prototype.requestFullscreen;
        Element.prototype.requestFullscreen = function (...args) {
          window.__fsCalls += 1;
          const p = orig.apply(this, args);
          if (p && p.catch) p.catch((e) => { window.__fsErr = String((e && e.message) || e); });
          return p;
        };
        return 'hooked';
      })()`,
      returnByValue: true,
    });
    // The control may not be in the DOM the instant the page settles - a header gated on
    // its own query renders a beat later - and a click that misses it reports "no element",
    // which reads like a missing control on a page that has one. Wait for it.
    let rect = null;
    for (let i = 0; i < 24 && !rect; i++) {
      rect = await send('Runtime.evaluate', {
        expression: `(() => { const el = document.querySelector(${JSON.stringify(clickSel)}); if (!el) return null; const r = el.getBoundingClientRect(); if (!r.width || !r.height) return null; return JSON.stringify({ x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) }); })()`,
        returnByValue: true,
      });
      if (!rect?.result?.value) {
        if (process.env.REAL_CLICK_DEBUG === '1')
          console.log(`click wait ${i}: ${JSON.stringify(rect).slice(0, 300)}`);
        rect = null;
        await sleep(250);
      }
    }
    // send() resolves with the CDP result object, so the RemoteObject is rect.result and its
    // value is rect.result.value. The old double path read undefined on every call, so the
    // click reported "no element" for a control that was there and the fullscreen question
    // was answered by a click that never happened.
    const box = rect?.result?.value ? JSON.parse(rect.result.value) : null;
    if (box) {
      for (const type of ['mousePressed', 'mouseReleased']) {
        await send('Input.dispatchMouseEvent', {
          type,
          x: box.x,
          y: box.y,
          button: 'left',
          clickCount: 1,
        });
      }
      await sleep(900);
    } else {
      console.log(`click ${clickSel}: no element`);
    }
  }

  // A named probe, for a question a frame cannot answer: run it in the same page the
  // shutter sees and print the answer with the frame.
  if (process.env.REAL_PROBE) {
    const probed = await send('Runtime.evaluate', {
      expression: process.env.REAL_PROBE,
      returnByValue: true,
      // A probe that has to wait for the page to react returns a promise; without this
      // the answer is an empty object and the measurement looks like a page failure.
      awaitPromise: true,
    });
    console.log(
      `probe ${name}/${theme}: ${JSON.stringify(probed.result?.result?.value ?? probed.result)}`,
    );
  }

  // THE ASSERTION AND bodyText ABOVE ARE READ BEFORE THIS POINT, AND THAT WAS A DEFECT.
  // Measured 31 Dec 2026: auditPage() runs before REAL_JS/REAL_FILL/REAL_CLICK, so --assert and the
  // sidecar's bodyText describe the page BEFORE the interaction the frame exists to show. A
  // reverse-confirm shot recorded `passed: false` for a dialog that is plainly in the pixels, and a
  // judge reading only the sidecar would have called the state missing. Worse in the other
  // direction: an assertion could pass on a pre-click page while the frame showed something else.
  // Both readings are kept - the first because packs compare against it - and the second is labelled
  // for what it is: the page as the shutter saw it.
  let afterAssertion = null;
  const assertAfter = opt('assert', process.env.REAL_ASSERT ?? '');
  if (assertAfter) {
    const rechecked = await send('Runtime.evaluate', {
      expression: `(() => { try { return { value: (${assertAfter}) }; } catch (e) { return { error: String(e) }; } })()`,
      returnByValue: true,
    });
    const seen = rechecked.result?.value ?? {};
    afterAssertion = {
      expr: assertAfter,
      value: seen.value === undefined ? null : seen.value,
      passed: seen.error ? false : seen.value === true,
      ...(seen.error ? { error: seen.error } : {}),
    };
  }
  const afterBody = await send('Runtime.evaluate', {
    expression: `(document.body.innerText || '').slice(-4000)`,
    returnByValue: true,
  });
  const afterInteraction = {
    assertion: afterAssertion,
    bodyTextTail: afterBody.result?.value ?? null,
  };

  // Viewport capture only. captureBeyondViewport re-lays the page out and the frame then
  // shows a layout the clip was not computed from - see harness/capture.mjs.
  const shot = await send('Page.captureScreenshot', {
    format: 'png',
    captureBeyondViewport: false,
  });
  const file = `${OUT}/real-${TAG ? `${TAG}-` : ''}${route.replace(/\//g, '')}-${name}-${theme}${
    scrollEnd ? '-end' : ''
  }.png`;
  mkdirSync(OUT, { recursive: true });
  const { writeFileSync } = await import('node:fs');
  writeFileSync(file, Buffer.from(shot.data, 'base64'));

  ws.close();
  // A headed window does not always leave on SIGTERM, and a capture that waits for it hangs
  // the whole run; the frame is already written by this point.
  chrome.kill(process.env.REAL_HEADED === '1' ? 'SIGKILL' : 'SIGTERM');

  const sidecar = {
    file,
    sha256: sha(file),
    width: w,
    height: h,
    theme,
    dir: doc.dir,
    path: doc.path,
    documentHeight: doc.scrollHeight,
    viewportHeight: doc.clientHeight,
    // A FRAME THAT FILLS ITS OWN WINDOW MAY BE CUTTING THE PAGE OFF. This is the fact that hid a
    // missing row at 390x2600 and a missing whole section at 1440x2200: the sidecar said
    // documentHeight === viewportHeight and clipped: 0, and the page simply continued past the
    // frame. `scrollPort` names the element that scrolls and how much taller it is than the
    // window it was shot in; `frameClipped` is the verdict.
    scrollPort: doc.port ?? null,
    frameClipped: Boolean(doc.port && doc.port.scrollHeight > doc.port.clientHeight + 2),
    scrolledToEnd: Boolean(scrollEnd),
    h1: doc.title,
    // PROVENANCE. A frame that cannot name the commit it was built from, the port that served
    // it and the pid of the process that answered is not evidence: three times today an
    // instrument reported success while showing a state that never happened - a stale server
    // on the port, a tree transplanted out of a commit, a write silently refused for a missing
    // cookie. All three would have been caught by these three fields disagreeing.
    // THE COMMIT IS READ FROM THE TREE, NOT FROM AN ENVIRONMENT VARIABLE SOMEBODY REMEMBERED TO
    // SET. Both of these were `process.env.REAL_* ?? null` and every frame produced so far carried
    // commit: null and port: null - provenance that looks like provenance. The tree the build was
    // made from is a fact the rig can read, and the port it spawned on is a fact it already holds.
    commit: treeCommit(),
    port: PORT,
    // IS THIS A REAL SERVED ROUTE. This rig only ever shoots one, so the field is a constant here -
    // and it is here because a frame read months from now should not have to infer it from the
    // rig's name.
    servedRoute: true,
    // WHICH INSTRUMENT MADE THIS FRAME, IN WORDS A READER CANNOT MISREAD. A PNG on disk does not say
    // whether it is a photograph of the product against a database or a drawing of it against fixtures,
    // and on 30 December 2026 that ambiguity flipped twice in one evening - once when a fixture frame was
    // nearly sent as a real one, once when a real frame was assumed impossible. The label travels with
    // the file from now on.
    instrument: 'production build, real API and database',
    proves: 'the rendered screen as a user sees it, with numbers that came out of the database',
    doesNotProve: 'anything about a different dataset or a fresh install: this is one pharmacy on one database',
    // THE ONE THING THE RIG CANNOT DERIVE, DECLARED AND CARRIED WITH THE FRAME. The API reports the
    // licence's status and hwid but not the kid that signed it, so a process serving with the
    // development keyring merged in looks identical to a shipped one from the outside. The operator
    // says which keyring served the frame and the file records it beside the picture, instead of
    // the fact living in a chat message: `shipped` (default) or `dev-plus-shipped`.
    keyring: opt('keyring', 'shipped'),
    licenceId: opt('licence-id', null),
    licence: await licenceFacts(),
    // THE SERVER THIS PROCESS STARTED IS THE SERVER THAT ANSWERED. Leaving this null unless a
    // caller happened to pass REAL_SERVER_PID made every frame from a wrapper that did not pass
    // it a record that could not name its own server - provenance that looks like provenance.
    serverPid: process.env.REAL_SERVER_PID ?? String(server.pid ?? null),
    // The pointer the numbers were measured under: `coarse` means the frame is what a finger
    // gets, `fine` what a mouse gets. A count without this is not comparable to another count.
    pointer: coarse ? 'coarse' : 'fine',
    // The measurable half of the pack: see auditPage above for what each one answers.
    bodyText: audit.bodyText,
    controls: audit.controls,
    clipped: audit.clipped,
    assertion: audit.assertion,
    // THE PAGE AS THE SHUTTER SAW IT, after REAL_JS / REAL_FILL / REAL_CLICK. `assertion` and
    // `bodyText` above describe the page before those ran; this is the state the PNG shows.
    afterInteraction,
  };
  // THE SIDECAR IS A FILE, not only a line of stdout. A pack whose facts exist only in the
  // terminal scrollback is a pack that cannot be scanned later; the seat reads files.
  writeFileSync(file.replace(/\.png$/, '.json'), JSON.stringify(sidecar, null, 1));
  console.log(JSON.stringify(sidecar));

  // A CHECK, NOT A REMINDER. Documenting this trap in a README only protects whoever reads the
  // README; the frame that gets shipped is the one nobody re-measured. A full-page frame whose
  // scroll port is taller than the window it was shot in is not a full-page frame, and the run
  // fails rather than leaving a file that looks complete.
  if (sidecar.frameClipped && !scrollEnd) {
    clippedFrames.push(
      `${file} - the ${sidecar.scrollPort.tag} scroll port is ${sidecar.scrollPort.scrollHeight}px ` +
        `tall in a ${sidecar.scrollPort.clientHeight}px window, so the frame may be clipped, shoot taller`,
    );
    console.error(
      `frame may be clipped, shoot taller: ${sidecar.scrollPort.scrollHeight}px of page in a ` +
        `${sidecar.scrollPort.clientHeight}px frame (${file})`,
    );
  }
}

for (const theme of THEMES) {
  for (const size of WIDTHS) {
    await frame(size, theme, false);
    if (flag('scroll-end')) await frame(size, theme, true);
  }
}
killAll();

// THE VERDICT IS READ AFTER THE FRAMES, NOT BEFORE THEM. Placed above the loop it ran against an
// empty list and every clipped run exited 0 - the check existed and proved nothing.
if (clippedFrames.length) {
  console.error(
    `\n${clippedFrames.length} frame(s) may be clipped. Re-shoot at the height the scroll port reports, ` +
      `then read the frame: a full-page capture is only full when the page ends before the window does.`,
  );
  for (const one of clippedFrames) console.error(`  - ${one}`);
  // The frames are written and closed; exiting here is what makes the failure a failure. Setting
  // exitCode alone left the process alive on a lingering handle and the run never reported its verdict.
  process.exit(3);
}
