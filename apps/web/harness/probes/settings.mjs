// L1's measurements, taken in the same tab and viewport as the frame they describe.
//
// Why this exists: the pack carries rects and computed styles per element, which is enough
// for a grid and a type scale, but not for the four checks a reviewer is most likely to
// guess at - clipped ink, contrast against the ACTUAL background, the edge every field in a
// list shares, and which element carries the most visual weight. Each of those needs a walk
// the pack does not do (a Range over a text node, the ancestor chain above a background, the
// row a field sits in), so it is done here, in the page, and printed as one JSON object.
//
// Every row it prints is a measurement with the numbers behind it. Nothing here decides
// whether a difference is a defect: it reports, and the round log judges.
export const SETTINGS_LENS_EXPR = `(() => {
  const rgb = (s) => {
    const m = /rgba?\\(([^)]+)\\)/.exec(s || '');
    if (!m) return null;
    const p = m[1].split(',').map(Number);
    return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
  };
  const lum = ({ r, g, b }) => {
    const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
  };
  const ratio = (a, b) => {
    const l1 = lum(a), l2 = lum(b);
    const hi = Math.max(l1, l2), lo = Math.min(l1, l2);
    return (hi + 0.05) / (lo + 0.05);
  };
  const blend = (fg, bg) => ({
    r: fg.r * fg.a + bg.r * (1 - fg.a),
    g: fg.g * fg.a + bg.g * (1 - fg.a),
    b: fg.b * fg.a + bg.b * (1 - fg.a),
    a: 1,
  });
  // The background a run is actually painted on: every ancestor's colour composited in order,
  // not just the first opaque one, because a 4% tint over a panel is still a background.
  const bgOf = (el) => {
    const layers = [];
    let n = el;
    while (n && n.nodeType === 1) {
      const c = rgb(getComputedStyle(n).backgroundColor);
      if (c && c.a > 0) layers.push(c);
      if (c && c.a >= 1) break;
      n = n.parentElement;
    }
    let base = { r: 255, g: 255, b: 255, a: 1 };
    for (let i = layers.length - 1; i >= 0; i -= 1) base = blend(layers[i], base);
    return base;
  };
  const visible = (el) => {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || Number(cs.opacity) === 0) return false;
    const b = el.getBoundingClientRect();
    return b.width > 0 && b.height > 0;
  };
  const label = (el) => {
    const t = (el.textContent || '').replace(/\\s+/g, ' ').trim();
    return t.slice(0, 60);
  };

  // ---- text runs: contrast and clipped ink -------------------------------------------
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const runs = [];
  const clipped = [];
  let contrastChecked = 0;
  let contrastFail = 0;
  let minRatio = 99;
  let minRow = null;
  const worst = [];
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const text = (node.textContent || '').replace(/\\s+/g, ' ').trim();
    if (!text) continue;
    const el = node.parentElement;
    if (!el || !visible(el)) continue;
    const cs = getComputedStyle(el);
    const fg = rgb(cs.color);
    if (!fg) continue;
    const bg = bgOf(el);
    const size = parseFloat(cs.fontSize) || 16;
    const weight = Number(cs.fontWeight) || 400;
    const large = size >= 24 || (size >= 18.66 && weight >= 700);
    const r = ratio(fg.a >= 1 ? fg : blend(fg, bg), bg);
    contrastChecked += 1;
    if (r < minRatio) { minRatio = r; minRow = { text: text.slice(0, 60), size, weight, color: cs.color, bg }; }
    if (r < (large ? 3 : 4.5)) {
      contrastFail += 1;
      if (worst.length < 12) worst.push({ text: text.slice(0, 60), ratio: Math.round(r * 100) / 100, size, weight, color: cs.color, bg: 'rgb(' + Math.round(bg.r) + ',' + Math.round(bg.g) + ',' + Math.round(bg.b) + ')' });
    }
    // Clipped ink: every line box of the run must sit inside the padding box of its container
    // and inside the client box of every ancestor that clips.
    const range = document.createRange();
    range.selectNodeContents(node);
    const rects = Array.from(range.getClientRects());
    for (const rect of rects) {
      let n = el;
      // THE NEAREST CLIPPING ANCESTOR DECIDES. Walking the whole chain reported every label
      // below the fold as clipped by the shell's own overflow:hidden - which is the scroll
      // contract, not a cut, because the main element between them scrolls. An outer box can only cut
      // what the inner one has already scrolled out of reach.
      let decided = false;
      while (n && n.nodeType === 1 && !decided) {
        const ncs = getComputedStyle(n);
        // Only hidden/clip CUTS ink. A scroll container (auto/scroll) holds content a person can
        // reach, and counting it as a clip reported every label below the fold as a defect on the
        // first run - an instrument whose model of "clipped" was narrower than the word.
        // A scroll container between the ink and a clipping box makes it reachable: the person
        // scrolls and the ink arrives. Whichever comes first, walking up, decides.
        const scrolls = /auto|scroll/.test(ncs.overflowX) || /auto|scroll/.test(ncs.overflowY);
        if (scrolls) { decided = true; }
        const clips = /hidden|clip/.test(ncs.overflowX) || /hidden|clip/.test(ncs.overflowY);
        // Screen-reader-only text is clipped to a 1px box on purpose; it is not ink a person sees.
        const nbox = n.getBoundingClientRect();
        const srOnly = /sr-only/.test((n.className || '').toString()) || (nbox.width <= 1 && nbox.height <= 1);
        if (clips && !srOnly) {
          decided = true;
          const b = nbox;
          const pl = parseFloat(ncs.paddingLeft), pr = parseFloat(ncs.paddingRight);
          const pt = parseFloat(ncs.paddingTop), pb = parseFloat(ncs.paddingBottom);
          const outLeft = rect.left < b.left + pl - 1;
          const outRight = rect.right > b.right - pr + 1;
          // A line box is taller than its glyphs, so a vertical comparison is only a finding when
          // the box itself is shorter than the line: a 2px overflow of an inline-flex label is the
          // line box, not sliced ink. Horizontal overflow is what truncates letters.
          const lineHeight = parseFloat(ncs.lineHeight) || 0;
          const fontSize = parseFloat(ncs.fontSize) || 16;
          const verticalTolerance = Math.max(1, (lineHeight - fontSize) / 2);
          const outTop = rect.top < b.top + pt - verticalTolerance;
          const outBottom = rect.bottom > b.bottom - pb + verticalTolerance;
          const out = outLeft || outRight || outTop || outBottom;
          if (out && clipped.length < 15) {
            clipped.push({
              text: text.slice(0, 50),
              container: n.tagName.toLowerCase() + '.' + (n.className || '').toString().split(/\\s+/).slice(0, 2).join('.'),
              overflow: ncs.overflow,
              axis: outLeft ? 'left' : outRight ? 'right' : outTop ? 'top' : 'bottom',
              ink: { l: Math.round(rect.left), r: Math.round(rect.right), t: Math.round(rect.top), b: Math.round(rect.bottom) },
              box: { l: Math.round(b.left), r: Math.round(b.right), t: Math.round(b.top), b: Math.round(b.bottom) },
              scrollW: n.scrollWidth, clientW: n.clientWidth,
            });
          }
        }
        n = n.parentElement;
      }
    }
    runs.push({ text: text.slice(0, 60), size, weight, ratio: Math.round(r * 100) / 100 });
  }

  // ---- fields: the edge every field in the form shares --------------------------------
  const fields = Array.from(document.querySelectorAll('input:not([type="hidden"]), select, textarea'))
    .filter(visible)
    .map((el) => {
      const b = el.getBoundingClientRect();
      return {
        name: el.getAttribute('aria-label') || el.id || el.tagName.toLowerCase(),
        x: Math.round(b.left), r: Math.round(b.right), y: Math.round(b.top), w: Math.round(b.width),
        disabled: el.disabled === true,
      };
    });
  const byRow = {};
  for (const f of fields) {
    const key = String(Math.round(f.y / 4) * 4);
    byRow[key] = byRow[key] || { y: Number(key), lefts: [], rights: [], names: [] };
    byRow[key].lefts.push(f.x);
    byRow[key].rights.push(f.r);
    byRow[key].names.push(f.name);
  }

  // ---- the block grid: the page's top-level blocks -----------------------------------
  const main = document.querySelector('main');
  const column = main ? main.querySelector(':scope > div') : null;
  const blocks = column
    ? Array.from(column.children).filter(visible).map((el) => {
        const b = el.getBoundingClientRect();
        return {
          tag: el.tagName.toLowerCase(),
          text: label(el).slice(0, 30),
          x: Math.round(b.left), r: Math.round(b.right), y: Math.round(b.top), h: Math.round(b.height),
        };
      })
    : [];

  // ---- visual weight: what a person's eye lands on first ------------------------------
  const weights = [];
  for (const el of document.querySelectorAll('main *')) {
    if (!visible(el)) continue;
    const b = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    const own = Array.prototype.filter.call(el.childNodes, (n) => n.nodeType === 3).map((n) => n.textContent).join(' ').trim();
    if (own) {
      const size = parseFloat(cs.fontSize) || 16;
      const weight = Number(cs.fontWeight) || 400;
      weights.push({ kind: 'text', text: own.slice(0, 40), score: Math.round(size * weight), size, weight, y: Math.round(b.top) });
    }
    const bg = rgb(cs.backgroundColor);
    if (bg && bg.a >= 0.5 && b.width * b.height > 900 && el.matches('button, a, [role="button"]')) {
      weights.push({ kind: 'filled-control', text: label(el).slice(0, 40), score: Math.round(b.width * b.height * bg.a), size: 0, weight: 0, y: Math.round(b.top) });
    }
  }
  weights.sort((a, b) => b.score - a.score);

  return {
    viewport: { w: innerWidth, h: innerHeight },
    document: { scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth, scrollHeight: document.documentElement.scrollHeight },
    contrast: { checked: contrastChecked, fail: contrastFail, min: Math.round(minRatio * 100) / 100, worst },
    clipped,
    fields: { count: fields.length, rows: Object.values(byRow), distinctLefts: Array.from(new Set(fields.map((f) => f.x))).sort((a, b) => a - b), distinctRights: Array.from(new Set(fields.map((f) => f.r))).sort((a, b) => a - b) },
    blocks: { count: blocks.length, distinctLefts: Array.from(new Set(blocks.map((b) => b.x))), distinctRights: Array.from(new Set(blocks.map((b) => b.r))), items: blocks.slice(0, 14) },
    weightTop: weights.slice(0, 6),
  };
})()`;
