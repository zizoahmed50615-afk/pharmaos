// The computed evaluation function.
//
// One run reads the live DOM at an exact viewport (CDP, because --dump-dom will
// not render narrower than ~500 CSS px) and returns every number a review round
// needs: the top bar's boxes, contrast and targets, the hero's placement against
// the drawing's measures, the mobile type scale, and what occupies the empty
// space at the end of the page.
//
// Same bundle as render.mjs: run render.mjs first.
import { spawn } from 'node:child_process';
import { DEFAULT_WIDTHS } from './pack-arms.mjs';
import { writeFileSync, existsSync } from 'node:fs';
import { attachFetch } from './net.mjs';

const OUT = process.env.HARNESS_OUT ?? '/tmp/harness/dist';
if (!existsSync(`${OUT}/page.html`)) throw new Error('run render.mjs first to build the bundle');
const CHROME = process.env.CHROME ?? '/usr/bin/google-chrome-stable';
const PORT = 9334;
const PAGE = process.env.HARNESS_PAGE ?? 'home';

const PAGE_FN = `(async () => {
  const out = {};
  const box = (el) => { const b = el.getBoundingClientRect(); return {x:Math.round(b.x),y:Math.round(b.y),w:Math.round(b.width),h:Math.round(b.height),bottom:Math.round(b.bottom),centre:Math.round(b.x + b.width/2)}; };
  const paint = (el) => { const c = getComputedStyle(el); return {color:c.color,bg:c.backgroundColor,size:c.fontSize,lineHeight:c.lineHeight,weight:c.fontWeight}; };

  const header = document.querySelector('header');
  if (header) {
    const hc = getComputedStyle(header);
    out.header = {box: box(header), bg: hc.backgroundColor};
    const targets = [...header.querySelectorAll('a,button,input,select,[role="menuitem"]')].filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
    out.targets = targets.map((el) => ({text: (el.textContent||'').trim().slice(0,20), box: box(el), paint: paint(el)}));
    // A child of a scroll container keeps its unclipped layout rect, so a row
    // that scrolls inside itself still reports an intersection with what sits
    // beside it. Intersect each rect with the first clipping ancestor before
    // comparing, so the measure reads what is on the screen.
    const visible = (el) => {
      let r = el.getBoundingClientRect();
      for (let p = el.parentElement; p; p = p.parentElement) {
        const cs = getComputedStyle(p);
        if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
          const pr = p.getBoundingClientRect();
          const left = Math.max(r.left, pr.left), right = Math.min(r.right, pr.right);
          const top = Math.max(r.top, pr.top), bottom = Math.min(r.bottom, pr.bottom);
          r = { left, right, top, bottom, width: Math.max(0, right - left), height: Math.max(0, bottom - top) };
          break;
        }
      }
      return r;
    };
    out.overlaps = [];
    for (let i = 1; i < targets.length; i += 1) {
      const a = visible(targets[i - 1]), b = visible(targets[i]);
      const w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (w > 0 && h > 0) out.overlaps.push({a: (targets[i-1].textContent||'').trim().slice(0,18), b: (targets[i].textContent||'').trim().slice(0,18), area: Math.round(w * h)});
    }
    // Menus clipped by a scroll container still have a layout rect; count only
    // the ones with a visible width, so a destination that vanished behind the
    // clip shows up as a number.
    out.menuTotal = header.querySelectorAll('[data-menu-button], [data-menu-inert]').length;
    const overflowBtn = header.querySelector('[data-menu-overflow-button]');
    out.overflowCount = overflowBtn ? Number(overflowBtn.getAttribute('data-menu-overflow-count') || 0) : 0;
    out.visibleMenuCount = [...header.querySelectorAll('[data-menu-button], [data-menu-inert]')].filter((el) => {
      let r = el.getBoundingClientRect();
      for (let p = el.parentElement; p; p = p.parentElement) {
        const cs = getComputedStyle(p);
        if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
          const pr = p.getBoundingClientRect();
          r = { left: Math.max(r.left, pr.left), right: Math.min(r.right, pr.right), width: 0 };
          break;
        }
      }
      return r.right - r.left > 4;
    }).length;
    out.gaps = targets.slice(1).map((t, i) => Math.round(Math.abs(targets[i].getBoundingClientRect().x - (t.getBoundingClientRect().x + t.getBoundingClientRect().width))));
    const seen = {};
    [...header.querySelectorAll('*')].forEach((el) => {
      if (!(el.textContent||'').trim()) return;
      const p = paint(el);
      if (p.color === 'rgba(0, 0, 0, 0)') return;
      const px = parseFloat(p.size);
      if (!seen[p.color] || px < seen[p.color].px) seen[p.color] = {px, weight: p.weight};
    });
    out.headerTextColors = seen;
  }

  // The hero, read against the drawing: the name and mark centred on the page,
  // the search field centred under it at the drawn width.
  const name = document.querySelector('[data-home-pharmacy]');
  const search = document.querySelector('[data-home-search]');
  const status = document.querySelector('[data-home-status]');
  const main = document.querySelector('main') || document.body;
  if (name) out.hero = out.hero || {}, out.hero.name = box(name), out.hero.lockup = box(name.parentElement);
  if (search) out.hero = out.hero || {}, out.hero.search = box(search);
  if (status) out.hero = out.hero || {}, out.hero.status = box(status);
  // Which side each side-sensitive element actually renders on, measured from
  // the DOM rather than read off a class: a flex order, an absolute inset or a
  // column order puts something on the wrong edge with no left/right property
  // anywhere in sight.
  const rail = document.querySelector('[data-icon-rail]');
  const avatar = document.querySelector('header [aria-hidden].rounded-full') || document.querySelector('header .rounded-full');
  const userName = document.querySelector('[data-user-menu-button]');
  const vw = window.innerWidth;
  out.sides = {
    viewportWidth: vw,
    rail: rail ? Object.assign(box(rail), { edge: box(rail).centre > vw / 2 ? 'right' : 'left' }) : null,
    avatar: avatar ? Object.assign(box(avatar), { edge: box(avatar).centre > vw / 2 ? 'right' : 'left' }) : null,
    userButton: userName ? Object.assign(box(userName), { edge: box(userName).centre > vw / 2 ? 'right' : 'left' }) : null,
    avatarIsInboardOfName: avatar && userName ? box(avatar).centre > box(userName).centre : null,
  };
  // Icon-and-label pairs, measured: in an RTL interface the leading icon must
  // be the greater x. A pair is any element whose children are exactly one svg
  // and one run of text.
  const pairs = [];
  [...main.querySelectorAll('*')].forEach((el) => {
    const svg = el.querySelector(':scope > svg');
    if (!svg) return;
    if (svg.hasAttribute('data-icon-trailing') || el.querySelector('[data-icon-trailing]')) return;
    let labelCentre = null;
    for (const node of el.childNodes) {
      if (node.nodeType === 3 && (node.textContent || '').trim().length > 1) {
        const r = document.createRange();
        r.selectNodeContents(node);
        const b = r.getBoundingClientRect();
        if (b.width > 1) labelCentre = b.x + b.width / 2;
      }
    }
    if (labelCentre === null) {
      const span = [...el.children].find((c) => c.tagName !== 'svg' && (c.textContent || '').trim().length > 1);
      if (span) { const b = span.getBoundingClientRect(); labelCentre = b.x + b.width / 2; }
    }
    if (labelCentre === null) return;
    const sb = svg.getBoundingClientRect();
    pairs.push({text: (el.textContent || '').trim().slice(0, 18), iconX: Math.round(sb.x + sb.width / 2), labelX: Math.round(labelCentre), ok: (sb.x + sb.width / 2) > labelCentre});
  });
  out.iconPairs = {total: pairs.length, failing: pairs.filter((p) => !p.ok).length, sample: pairs.filter((p) => !p.ok).slice(0, 6)};

  // Contrast of every piece of text against the surface behind it. A colour
  // that does not change with the theme is invisible to a screenshot review
  // until someone opens the dark theme, so it is a number here.
  const lum = (rgb) => {
    const m = rgb.match(/[0-9]+/g);
    if (!m) return null;
    const [r, g, b] = m.slice(0, 3).map((v) => {
      const c = Number(v) / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const ratio = (a, b) => {
    const la = lum(a), lb = lum(b);
    if (la === null || lb === null) return null;
    const hi = Math.max(la, lb), lo = Math.min(la, lb);
    return Math.round(((hi + 0.05) / (lo + 0.05)) * 100) / 100;
  };
  const opaqueBg = (el) => {
    for (let p = el; p; p = p.parentElement) {
      const bg = getComputedStyle(p).backgroundColor;
      if (bg && bg !== 'rgba(0, 0, 0, 0)' && !bg.startsWith('rgba(0, 0, 0, 0)')) return bg;
    }
    return getComputedStyle(document.body).backgroundColor;
  };
  const worst = [];
  [...main.querySelectorAll('*')].slice(0, 400).forEach((el) => {
    if (el.children.length > 0) return;
    const text = (el.textContent || '').trim();
    if (text.length < 2) return;
    const b = el.getBoundingClientRect();
    if (b.width < 2 || b.height < 2) return;
    const cs = getComputedStyle(el);
    const r = ratio(cs.color, opaqueBg(el));
    if (r !== null && r < 4.5) worst.push({text: text.slice(0, 22), ratio: r, color: cs.color, bg: opaqueBg(el), size: cs.fontSize});
  });
  out.contrast = {failing: worst.length, worst: worst.sort((a, b) => a.ratio - b.ratio).slice(0, 6)};

  // The blocks grid: how ragged is its bottom edge, and how wide is the widest
  // single-line banner. Both are things a threshold cannot see, so they are
  // numbers here: ragged = the spread of the three columns' bottom edges.
  // Table rows: does the row hold its content, and is the identity cell the
  // anchor of the row by size and weight rather than by colour alone? A colour
  // check passes two cells that are typographically identical, which is how the
  // catalog identity column read as the dimmest thing on a dark screen.
  const rows = [...main.querySelectorAll('tbody tr')];
  if (rows.length) {
    const bad = [];
    rows.forEach((tr, index) => {
      const cells = [...tr.children];
      if (cells.length < 2) return;
      const rowBox = tr.getBoundingClientRect();
      const tallest = Math.max(...cells.map((td) => td.getBoundingClientRect().height));
      if (tallest > rowBox.height + 1) bad.push({index, kind: 'row-too-short', row: Math.round(rowBox.height), content: Math.round(tallest)});
      const style = (td) => getComputedStyle(td);
      const identity = style(cells[0]), secondary = style(cells[1] ?? cells[0]);
      const size = (s) => parseFloat(s.fontSize);
      const weight = (s) => Number(s.fontWeight);
      if (size(identity) < size(secondary) || weight(identity) < weight(secondary)) {
        bad.push({index, kind: 'identity-not-anchor', identity: identity.fontSize + '/' + identity.fontWeight, secondary: secondary.fontSize + '/' + secondary.fontWeight});
      }
    });
    // A row's own box is not the space it occupies: the cart table spaces its rows,
    // and a rect that stops at the border leaves the gap out of every measurement
    // taken from it. Both numbers are reported, so a row rect can be read either way.
    const table = rows[0].closest('table');
    const spacing = table ? parseFloat(getComputedStyle(table).borderSpacing.split(' ')[0]) || 0 : 0;
    out.rows = {
      count: rows.length,
      spacing,
      failures: bad.length,
      sample: bad.slice(0, 4),
      slots: rows.slice(0, 4).map((tr) => {
        const b = tr.getBoundingClientRect();
        return {top: Math.round(b.top), bottom: Math.round(b.bottom), height: Math.round(b.height), slotBottom: Math.round(b.bottom + spacing), slotHeight: Math.round(b.height + spacing)};
      }),
    };
  }

  const cards = [...main.querySelectorAll('[data-home-block]')];
  if (cards.length) {
    // Cards that start on the same line are one row. The bottom edge is a line
    // when every card in a row ends at the same y; the raggedness is the worst
    // spread inside any row, so a single-column layout cannot be ragged.
    const rows = new Map();
    cards.forEach((el) => {
      const b = el.getBoundingClientRect();
      const key = Math.round(b.top / 8);
      rows.set(key, [...(rows.get(key) ?? []), Math.round(b.bottom)]);
    });
    const spreads = [...rows.values()].map((bottoms) => Math.max(...bottoms) - Math.min(...bottoms));
    out.grid = {rows: rows.size, cards: cards.length, ragged: spreads.length ? Math.max(...spreads) : 0, spreads};
  }
  out.banners = [...document.querySelectorAll('[role="alert"]')].map((el) => {
    const b = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return {text: (el.textContent || '').trim().slice(0, 18), w: Math.round(b.width), align: cs.textAlign, lines: Math.round(b.height / parseFloat(cs.lineHeight || '20'))};
  }).filter((b) => b.w > 200);

  // The second row: the tab strip's own targets, same question as the bar's.
  const tabBar = document.querySelector('[data-tab-bar]') || document.querySelector('nav[aria-label]');
  if (tabBar) {
    const tt = [...tabBar.querySelectorAll('a,button')].filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
    out.tabBar = {box: box(tabBar), targets: tt.map((el) => ({text: (el.textContent||'').trim().slice(0,16), box: box(el)}))};
  }
  out.main = {box: box(main), scrollHeight: main.scrollHeight, clientHeight: main.clientHeight, padding: getComputedStyle(main).padding};

  // Typography: every leaf that holds text, with its real line box.
  const blocks = [];
  [...main.querySelectorAll('*')].forEach((el) => {
    if (el.children.length > 0) return;
    const text = (el.textContent||'').trim();
    if (text.length < 2) return;
    const b = el.getBoundingClientRect();
    if (b.width < 1 || b.height < 1) return;
    const p = paint(el);
    const fs = parseFloat(p.size);
    const lh = p.lineHeight === 'normal' ? fs * 1.2 : parseFloat(p.lineHeight);
    const lines = Math.max(1, Math.round(b.height / lh));
    blocks.push({text: text.slice(0, 28), size: fs, lh: Math.round(lh * 10) / 10, ratio: Math.round((lh / fs) * 100) / 100, lines, chars: text.length, charsPerLine: Math.round(text.length / lines), w: Math.round(b.width), y: Math.round(b.y)});
  });
  out.blocks = blocks;

  // The end of the page: scroll the app's own scroll container (main) to its
  // end, then ask what actually occupies the space under the last content.
  const scroller = document.querySelector('main');
  if (scroller) scroller.scrollTop = scroller.scrollHeight;
  await new Promise((r) => setTimeout(r, 200));
  const sb = scroller ? scroller.getBoundingClientRect() : { bottom: window.innerHeight, top: 0 };
  const last = [...(scroller || document.body).querySelectorAll('*')]
    .filter((el) => { const b = el.getBoundingClientRect(); return b.height > 4 && b.width > 4 && b.bottom <= sb.bottom + 1; })
    .pop();
  const lastB = last ? last.getBoundingClientRect() : null;
  out.end = {
    scrollTop: scroller ? Math.round(scroller.scrollTop) : null,
    scrollHeight: scroller ? scroller.scrollHeight : null,
    clientHeight: scroller ? scroller.clientHeight : null,
    lastTag: last ? last.tagName.toLowerCase() : null,
    lastText: last ? (last.textContent || '').trim().slice(0, 30) : null,
    lastBottom: lastB ? Math.round(lastB.bottom) : null,
    gapBelowLast: lastB ? Math.round(sb.bottom - lastB.bottom) : null,
  };
  const probes = [];
  if (lastB) {
    for (const frac of [0.25, 0.5, 0.75]) {
      const y = Math.round(lastB.bottom + (sb.bottom - lastB.bottom) * frac);
      const el = document.elementFromPoint(Math.round(window.innerWidth / 2), y);
      const b = el ? el.getBoundingClientRect() : null;
      probes.push({ y, tag: el ? el.tagName.toLowerCase() : null, cls: el ? (el.className || '').toString().slice(0, 70) : null, text: el ? (el.textContent || '').trim().slice(0, 24) : null, box: b ? { y: Math.round(b.y), h: Math.round(b.height) } : null });
    }
  }
  out.end.probes = probes;
  return out;
})()`;

const chrome = spawn(CHROME, [
  '--headless=new',
  '--disable-gpu',
  '--no-sandbox',
  '--hide-scrollbars',
  '--user-data-dir=/tmp/chrome-probe',
  '--allow-file-access-from-files',
  `--remote-debugging-port=${PORT}`,
  'about:blank',
]);
chrome.stderr.on('data', () => {});

async function waitForChrome() {
  for (let i = 0; i < 60; i += 1) {
    try {
      const res = await attachFetch(`http://127.0.0.1:${PORT}/json/version`);
      const v = await res.json();
      if (v.webSocketDebuggerUrl) return v.webSocketDebuggerUrl;
    } catch {
      /* not up yet */
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error('chrome did not open the debug port');
}

const ws = new WebSocket(await waitForChrome());
await new Promise((r) => ws.addEventListener('open', r, { once: true }));
let id = 0;
const pending = new Map();
ws.addEventListener('message', (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    pending.get(msg.id)(msg);
    pending.delete(msg.id);
  }
});
function send(method, params = {}, sessionId) {
  id += 1;
  const msg = { id, method, params };
  if (sessionId) msg.sessionId = sessionId;
  ws.send(JSON.stringify(msg));
  return new Promise((resolve) => pending.set(id, resolve));
}

const { result: t } = await send('Target.createTarget', { url: 'about:blank' });
const { result: a } = await send('Target.attachToTarget', { targetId: t.targetId, flatten: true });
const sid = a.sessionId;
await send('Page.enable', {}, sid);
await send('Runtime.enable', {}, sid);

const results = [];
for (const theme of ['light', 'dark']) {
  for (const [name, width, height] of (process.env.HARNESS_WIDTHS ?? DEFAULT_WIDTHS)
    .split(',')
    .map((entry) => {
      const [w, h, label] = entry.split(':');
      return [label ?? `${w}`, Number(w), Number(h)];
    })) {
    await send(
      'Emulation.setDeviceMetricsOverride',
      { width, height, deviceScaleFactor: 1, mobile: false },
      sid,
    );
    await send(
      'Page.navigate',
      { url: `file://${OUT}/page.html?theme=${theme}&page=${PAGE}` },
      sid,
    );
    await new Promise((r) => setTimeout(r, 2200));
    const ev = await send(
      'Runtime.evaluate',
      { expression: PAGE_FN, returnByValue: true, awaitPromise: true },
      sid,
    );
    results.push({
      theme,
      name,
      width,
      height,
      data: ev.result?.result?.value ?? { error: 'no value' },
    });
  }
}
writeFileSync('/tmp/eval.json', JSON.stringify(results, null, 2));
for (const r of results) {
  const d = r.data;
  if (d.error) {
    console.log(`${r.theme}/${r.name}: ${d.error}`);
    continue;
  }
  const tg = d.targets ?? [];
  const minT = tg.length ? Math.min(...tg.map((x) => Math.min(x.box.w, x.box.h))) : 0;
  const minGap = d.gaps?.length ? Math.min(...d.gaps) : null;
  console.log(
    `${r.theme}/${r.name}: bar ${d.header?.box.w}x${d.header?.box.h} targets ${tg.length} minTarget ${minT} minGap ${minGap} | hero ${d.hero?.search?.w ?? '-'}px | blocks ${(d.blocks ?? []).length} | end gap ${d.end?.gapBelowLast} doc ${d.end?.docHeight}`,
  );
}
ws.close();
chrome.kill('SIGKILL');
