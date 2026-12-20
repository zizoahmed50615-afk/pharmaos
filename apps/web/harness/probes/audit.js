(() => {
  const vw = innerWidth;
  const main = document.querySelector('main') || document.body;
  const rect = (el) => el.getBoundingClientRect();
  const path = (el) => {
    const bits = [];
    let n = el;
    while (n && n !== document.body && bits.length < 3) {
      const tag = n.tagName.toLowerCase();
      const cls =
        n.className && typeof n.className === 'string'
          ? n.className.split(/\s+/).slice(0, 2).join('.')
          : '';
      bits.unshift(cls ? tag + '.' + cls : tag);
      n = n.parentElement;
    }
    return bits.join('>');
  };
  const txt = (el, n) =>
    (
      (el.getAttribute && (el.getAttribute('aria-label') || el.getAttribute('placeholder'))) ||
      el.textContent ||
      el.tagName ||
      ''
    )
      .trim()
      .slice(0, 34) || String(n);

  const overflowX = main.scrollWidth - main.clientWidth;

  const wide = [];
  for (const el of document.querySelectorAll('main *')) {
    const r = rect(el);
    if (!r.width) continue;
    if (r.right > vw + 1 || r.left < -1) {
      wide.push({ p: path(el), l: Math.round(r.left), r: Math.round(r.right), t: txt(el) });
      if (wide.length > 7) break;
    }
  }

  const clipped = [];
  for (const el of document.querySelectorAll('main *')) {
    if (el.children.length) continue;
    const cs = getComputedStyle(el);
    if (
      (cs.overflow !== 'visible' || cs.textOverflow === 'ellipsis') &&
      el.scrollWidth > el.clientWidth + 1
    ) {
      clipped.push({ p: path(el), sw: el.scrollWidth, cw: el.clientWidth, t: txt(el) });
      if (clipped.length > 7) break;
    }
  }

  const small = [];
  for (const el of document.querySelectorAll(
    'main button, main a, main summary, main input, main select, main [role="button"]',
  )) {
    const r = rect(el);
    if (!r.width || !r.height) continue;
    if (r.height < 44 || r.width < 44)
      small.push({ p: path(el), w: Math.round(r.width), h: Math.round(r.height), t: txt(el) });
  }

  const inter = [
    ...document.querySelectorAll('main button, main a, main input, main select, main summary'),
  ]
    .map((el) => ({ el, r: rect(el) }))
    .filter((o) => o.r.width > 0 && o.r.height > 0)
    .sort((a, b) => a.r.top - b.r.top);
  const first = inter.length ? { y: Math.round(inter[0].r.top), t: txt(inter[0].el) } : null;

  const strip = document.querySelector('[data-tab-compact]');
  const title = [...document.querySelectorAll('main h1, main h2')].find((el) => rect(el).width > 0);
  return JSON.stringify({
    vw,
    overflowX,
    wide: wide.slice(0, 6),
    clipped: clipped.slice(0, 6),
    smallCount: small.length,
    small: small.slice(0, 8),
    first,
    stripH: strip ? Math.round(rect(strip).height) : null,
    stripY: strip ? Math.round(rect(strip).top) : null,
    titleY: title ? Math.round(rect(title).top) : null,
  });
})();
