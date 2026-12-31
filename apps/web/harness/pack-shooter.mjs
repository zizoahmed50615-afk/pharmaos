// THE PACK SHOOTER, IN THE REPOSITORY.
//
// Every frame and sidecar this programme produced on the night of 18-19 December came from a copy of
// this file living in one sandbox at /tmp/prod-shot.mjs. That is the reason a sidecar could carry an
// empty `measured.html` for weeks: the line was `outerHTML.slice(0, 0)`, nobody could review it,
// nobody could fix it in the repo, and a seat asking "which elements are controls" had to answer from
// pixels. An artifact produced by something outside the version control that describes it looks
// complete while being unable to answer its own question.
//
// What it writes, per frame, beside the PNG:
//   - a `tEXt` chunk set in the image itself (Tree, Page, Viewport, Font, CapturedAt, Branch, Theme,
//     State, Build), so the frame carries its own provenance and no manifest has to assert it;
//   - a `.pack.json` sidecar with the measured DOM: rows, overflow, headings, fonts, the control
//     inventory (tag, role, text, ariaLabel, ariaDisabled, tabIndex, disabled, pointerEvents,
//     `focusable` computed from those three, and each element's box) and `dom_bytes`.
//
// A frame is only written when it passes its guard: the page it claims to be, the heading it claims
// to show, and - where the point of the frame is a sentence - that sentence. A guard that cannot fail
// is not a guard, and a frame that cannot say what it is is not evidence.
//
// usage: node pack-shooter.mjs <cookieHeader> <outDir> <url> <name> <width> <height> [<url> <name> <w> <h> ...]
// env: REPO, CHROME, CHROME_PROFILE_DIR, BUILD_ID_FILE, WEB_PORT, GUARD_EXPECT, GUARD_MIN_ROWS,
//      GUARD_HEADING, FULL_PAGE, DRIVE_EXPR, SET_FILES, CLICK_TEXT, CLICK_TEXT2, CLICK_WAIT,
//      CLICK_WAIT2, PROBE_EXPR, SETTLE_MS
// Production-frame capture: a built server, a real API, and a pack per frame.
// usage: node prod-shot.mjs <cookieHeader> <outDir> <url> <name> <width> <height> [<url> <name> <w> <h> ...]
import { writeFileSync, mkdirSync, readFileSync } from 'node:fs';
import { execSync } from 'node:child_process';
import { attachFetch } from './net.mjs';

const [cookieHeader, outDir, ...rest] = process.argv.slice(2);
// THE REPO IS A PARAMETER, NOT A PATH IN SOMEBODY ELSE'S CHECKOUT. REPO defaults to the
// directory the shooter is run from, so this file works in any clone.
const REPO = process.env.REPO ?? process.cwd();
const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome';
const branchName = (() => {
  try {
    return execSync(`git -C ${REPO} rev-parse --abbrev-ref HEAD`, { encoding: 'utf8' }).trim();
  } catch {
    return 'unknown';
  }
})();
mkdirSync(outDir, { recursive: true });
const frames = [];
for (let i = 0; i + 3 < rest.length; i += 4) {
  frames.push({
    url: rest[i],
    name: rest[i + 1],
    width: Number(rest[i + 2]),
    height: Number(rest[i + 3]),
  });
}
const port = process.env.WEB_PORT ?? '3100';
const commit = execSync('git rev-parse --short HEAD', { cwd: REPO }).toString().trim();
const diskBuild = (() => {
  try {
    return readFileSync(
      process.env.BUILD_ID_FILE ?? `${REPO}/apps/web/.next/BUILD_ID`,
      'utf8',
    ).trim();
  } catch {
    return 'unreadable';
  }
})();
const serverPid = execSync(
  `ss -ltnp 2>/dev/null | grep ':${port} ' | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2`,
)
  .toString()
  .trim();
const results = [];
for (const f of frames) {
  const profile = `${process.env.CHROME_PROFILE_DIR ?? '/tmp'}/chrome-prod-${f.width}-${f.name}`;
  execSync(`rm -rf ${profile}`);
  const { spawn } = await import('node:child_process');
  const chrome = spawn(
    CHROME,
    [
      '--headless=new',
      '--disable-gpu',
      '--no-sandbox',
      '--hide-scrollbars',
      '--remote-debugging-port=0',
      `--user-data-dir=${profile}`,
      `--window-size=${f.width},${f.height}`,
      'about:blank',
    ],
    { stdio: ['ignore', 'ignore', 'pipe'] },
  );
  let wsUrl = '';
  await new Promise((resolve, reject) => {
    let err = '';
    chrome.stderr.on('data', (c) => {
      err += String(c);
      const m = /DevTools listening on (ws:\/\/\S+)/.exec(err);
      if (m && !wsUrl) {
        wsUrl = m[1];
        resolve();
      }
    });
    chrome.on('exit', (code) => {
      if (!wsUrl) reject(new Error('chrome exited ' + code));
    });
  });
  const targets = await (await attachFetch(`http://127.0.0.1:${new URL(wsUrl).port}/json/list`)).json();
  const page = targets.find((t) => t.type === 'page');
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((r) => ws.addEventListener('open', r, { once: true }));
  let id = 0;
  const pending = new Map();
  ws.addEventListener('message', (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) {
      pending.get(m.id)(m.result ?? {});
      pending.delete(m.id);
    }
  });
  const send = (method, params = {}) =>
    new Promise((res) => {
      const mid = ++id;
      pending.set(mid, res);
      ws.send(JSON.stringify({ id: mid, method, params }));
    });
  await send('Page.enable');
  await send('Runtime.enable');
  await send('Network.enable');
  await send('Emulation.setDeviceMetricsOverride', {
    width: f.width,
    height: f.height,
    deviceScaleFactor: 1,
    mobile: f.width < 500,
  });
  for (const kv of (cookieHeader || '')
    .split(';')
    .map((s) => s.trim())
    .filter(Boolean)) {
    const eq = kv.indexOf('=');
    await send('Network.setCookie', {
      name: kv.slice(0, eq),
      value: kv.slice(eq + 1),
      domain: new URL(f.url).hostname,
      path: '/',
    });
  }
  await send('Page.navigate', { url: f.url });
  await new Promise((r) => setTimeout(r, Number(process.env.SETTLE_MS ?? '4000')));
  if (process.env.DRIVE_EXPR) {
    // A state that needs an act before the shutter: type in the search and submit.
    await send('Runtime.evaluate', {
      returnByValue: true,
      awaitPromise: true,
      expression: process.env.DRIVE_EXPR,
    });
    await new Promise((r) => setTimeout(r, 2500));
  }
  // CAPTURE GUARD: a frame must prove it is the page it claims to be, or it is not written.
  const guardExpect = JSON.parse(process.env.GUARD_EXPECT ?? 'null') ?? {
    path: new URL(f.url).pathname,
    headingIncludes: process.env.GUARD_HEADING ?? 'كتالوج',
    minRows: Number(process.env.GUARD_MIN_ROWS ?? '1'),
  };
  const guardRes = await send('Runtime.evaluate', {
    returnByValue: true,
    expression: `(() => {
    const h1 = [...document.querySelectorAll('h1')].map(h => (h.textContent||'').trim());
    const full = document.body.innerText;
    return JSON.stringify({ path: location.pathname, h1, rows: document.querySelectorAll('tbody tr').length, body: full.slice(0, 120), bodyText: full });
  })()`,
  });
  const seen = JSON.parse(guardRes.result.value);
  const guardFail = [];
  if (seen.path !== guardExpect.path) guardFail.push(`path ${seen.path} != ${guardExpect.path}`);
  // A guard that can be weakened is not a guard: an empty expectation is a failure, not a pass.
  if (!guardExpect.headingIncludes)
    guardFail.push('no heading expectation given: a frame must say which page it should be');
  else if (!seen.h1.some((h) => h.includes(guardExpect.headingIncludes)))
    guardFail.push(
      `no h1 containing "${guardExpect.headingIncludes}" (h1: ${JSON.stringify(seen.h1)})`,
    );
  if (Number.isFinite(guardExpect.minRows) && seen.rows < guardExpect.minRows)
    guardFail.push(`rows ${seen.rows} < ${guardExpect.minRows}`);
  // A frame whose point is a sentence on screen cannot be guarded by a row count - zero rows is
  // the correct answer for an error or an empty state. It is guarded by the sentence itself, and
  // the sentence has to be one that only that state can produce (the retry control, here), so the
  // guard fails on a blank page instead of passing it.
  if (guardExpect.bodyIncludes && !seen.bodyText.includes(guardExpect.bodyIncludes))
    guardFail.push(`body does not contain "${guardExpect.bodyIncludes}"`);
  if (guardFail.length) {
    console.error(
      JSON.stringify(
        {
          guard: 'FAIL',
          frame: f.name,
          width: f.width,
          reasons: guardFail,
          saw: { ...seen, body: undefined, bodyText: seen.bodyText.slice(0, 1500) },
        },
        null,
        1,
      ),
    );
    ws.close();
    chrome.kill('SIGKILL');
    process.exitCode = 3;
    continue;
  }
  // SET_FILES="selector|/path/file": attach a real file to a file input, which no page script can
  // do. Used for the import dialog's preview list, where the question is whether the dialog body
  // scrolls inside a bounded panel once there are thirty rows in it.
  if (process.env.SET_FILES) {
    const [sel, filePath] = process.env.SET_FILES.split('|');
    await send('DOM.enable');
    const doc = await send('DOM.getDocument', { depth: -1 });
    const node = await send('DOM.querySelector', { nodeId: doc.root.nodeId, selector: sel });
    if (node.nodeId) {
      await send('DOM.setFileInputFiles', { nodeId: node.nodeId, files: [filePath] });
      await new Promise((r) => setTimeout(r, 2000));
      if (process.env.CLICK_TEXT) {
        await send('Runtime.evaluate', {
          returnByValue: true,
          expression: `(() => { const b = [...document.querySelectorAll('button')].find(x => (x.textContent||'').includes(${JSON.stringify(process.env.CLICK_TEXT)})); if (b) b.click(); return !!b; })()`,
        });
        await new Promise((r) => setTimeout(r, Number(process.env.CLICK_WAIT ?? '2500')));
      }
      // A second act, for a dialog that previews and then commits: one click is not the flow.
      if (process.env.CLICK_TEXT2) {
        const c2 = await send('Runtime.evaluate', {
          returnByValue: true,
          expression: `(() => { const b = [...document.querySelectorAll('button')].find(x => (x.textContent||'').includes(${JSON.stringify(process.env.CLICK_TEXT2)}) && !x.disabled); if (b) b.click(); return !!b; })()`,
        });
        if (!c2.result.value)
          console.error(
            JSON.stringify({ click2: 'not found or disabled', text: process.env.CLICK_TEXT2 }),
          );
        await new Promise((r) => setTimeout(r, Number(process.env.CLICK_WAIT2 ?? '8000')));
      }
    } else {
      console.error(JSON.stringify({ setFiles: 'FAIL', reason: 'no node for ' + sel }));
    }
  }
  // A FRAME THAT WAS SUPPOSED TO BE A DIALOG AND IS NOT IS NOT A FRAME. Three times a shot with
  // SET_FILES produced the plain list because the dialog had not opened - once caught by the
  // manifest's duplicate check, twice by eye. The shooter now refuses to write that frame.
  if (process.env.SET_FILES) {
    const dlg = await send('Runtime.evaluate', {
      returnByValue: true,
      expression: `!!document.querySelector('[role="dialog"]')`,
    });
    if (!dlg.result.value) {
      console.error(
        JSON.stringify(
          {
            guard: 'FAIL',
            frame: f.name,
            reasons: ['SET_FILES was given but no dialog is open at capture time'],
          },
          null,
          1,
        ),
      );
      ws.close();
      chrome.kill('SIGKILL');
      process.exitCode = 3;
      continue;
    }
  }
  const fullPage = process.env.FULL_PAGE === '1';
  let shot;
  if (fullPage) {
    // C3-4, from the score: a clip taller than the viewport returned a viewport's worth of
    // pixels padded with blank white out to the document height - a frame whose metadata
    // said "full document" and whose content stopped at 843px. The app shell scrolls inside
    // itself, so captureBeyondViewport paints nothing past the viewport. Growing the viewport
    // to the document height makes the browser lay out and paint every row, and the shot is
    // then an ordinary viewport capture of the whole thing.
    const m = await send('Page.getLayoutMetrics');
    const h = Math.ceil((m.cssContentSize ?? m.contentSize).height);
    // One resize is not enough: the first frame is laid out at the viewport height, and a
    // taller viewport re-lays it out taller still (measured: 2504 then 2432 then 2535). Resize
    // until the document stops growing, so the capture is the whole page rather than the page
    // as it was one layout ago.
    // The document height is not the content height here: the app shell scrolls inside
    // itself, so `documentElement.scrollHeight` under-reports and a clip to it cuts the last
    // rows and the pager (measured: doc 2432, last row bottom 2535). Ask the table where it
    // ends and give the viewport that much, plus room for the footer under it.
    const bottomRes = await send('Runtime.evaluate', {
      returnByValue: true,
      expression: `(() => { window.scrollTo(0, 0); const t = document.querySelector('tbody'); return t ? Math.ceil(t.getBoundingClientRect().bottom + window.scrollY + 200) : 0; })()`,
    });
    let target = Math.max(h, Number(bottomRes.result.value) || 0);
    for (let pass = 0; pass < 4; pass += 1) {
      await send('Emulation.setDeviceMetricsOverride', {
        width: f.width,
        height: target,
        deviceScaleFactor: 1,
        mobile: false,
      });
      await new Promise((r) => setTimeout(r, 500));
      const mx = await send('Page.getLayoutMetrics');
      const next = Math.ceil((mx.cssContentSize ?? mx.contentSize).height);
      if (next <= target) break;
      target = next;
    }
    const m2 = await send('Page.getLayoutMetrics');
    globalThis.__fullH = Math.ceil((m2.cssContentSize ?? m2.contentSize).height);
    shot = await send('Page.captureScreenshot', { format: 'png' });
  } else {
    shot = await send('Page.captureScreenshot', { format: 'png' });
  }
  const png = `${outDir}/${f.name}.png`;
  writeFileSync(png, Buffer.from(shot.data, 'base64'));
  const probe = await send('Runtime.evaluate', {
    returnByValue: true,
    expression: `(() => {
    const rows = [...document.querySelectorAll('tbody tr')].map(tr => {
      const cells = [...tr.querySelectorAll('td')].map(td => (td.textContent||'').trim().slice(0,80));
      return cells;
    });
    const heads = [...document.querySelectorAll('thead th')].map(th => ({text:(th.textContent||'').trim(), sort: th.getAttribute('aria-sort')}));
    return JSON.stringify({
      url: location.href,
      innerWidth: innerWidth, innerHeight: innerHeight,
      docScrollWidth: document.documentElement.scrollWidth,
      docClientWidth: document.documentElement.clientWidth,
      docScrollHeight: document.documentElement.scrollHeight,
      lastRowBottom: Math.max(0, ...[...document.querySelectorAll('tbody tr')].map(tr => Math.round(tr.getBoundingClientRect().bottom))),
      theme: document.documentElement.getAttribute('data-theme'),
      dir: document.documentElement.getAttribute('dir'),
      lang: document.documentElement.getAttribute('lang'),
      h1: [...document.querySelectorAll('h1')].map(h => (h.textContent||'').trim()),
      heads, rows,
      headOverflow: [...document.querySelectorAll('thead th')].map(th => {
        const span = th.querySelector('span');
        const btn = th.querySelector('button');
        return {
          text: (th.textContent||'').trim(),
          thW: Math.round(th.getBoundingClientRect().width),
          labelClient: span ? span.clientWidth : null,
          labelScroll: span ? span.scrollWidth : null,
          clipped: span ? span.scrollWidth > span.clientWidth + 1 : null,
          btnW: btn ? Math.round(btn.getBoundingClientRect().width) : null,
        };
      }),
      // THE WHOLE TEXT, NOT A PREFIX. A 1200-character cap cut the panel frames mid-word and a
      // judge read a truncated page. The pack carries what the page said.
      bodyText: document.body.innerText,
      hasHmr: /__nextjs|webpack-hmr|next-dev|turbopack-hmr/.test(document.documentElement.innerHTML),
      scripts: [...document.querySelectorAll('script[src]')].map(s => s.getAttribute('src')),
      fonts: { faces: document.fonts.size, loaded: [...document.fonts].filter(f => f.status === 'loaded').length },
      font: (() => { const cs = getComputedStyle(document.body); const fam = cs.fontFamily || ''; const loaded = [...document.fonts].filter(f => f.status === 'loaded').map(f => f.family).filter((v, i, a) => a.indexOf(v) === i); return fam.split(',')[0].replace(/["']/g, '').trim() + ' | loaded: ' + loaded.slice(0, 4).join(', '); })(),
      // A SIDECAR MUST ANSWER THE QUESTION IT EXISTS FOR. This was an empty string (outerHTML sliced to
      // zero), so a seat asking which elements are controls had to answer from pixels and take the lane's
      // word for everything else. It carries a control inventory now: every element a person can act on,
      // with the three properties that decide whether it is one (tabIndex, disabled, pointer-events) plus
      // its box, and the DOM's own size so a reader knows what was not carried.
      html: (() => {
        const sel = 'a[href],button,input,select,textarea,[role="button"],[role="tab"],[role="switch"],[tabindex]';
        const floor = ${Number(process.env.FLOOR_PX ?? 44)};
        // A CONTROL THE PAGE DOES NOT PAINT IS NOT A TARGET. The collapsed nav and the closed
        // mobile drawer stay in the DOM with a 0x0 box, and counting them as under-floor would
        // manufacture 26 failures at 390 out of elements nobody can see. They are counted, and
        // excluded, by name: notRendered.
        let notRendered = 0;
        const controls = [...document.querySelectorAll(sel)].map((el) => {
          const r = el.getBoundingClientRect();
          const cs = getComputedStyle(el);
          const disabled = el.disabled === true;
          if ((r.width === 0 && r.height === 0) || cs.visibility === 'hidden') { notRendered += 1; return null; }
          // THE TARGET SIZE CRITERION IS MEASURED BY A BOX AND A NAME, AND A GLYPH IS EXEMPT ONLY
          // WHEN ITS ROW IS IN THE DATA. A 16x16 checkbox inside a 44px label row is not an
          // under-floor target, but prose saying so is not evidence: the row's own box has to sit
          // beside the glyph. So every control carries its row box and its verdict against the
          // floor, and a reader can check each record against a real element instead of a count.
          const rowEl = el.closest('label,tr,[role="row"],[role="listitem"]');
          const rr = rowEl && rowEl !== el ? rowEl.getBoundingClientRect() : null;
          const box = { w: Math.round(r.width), h: Math.round(r.height), top: Math.round(r.top), left: Math.round(r.left) };
          const rowBox = rr ? { tag: rowEl.tagName.toLowerCase(), w: Math.round(rr.width), h: Math.round(rr.height) } : null;
          const rowCovers = !!(rowBox && rowBox.w >= floor && rowBox.h >= floor);
          return {
            floor,
            underFloor: box.w < floor || box.h < floor,
            coveredByRow: rowCovers,
            rowBox,
            tag: el.tagName.toLowerCase(),
            role: el.getAttribute('role') || null,
            text: (el.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 48),
            ariaLabel: el.getAttribute('aria-label') || null,
            ariaDisabled: el.getAttribute('aria-disabled') || null,
            tabIndex: el.tabIndex,
            disabled,
            pointerEvents: cs.pointerEvents,
            focusable: el.tabIndex >= 0 && !disabled && cs.pointerEvents !== 'none',
            box,
          };
        }).filter(Boolean);
        // A MESSAGE THAT IS PAINTED MUST BE ANNOUNCED. The control walk measures what a finger can
        // hit; this measures what a screen reader is told. A region can be perfectly visible and
        // carry nothing (visible: true, textLength: 0), or carry a sentence and be hidden from the
        // accessibility tree - both read as "the product told the user" to anyone looking at pixels.
        // Four facts per region, and the inherited case is named rather than assumed.
        const isLive = (el) => el.hasAttribute('aria-live') || ['status', 'alert', 'log'].includes(el.getAttribute('role') || '');
        const liveRegions = [...document.querySelectorAll('[role="status"],[role="alert"],[role="log"],[aria-live],[aria-atomic]')].map((el) => {
          const r = el.getBoundingClientRect();
          const cs = getComputedStyle(el);
          const role = el.getAttribute('role') || null;
          const declared = el.getAttribute('aria-live');
          const politeness = declared || (role === 'alert' ? 'assertive' : role === 'status' ? 'polite' : null);
          const visible = r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none';
          let inheritedFrom = null;
          let p = el.parentElement;
          while (p) { if (isLive(p)) { inheritedFrom = p.tagName.toLowerCase() + (p.getAttribute('role') ? '[role=' + p.getAttribute('role') + ']' : '[aria-live]'); break; } p = p.parentElement; }
          return {
            tag: el.tagName.toLowerCase(),
            role,
            politeness,
            visible,
            textLength: (el.textContent || '').trim().length,
            atomic: el.getAttribute('aria-atomic'),
            inheritedFrom,
            box: { w: Math.round(r.width), h: Math.round(r.height) },
          };
        });
        return JSON.stringify({ dom_bytes: document.documentElement.outerHTML.length, notRendered, controls, liveRegions });
      })()
    });
  })()`,
  });
  const measured = JSON.parse(probe.result.value);
  if (process.env.PROBE_EXPR) {
    const extra = await send('Runtime.evaluate', {
      returnByValue: true,
      expression: process.env.PROBE_EXPR,
    });
    measured.extra = JSON.parse(extra.result.value ?? 'null');
  }
  // THE FRAME CARRIES ITS OWN PROVENANCE. A pack was withdrawn tonight because its frames
  // could not prove which commit or state they came from; a filename is not proof and a
  // manifest is a claim. These chunks are written into the file itself, so the manifest can
  // be generated by reading them back out of the bytes rather than from what the shooter
  // says it did.
  {
    const fs2 = await import('node:fs');
    const buf = fs2.readFileSync(png);
    const chunks = [
      ['Tree', commit],
      ['Page', new URL(f.url).pathname],
      ['Viewport', `${f.width}x${f.height}`],
      ['Font', measured.font || 'unrecorded'],
      ['CapturedAt', new Date().toISOString()],
      ['Build', diskBuild],
      ['Branch', branchName],
      ['Theme', measured.theme || 'light'],
      ['State', f.name],
    ];
    const crcTable = (() => {
      const t = new Int32Array(256);
      for (let n = 0; n < 256; n += 1) {
        let c = n;
        for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
        t[n] = c;
      }
      return t;
    })();
    const crc32 = (b) => {
      let c = -1;
      for (let i = 0; i < b.length; i += 1) c = crcTable[(c ^ b[i]) & 0xff] ^ (c >>> 8);
      return (c ^ -1) >>> 0;
    };
    const mk = (k, v) => {
      const data = Buffer.from(`${k}\u0000${v}`, 'latin1');
      const type = Buffer.from('tEXt', 'latin1');
      const len = Buffer.alloc(4);
      len.writeUInt32BE(data.length, 0);
      const crc = Buffer.alloc(4);
      crc.writeUInt32BE(crc32(Buffer.concat([type, data])), 0);
      return Buffer.concat([len, type, data, crc]);
    };
    const iendAt = buf.lastIndexOf(Buffer.from('IEND', 'latin1')) - 4;
    const head = buf.subarray(0, iendAt);
    const tail = buf.subarray(iendAt);
    fs2.writeFileSync(
      png,
      Buffer.concat([head, ...chunks.map(([k, v]) => mk(k, String(v))), tail]),
    );
  }
  // THE WALK IS A FIELD, NOT A STRING INSIDE A FIELD. The control inventory used to exist only as
  // JSON inside measured.html, so a reader who opened the sidecar saw document metrics and had to be
  // told twice to parse a nested string before the controls appeared - and a pack whose numbers live
  // in prose is a pack that asks to be believed. The controls and their counts are top-level fields
  // beside measured now; measured.html stays for readers that already use it.
  const walk = (() => {
    try {
      return JSON.parse(measured.html);
    } catch {
      return { dom_bytes: null, controls: [], notRendered: null };
    }
  })();
  const controls = walk.controls ?? [];
  const liveRegions = walk.liveRegions ?? [];
  const liveRegionCounts = {
    total: liveRegions.length,
    visible: liveRegions.filter((r) => r.visible).length,
    visibleButEmpty: liveRegions.filter((r) => r.visible && r.textLength === 0).length,
    hiddenButNotEmpty: liveRegions.filter((r) => !r.visible && r.textLength > 0).length,
    assertive: liveRegions.filter((r) => r.politeness === 'assertive').length,
    polite: liveRegions.filter((r) => r.politeness === 'polite').length,
  };
  const floor = controls.length ? controls[0].floor : Number(process.env.FLOOR_PX ?? 44);
  const controlCounts = {
    floor,
    painted: controls.length,
    notRendered: walk.notRendered ?? null,
    underFloor: controls.filter((c) => c.underFloor).length,
    underFloorCoveredByRow: controls.filter((c) => c.underFloor && c.coveredByRow).length,
    underFloorUncovered: controls.filter((c) => c.underFloor && !c.coveredByRow).length,
    underHardStop: controls.filter((c) => !c.coveredByRow && (c.box.w < 36 || c.box.h < 36)).length,
    domBytes: walk.dom_bytes ?? null,
  };
  writeFileSync(
    `${outDir}/${f.name}.pack.json`,
    JSON.stringify(
      {
        stamp: new Date().toISOString(),
        commit,
        port,
        serverPid,
        build_disk: diskBuild,
        build_served: measured.scripts.join(','),
        width: f.width,
        height: f.height,
        capture_mode: 'production build (next build + next start), CDP viewport capture',
        api:
          process.env.API_LABEL ??
          'real FastAPI on 127.0.0.1:8000 against a PostgreSQL 17 rehearsal database',
        controlCounts,
        controls,
        liveRegionCounts,
        liveRegions,
        measured,
      },
      null,
      1,
    ),
  );
  results.push({
    name: f.name,
    width: f.width,
    rows: measured.rows.length,
    heads: measured.heads.length,
    hmr: measured.hasHmr,
    guard: 'pass',
  });
  ws.close();
  chrome.kill('SIGKILL');
}
console.log(JSON.stringify(results, null, 1));
