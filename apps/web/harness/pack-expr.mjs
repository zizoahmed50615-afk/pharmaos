// The measurement pack expression: one dump of everything a round needs to run a
// check that says "measure" instead of eyeballing a capture.
//
// It lives in one place and is evaluated in the SAME tab, at the SAME viewport,
// as the screenshot it ships with. That is the whole point: a pack produced by a
// second render is a different page, and a number from a different page is worse
// than no number, because it looks like evidence.
import { BIDI_CHECK } from './bidi-check.mjs';
import { ACCNAME_SOURCE } from './accname.mjs';

export const PACK_EXPR = `(() => {
  const style = (el) => {
    const c = getComputedStyle(el);
    return {
      color: c.color, background: c.backgroundColor,
      fontFamily: c.fontFamily, fontSize: c.fontSize, fontWeight: c.fontWeight, lineHeight: c.lineHeight,
      padding: [c.paddingTop, c.paddingRight, c.paddingBottom, c.paddingLeft].join(' '),
      margin: [c.marginTop, c.marginRight, c.marginBottom, c.marginLeft].join(' '),
      gap: c.gap || c.columnGap || c.rowGap,
      borderWidth: c.borderTopWidth, borderColor: c.borderTopColor, borderRadius: c.borderTopLeftRadius,
      boxShadow: c.boxShadow, overflow: c.overflow, opacity: c.opacity, direction: c.direction,
    };
  };
  const path = (el) => {
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && parts.length < 12) {
      let part = node.tagName.toLowerCase();
      if (node.id) { parts.unshift(part + '#' + node.id); break; }
      const cls = (node.className || '').toString().trim().split(/\\s+/).filter(Boolean).slice(0, 2).join('.');
      if (cls) part += '.' + cls;
      const parent = node.parentElement;
      if (parent) {
        const same = Array.prototype.filter.call(parent.children, (c) => c.tagName === node.tagName);
        if (same.length > 1) part += ':nth(' + (same.indexOf(node) + 1) + ')';
      }
      parts.unshift(part);
      node = node.parentElement;
    }
    return parts.join(' > ');
  };
  // ONE DEFINITION OF THE ACCESSIBLE NAME, shared with its test: harness/accname.mjs.
  const accName = ${ACCNAME_SOURCE};
  const elements = [];
  for (const el of document.querySelectorAll('body *')) {
    if (/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(el.tagName)) continue;
    const b = el.getBoundingClientRect();
    if (b.width === 0 || b.height === 0) continue;
    if (elements.length >= 4000) break;
    const own = Array.prototype.filter.call(el.childNodes, (n) => n.nodeType === 3).map((n) => n.textContent).join(' ').trim();
    const rawText = (own || el.textContent || '').replace(/\\s+/g, ' ').trim();
    const textPrefix = rawText.slice(0, 120);
    elements.push({ path: path(el), tag: el.tagName.toLowerCase(), textPrefix, textLength: rawText.length, textTruncated: rawText.length > 120, rect: { x: Math.round(b.left), y: Math.round(b.top), w: Math.round(b.width), h: Math.round(b.height) }, style: style(el) });
  }
  const focusable = Array.prototype.slice.call(document.querySelectorAll('a[href], button, input, select, textarea, [tabindex]:not([tabindex="-1"])'))
    .filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; })
    .map((el, index) => {
      const named = accName(el);
      return {
        order: index + 1,
        path: path(el),
        tag: el.tagName.toLowerCase(),
        namePrefix: named.name.slice(0, 80),
        nameSource: named.nameSource,
        nameLength: named.name.length,
        nameTruncated: named.name.length > 80,
        disabled: el.disabled === true,
      };
    });
  const animations = (document.getAnimations ? document.getAnimations() : []).map((a) => ({
    name: a.animationName || (a.effect && a.effect.target ? a.effect.target.tagName : 'unknown'),
    duration: a.effect ? a.effect.getTiming().duration : null,
    iterations: a.effect ? a.effect.getTiming().iterations : null,
    playState: a.playState,
  }));
  // A duplicate rendering is a fix that added a rendering without removing the old one, and
  // three of those were reported in one day. The naive check - two elements with the same text -
  // fires on every message on every page, because every ancestor of a message carries the same
  // text, and that mistake is exactly what produced a false duplicate report from the reviewer.
  // So the rule is containment: two copies are two things a person can see at once, and an
  // ancestor and its child are one thing. Within a group of identical rendered text, drop every
  // element whose rect contains another member's rect, and what remains is the set of copies.
  // An aria-hidden element is not counted: a deliberate copy for the eye alone is not a second
  // thing for a reader to meet. A state may declare an exception with its reason; render.mjs
  // fails the run when a duplicate is undeclared.
  const RULE = 'two elements with the same rendered text where neither is a DOM ancestor of the other, aria-hidden excluded';
  const rectOf = (el) => el.getBoundingClientRect();
  const contains = (outer, inner) => outer.left <= inner.left + 0.5 && outer.top <= inner.top + 0.5 && outer.right >= inner.right - 0.5 && outer.bottom >= inner.bottom - 0.5 && (outer.width > inner.width + 0.5 || outer.height > inner.height + 0.5);
  const hidden = (el) => !!(el.closest && el.closest('[aria-hidden="true"]'));
  // Ancestry is the containment test, and it has to be the DOM's rather than the rect's: an
  // element that fills its parent has the same rect as its parent, so a rect-only rule calls a
  // wrapper and the page it wraps two copies of everything inside them. The first run of this
  // check did exactly that and reported div#root and div.flex.h-screen as duplicates of the whole
  // application. A DOM ancestor always contains its descendant's rect, so ancestry says the same
  // thing without the equal-rect blind spot.
  // A surface that is meant to show the same value twice declares itself in the markup with
  // data-pos-total-surface, so the exemption lives where the design decision is rather than in a
  // list of strings here that would drift. Everything else is held to the rule.
  const declaredSurface = (el) => !!(el.closest && el.closest('[data-pos-total-surface]'));
  // Two copies are two things a person can see at once, with one exception that has to be
  // handled or the check cries wolf on every list: a repeated row legitimately repeats its own
  // labels. Measured - the first version of this flagged "سعر الوحدة:" once per cart row, which
  // is one label per row and not a duplicate at all. So a group is a duplicate when either two
  // copies share a parent element (side by side, the same thing twice in one place), or two
  // copies sit at structurally different places in the document (the same sentence rendered by
  // two unrelated components). Two instances of the same repeated component - same tag and class
  // path, different parents - are a list, not a duplicate.
  const stripIndex = (p) => p.replace(/:nth\\(\\d+\\)/g, '');
  // THE SAME WORD IN TWO INSTRUMENTS IS NOT TWO COPIES. With the own-text rule in place, the shell's
  // remaining 1440 report is the navigation link الرئيسية and the page heading الرئيسية - a control in
  // the nav and a title in the content, which is how every application is laid out. They are different
  // landmarks, so a pair is only a duplicate when both copies sit in the same one.
  const landmark = (el) => {
    if (el.closest('nav, [role="navigation"]')) return 'nav';
    if (el.closest('main, [role="main"]')) return 'main';
    if (el.closest('header, [role="banner"]')) return 'banner';
    if (el.closest('footer, [role="contentinfo"]')) return 'footer';
    return 'other';
  };
  // ONE RENDERED UNIT, and a pair counts only inside one. A duplicate is two occurrences a reader would read as
  // ONE fact, so the two have to sit in the same unit: a table row, a dialog, a tab panel, a form, a list item, an
  // article or a section - and the page itself when none of those encloses them. Measured on 2026-12-19, three
  // lanes declared their way past this guard in one night, and all three declarations were the same shape:
  //   - two rows of one credit note carrying 0.00 and 111.25  -> two lines, two facts
  //   - a modal showing the note over the history row it covers -> one fact, two surfaces
  //   - a tab labelled «إنشاء مرتجع» and an empty state's button -> a place and an action
  // A guard that groups by string cannot tell those from a defect; a guard that groups by unit can.
  const UNIT =
    'tr, [role="row"], li, dialog, [role="dialog"], [role="tabpanel"], form, article, section, [data-unit]';
  const unitOf = (el) => (el && el.closest ? el.closest(UNIT) : null) || document.body;
  const unitLabel = (u) =>
    u === document.body
      ? 'page'
      : u.tagName.toLowerCase() + (u.getAttribute('role') ? '[role=' + u.getAttribute('role') + ']' : '');
  const copies = (members) => {
    const kept = [];
    for (const m of members) {
      if (declaredSurface(m.el)) continue;
      const b = rectOf(m.el);
      const isAncestorOfAnother = members.some((o) => o !== m && o.el !== m.el && o.el.contains(m.el));
      if (!isAncestorOfAnother) kept.push({ el: m.el, value: m.value ?? null, path: path(m.el), sig: stripIndex(path(m.el)), rect: { x: Math.round(b.left), y: Math.round(b.top), w: Math.round(b.width), h: Math.round(b.height) } });
    }
    if (kept.length < 2) return [];
    // MONEY IS COMPARED BY VALUE, NOT BY STRUCTURE. Three cases, and only the third is a defect:
    //   1. same slot, same value, identical text      -> not a duplicate (a price list)
    //   2. different slot, same value, identical text -> not a duplicate (unit price = line total at qty 1)
    //   3. different values, identical text           -> duplicate (two amounts collapsed into one string)
    // Structure keeps its job for text that carries no value; it is only scoped out where a value exists,
    // because sameParent and differentPlace both reason about layout when the question is about the number.
    // AND THE UNIT RULE APPLIES TO MONEY TOO. Two amounts that render the same text in two different units are
    // two facts - the same total on a note and on the row the note covers - so they are not a duplicate.
    const allOneUnit = kept.every((k) => unitOf(k.el) === unitOf(kept[0].el));
    const valued = kept.filter((k) => k.value !== null && k.value !== '');
    if (valued.length === kept.length) {
      const distinct = new Set(valued.map((k) => k.value));
      if (distinct.size === 1 || !allOneUnit) return [];
      return kept.map(({ path: pp, rect }) => ({ path: pp, rect, unit: unitLabel(unitOf(kept[0].el)) }));
    }
    let duplicate = false;
    for (let i = 0; i < kept.length && !duplicate; i += 1) {
      for (let j = i + 1; j < kept.length && !duplicate; j += 1) {
        if (landmark(kept[i].el) !== landmark(kept[j].el)) continue;
        // TWO UNITS ARE TWO FACTS. This is the line that stops the guard from reading a table as one sentence.
        if (unitOf(kept[i].el) !== unitOf(kept[j].el)) continue;
        const sameParent = kept[i].el.parentElement === kept[j].el.parentElement;
        const differentPlace = kept[i].sig !== kept[j].sig;
        if (sameParent || differentPlace) duplicate = true;
      }
    }
    return duplicate
      ? kept.map(({ path: pp, rect }) => ({ path: pp, rect, unit: unitLabel(unitOf(kept[0].el)) }))
      : [];
  };
  const textGroups = new Map();
  const roleGroups = new Map();
  for (const el of document.querySelectorAll('body *')) {
    if (/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(el.tagName)) continue;
    const b = el.getBoundingClientRect();
    if (b.width === 0 || b.height === 0) continue;
    if (hidden(el)) continue;
    // A GROUP IS ONE PIECE OF TEXT A PERSON READS ONCE, so the key is the element's OWN text - its
    // direct text nodes - and not its textContent. A wrapper's textContent IS its children's text,
    // which made every ancestor of a label a second copy of it, and the ancestry filter could not
    // save it: the wrapper and the leaf sit in different subtrees, so neither contains the other and
    // both survived. That is how the shell's الرئيسية was reported as a duplicate against a 1384x30
    // container whose only match was the label inside it, at 1440, where there is exactly one leaf
    // carrying that text. A leaf has no element children, so its own text is its whole text and
    // nothing is lost by asking for it.
    const ownText = (node) => {
      let out = '';
      for (const child of node.childNodes) if (child.nodeType === 3) out += child.textContent;
      return out;
    };
    const t = (el.children.length === 0 ? el.textContent : ownText(el)).replace(/\\s+/g, ' ').trim();
    // A DUPLICATE IS TWO COPIES IN ONE ROW, NOT THE SAME SENTENCE ON FIFTEEN ROWS. Grouping by the
    // string alone reported «الرصيد غير معروف لهذا الصنف» fifteen times on S10 at 1440, once per
    // line that has its own unknown stock - fifteen rows each stating their own fact, which is the
    // table working. The group key carries the row, so the rule is the one the screen needs: no
    // fact string appears twice inside one row.
    const rowKey = (node) => {
      const row = node.closest('[data-pos-line], [data-pos-result], tr, li, [role="row"]');
      if (!row) {
        // THE PHONE ROW'S SENTENCE SITS DIRECTLY IN THE TBODY, with no tr around it - one of the
        // two compositions this screen still has. A p that is a child of a tbody IS a row, and
        // saying so is what keeps fifteen of them from reading as one sentence fifteen times.
        const parent = node.parentElement;
        if (parent && (parent.tagName === 'TBODY' || parent.tagName === 'THEAD')) {
          return parent.tagName + ':' + Array.prototype.indexOf.call(parent.children, node);
        }
        return 'page';
      }
      const parent = row.parentElement;
      const at = parent ? Array.prototype.indexOf.call(parent.children, row) : 0;
      return row.tagName + ':' + at + ':' + (row.getAttribute('data-pos-line') || '');
    };
    // THE TILE'S LABEL IS PART OF THE FACT. A figure and the words that name it are one fact, and two
    // tiles naming two periods are two facts even when the number is the same: on a single-shift day
    // the shift card's expected cash and the day sheet's expected cash are the same amount, and
    // grouping by the string alone called the second a duplicate of the first. The label is read from
    // the words rendered beside the element, and only when they are short enough to be a label - a
    // paragraph keeps the old key, so nothing outside a labelled tile loosens. This does not let a
    // real duplicate pass: a fact rendered twice carries its label twice, so the pair still matches.
    const labelOf = (node) => {
      const parent = node.parentElement;
      if (!parent) return '';
      let out = '';
      for (const sib of parent.children) {
        if (sib === node || sib.contains(node) || node.contains(sib)) continue;
        const s = (sib.textContent || '').replace(/\\s+/g, ' ').trim();
        if (s) out += (out ? ' ' : '') + s;
        if (out.length > 80) return '';
      }
      return out;
    };
    if (t.length >= 4) {
      const key = rowKey(el) + '\u0000' + labelOf(el) + '\u0000' + t;
      if (!textGroups.has(key)) textGroups.set(key, []);
      // THE VALUE, WHEN THE SURFACE DECLARES ONE. A rendered amount carries its raw value in data-value,
      // so two cells that show «12.50 ج.م» can be told apart: nineteen products at the same price are the
      // table working, and two DIFFERENT amounts collapsing to one string is a formatting defect. A
      // comparison that only knows the text cannot tell those apart.
      const value = el.getAttribute('data-value') ?? el.closest('[data-value]')?.getAttribute('data-value') ?? null;
      textGroups.get(key).push({ el, value, text: t });
    }
    const role = el.getAttribute('role');
    if (role) {
      const rawName = (el.getAttribute('aria-label') || el.textContent || '').replace(/\\s+/g, ' ').trim();
      if (rawName.length >= 2) {
        const key = role + '|' + rawName;
        if (!roleGroups.has(key)) roleGroups.set(key, []);
        roleGroups.get(key).push({ el });
      }
    }
  }
  const duplicates = {
    rule: RULE,
    text: Array.from(textGroups.values()).map((members) => ({ text: members[0].text, textLength: members[0].text.length, copies: copies(members) })).filter((g) => g.copies.length > 1),
    role: Array.from(roleGroups.entries()).map(([k, members]) => { const separator = k.indexOf('|'); const role = k.slice(0, separator); const name = k.slice(separator + 1); return { role, namePrefix: name.slice(0, 80), nameLength: name.length, nameTruncated: name.length > 80, copies: copies(members) }; }).filter((g) => g.copies.length > 1),
  };
  const bidi = ${BIDI_CHECK};
  const bodyText = (document.body.innerText || '').trim();
  return JSON.stringify({
    bodyText,
    bodyTextLength: bodyText.length,
    bodyTextTruncated: false,
    duplicates,
    bidi,
    // THE INSTRUMENT STATE TRAVELS WITH THE NUMBER. Two fields, both measured in the page, both written into every
    // pack so a seat can check a target claim from the artefact instead of asking for a re-shoot:
    //   pointerRule - which pointer rule this capture ran under. The harness browser has NO pointer by default
    //                 (measured 2026-12-19: (pointer: coarse) false, (pointer: fine) false, (pointer: none) TRUE), so
    //                 a capture that does not emulate touch is measuring the no-pointer rule, not a mouse rule and
    //                 certainly not a finger. A height read against 44 in that state is a number about nothing.
    //   targets     - per control: its label, its painted rect, whether its centre was in the viewport, whether
    //                 elementFromPoint at that centre landed on it, and its height. The same hit test
    //                 check:target-size runs, written where the frame lives.
    // THE THREE FIELDS pack-schema.mjs REQUIRES AND THE PAGE DOES NOT KNOW: the source tree the bundle came
    // from, the arm's own label, and the theme the capture ran under. Injected by render.mjs.
    tree: window.__harnessTree ?? null,
    theme: document.documentElement.getAttribute('data-theme') ?? null,
    pointerRule: (() => {
      if (matchMedia('(pointer: coarse)').matches) return 'coarse';
      if (matchMedia('(pointer: fine)').matches) return 'fine';
      return 'no-pointer';
    })(),
    // TWO FIELDS, NOT ONE, BECAUSE ONE CANNOT DESCRIBE THE DEVICE THIS PRODUCT IS SOLD TO. pointerRule names
    // the PRIMARY pointer; a pharmacy till with a mouse and a touchscreen is fine by that field and still has a
    // finger on the glass. anyCoarse is the fact the floor rule turns on - the compact size applies only when
    // nothing coarse is attached - and a frame that records neither is a frame whose floor nobody can check.
    pointerFine: matchMedia('(pointer: fine)').matches,
    anyCoarse: matchMedia('(any-pointer: coarse)').matches,
    // WHAT THE COARSE FRAME PROVES, AND WHAT IT DOES NOT. The floor rule is
    // (pointer: fine) and (not (any-pointer: coarse)): compact only when NOTHING coarse is attached. A coarse-only
    // device fails that conjunction because pointer: fine is false; a HYBRID till - mouse plus touchscreen - fails
    // it because any-pointer: coarse is true. Both take the 44px branch for different halves of the same
    // condition, so the hybrid till is proved by the coarse arm plus the shape of the rule, not by emulating a
    // hybrid this browser cannot be told to be. The branch left unexercised is mouse-only at 36, which is the one
    // that matters least.
    targets: (() => {
      const SEL = 'button, a[href], input, select, textarea, [role="button"], [role="menuitem"], [role="option"], [tabindex]';
      // THE FLOOR IS 44 WHERE A FINGER IS THE INPUT AND 32 WHERE A POINTER IS, and the answer travels with
      // every control instead of being left for a reader to derive. On 20 December a reader found
      // underFloor absent from all 193 targets of a pack and read the absence as zero - the fourth
      // vanishing field of the night after dirty, viewport and liveRegions. A record that leaves the
      // verdict to arithmetic performed elsewhere is a record two readers can disagree about.
      // THE FLOOR IS THE RULE, NOT A BREAKPOINT GUESS. 44 where a finger is the pointer - a narrow
      // window, or any coarse pointer attached - and 36 where a mouse is, which is the compact floor the
      // product's own rule names. It was recorded as 32, three pixels below the rule it was measuring
      // against, so a control at 34 would have passed this field and failed the criterion.
      const floor =
        window.innerWidth < 640 ||
        matchMedia('(pointer: coarse)').matches ||
        matchMedia('(any-pointer: coarse)').matches
          ? 44
          : 36;
      const out = [];
      for (const el of document.querySelectorAll(SEL)) {
        if (el.closest('svg, script, style, [aria-hidden="true"]')) continue;
        const cs = getComputedStyle(el);
        if (cs.visibility === 'hidden' || cs.display === 'none' || cs.opacity === '0') continue;
        const b = el.getBoundingClientRect();
        if (!b.width || !b.height) continue;
        const cx = b.left + b.width / 2;
        const cy = b.top + b.height / 2;
        const inViewport = b.top >= 0 && b.left >= 0 && b.bottom <= innerHeight && b.right <= innerWidth;
        const hit = inViewport ? document.elementFromPoint(cx, cy) : null;
        out.push({
          label: accName(el).name.slice(0, 48),
          labelSource: accName(el).nameSource,
          tag: el.tagName.toLowerCase(),
          hook: Array.from(el.attributes).filter((a) => a.name.startsWith('data-')).map((a) => a.name).slice(0, 2).join(' '),
          rect: { x: Math.round(b.left), y: Math.round(b.top), w: Math.round(b.width), h: Math.round(b.height) },
          // THE ROW'S OWN BOX BESIDE THE GLYPH. A 16x16 checkbox inside a label row is one target
          // whose box is the row, and measuring only the glyph records an exemption nobody can check.
          // The admin pack added this line for the same reason; a reader should be able to see both.
          row: (() => {
            const lab = typeof el.closest === 'function' ? el.closest('label') : null;
            if (!lab) return null;
            const r = lab.getBoundingClientRect();
            return { w: Math.round(r.width), h: Math.round(r.height) };
          })(),
          inViewport,
          hitLanded: Boolean(hit && (hit === el || el.contains(hit) || hit.contains(el))),
          height: Math.round(b.height),
        });
        // THE THREE FIELDS THE GUARDS AND STORES PACKS CARRY, written onto the record after it is built so
        // the measurement itself is untouched: is this control under the floor (computed here, not left for
        // a reader), what measured it, and the row's own box for a glyph that sits inside one.
        const recorded = out[out.length - 1];
        recorded.underFloor = recorded.rect.w < floor || recorded.rect.h < floor;
        recorded.measuredBy = 'getBoundingClientRect of the control itself, both edges inside the viewport';
        recorded.labelRow = recorded.row ?? null;
        recorded.floor = floor;
        if (out.length >= 400) break;
      }
      return out;
    })(),
    url: location.href,
    capturedAt: new Date().toISOString(),
    // THE ARM'S NAME, BECAUSE TWO FRAMES OF THE SAME STATE AT TWO WIDTHS ARE ONLY DISTINGUISHABLE BY IT.
    // pack-schema.mjs requires name, width and height; a reader that rebuilds a path from state and arm
    // finds nothing if the arm is not in the record.
    viewport: {
      name: window.__harnessArm ?? null,
      width: window.innerWidth,
      height: window.innerHeight,
    },
    document: {
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
      scrollHeight: document.documentElement.scrollHeight,
      clientHeight: document.documentElement.clientHeight,
      direction: getComputedStyle(document.documentElement).direction,
      theme: document.documentElement.getAttribute('data-theme'),
    },
    // A claim in a report is not evidence; these two travel in the pack.
    payButton: (() => {
      const btn = Array.prototype.slice.call(document.querySelectorAll('button')).find((b) => /(دفع|تحصيل)/.test(b.textContent || ''));
      if (!btn) return null;
      const hasAriaLabel = !!btn.getAttribute('aria-label');
      const hasLabelledby = !!btn.getAttribute('aria-labelledby');
      const name = (btn.getAttribute('aria-label') || btn.textContent || '').replace(/\\s+/g, ' ').trim();
      return {
        name,
        nameSource: hasAriaLabel ? 'aria-label' : hasLabelledby ? 'aria-labelledby' : 'textContent',
        carriesAmount: /[0-9]/.test(name),
        disabled: btn.disabled === true,
      };
    })(),
    // The amount the bar shows, and whether anything else on the page shows it too. The second
    // running total this used to read ([data-pos-narrow-total-amount]) was removed from the product
    // in d1ac62f, and reading it here returned null forever: a pack field that cannot fail and
    // cannot tell "renamed" from "gone". It now records what is on the page, by the same containment
    // rule the capture gate uses.
    totalSurfaces: (() => {
      const bar = document.querySelector('[data-pos-bar-total-amount]');
      const barText = bar ? bar.textContent.trim() : null;
      const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
      const copies = bar && barText
        ? Array.from(document.querySelectorAll('body *')).filter(
            (el) => el !== bar && !el.contains(bar) && !bar.contains(el) && visible(el) && (el.textContent || '').trim() === barText,
          )
        : [];
      return {
        bar: bar ? { text: barText, visible: visible(bar) } : null,
        duplicates: copies.length,
    duplicateSample: copies.slice(0, 3).map((el) => {
          const className = String(el.className);
          return { tag: el.tagName.toLowerCase(), classNamePrefix: className.slice(0, 40), classNameLength: className.length, classNameTruncated: className.length > 40 };
        }),
      };
    })(),
    inCartStockBanner: (() => {
      const el = document.querySelector('[data-pos-stock-banner]');
      if (!el) return null;
      const text = (el.textContent || '').replace(/\\s+/g, ' ').trim();
      return { text, carriesVerdict: text.includes('لا يمكن إتمام البيع') };
    })(),
    liveRegions: Array.prototype.slice.call(document.querySelectorAll('[aria-live], [role="status"], [role="alert"]')).map((el) => {
      const rawText = (el.textContent || '').replace(/\\s+/g, ' ').trim();
      return {
        tag: el.tagName.toLowerCase(),
        live: el.getAttribute('aria-live'),
        role: el.getAttribute('role'),
        textPrefix: rawText.slice(0, 80),
        textLength: rawText.length,
        textTruncated: rawText.length > 80,
        visible: el.getBoundingClientRect().width > 0,
      };
    }),
    // A HIT AREA IS INVISIBLE IN A STILL. The seat was right not to charge for what it could not
    // see, and the answer is to measure it rather than argue about it: every control the page draws
    // inside the viewport, with its box, so "at least 44" is a fact about the frame.
    hitAreas: (() => {
      const floor = 44;
      const seen = [];
      const nodes = Array.prototype.slice.call(
        document.querySelectorAll('button, a[href], input, select, textarea, [role="button"], [role="menuitem"], [role="tab"]'),
      );
      nodes.forEach((el) => {
        const box = el.getBoundingClientRect();
        if (!box.width || !box.height) return;
        if (box.bottom <= 0 || box.right <= 0 || box.top >= window.innerHeight || box.left >= window.innerWidth) return;
        const cs = getComputedStyle(el);
        if (cs.visibility === 'hidden' || cs.display === 'none' || el.closest('[hidden],[aria-hidden="true"]')) return;
        const named = accName(el);
        // THE EXCEPTION TRAVELS WITH THE CONTROL. A per-state declaration of what was accepted, matched by
        // selector, so underFloor reads as measured-and-accepted rather than as a number nobody explained.
        const declared = (window.__harnessExceptions || []).filter((entry) => {
          try { return el.matches(entry.selector); } catch { return false; }
        });
        // THE ROW A GLYPH SITS IN, RECORDED BESIDE THE GLYPH. A 16x16 checkbox inside a label is one
        // target whose box is the row; a pack that records only the glyph leaves the exemption
        // unmeasured rather than cleared. Same shape the admin pack ships.
        const labelEl = typeof el.closest === 'function' ? el.closest('label') : null;
        const labelBox = labelEl ? labelEl.getBoundingClientRect() : null;
        seen.push({
          labelRow: labelBox
            ? { w: Math.round(labelBox.width), h: Math.round(labelBox.height) }
            : null,
          tag: el.tagName.toLowerCase(),
          name: named.name.slice(0, 60),
          nameLength: named.name.length,
          nameSource: named.nameSource,
          declaredException: declared.length ? declared[0].reason : null,
          path: path(el),
          w: Math.round(box.width),
          h: Math.round(box.height),
          x: Math.round(box.left),
          y: Math.round(box.top),
          // THE GLYPH INSIDE A LABEL ROW IS MEASURED BY THE ROW, AND THE ROW IS IN THE DATA. The targets
          // criterion (v1, §6) says a 16x16 input inside a 44px label row is not an under-floor target -
          // but only if the row's own box travels beside the glyph. A prose exemption is not an
          // exemption; this is the row.
          ...(() => {
            const label = el.closest('label');
            if (el.tagName === 'INPUT' && label) {
              const row = label.getBoundingClientRect();
              return {
                measuredBy: 'label-row',
                labelRow: { w: Math.round(row.width), h: Math.round(row.height) },
                underFloor: row.width < floor || row.height < floor,
              };
            }
            return { measuredBy: 'own-box' };
          })(),
          underFloor: (() => {
            const label = el.tagName === 'INPUT' ? el.closest('label') : null;
            const target = label ? label.getBoundingClientRect() : box;
            return target.width < floor || target.height < floor;
          })(),
        });
      });
      // AN EXCEPTION WITH NO MATCHING CONTROL IS A FINDING, NOT A NOTE. It means the declaration and the
      // screen have drifted apart, and the exception is now excusing nothing while reading as though it did.
      const declaredAll = window.__harnessExceptions || [];
      const unmatched = declaredAll
        .filter((entry) => !seen.some((c) => c.declaredException === entry.reason))
        .map((entry) => entry.selector);
      // AN EXCEPTION MUST NOT ABSORB A CONTROL THE LANE DID NOT MEAN. The purchases pack measures 12 controls
      // under the floor: 4 are one checkbox that a person declared, and 8 are controls nobody has identified.
      // A selector broad enough to match more than one control would quietly turn the second group into the
      // first, and the count would read as accepted. So each declaration may match exactly one control; more
      // is reported with the paths it caught.
      const overmatched = declaredAll
        .map((entry) => ({
          selector: entry.selector,
          matched: seen.filter((c) => c.declaredException === entry.reason).map((c) => c.path),
        }))
        .filter((entry) => entry.matched.length > 1);
      const retries = seen.filter((c) => c.name.indexOf('إعادة المحاولة') >= 0);
      const glyphs = seen.filter((c) => c.tag === 'input');
      const inLabel = glyphs.filter((c) => c.labelRow !== null);
      const minRow = inLabel.length ? Math.min(...inLabel.map((c) => c.labelRow.h)) : null;
      return {
        floor,
        // THE EXEMPTION IS PER ARM AND IT IS IN THE DATA. The criterion's floor is a finger floor at 390
        // and 768; 1024 and 1440 render a hover-capable pointer and are recorded but exempt. Stating it
        // here means a reader can check the claim from the artefact instead of trusting the prose.
        floorApplies: window.innerWidth <= 768,
        floorBasis:
          window.innerWidth <= 768
            ? 'finger width: the 44px floor applies'
            : 'hover-capable pointer at 1024 and 1440: recorded, exempt from the floor (targets v1 §2)',
        labelRowMeasured:
          glyphs.length === 0
            ? 'no input glyphs on this frame'
            : inLabel.length +
              ' of ' +
              glyphs.length +
              ' glyphs sit inside a label; min row height ' +
              (minRow === null ? 'n/a' : minRow),
        count: seen.length,
        underFloor: seen.filter((c) => c.underFloor).length,
        accepted: seen.filter((c) => c.declaredException).length,
        declared: declaredAll.length,
        unmatchedExceptions: unmatched,
        overmatchedExceptions: overmatched,
        retries,
        controls: seen,
      };
    })(),
    // WHAT THE PAGE SAID WHILE IT WAS BEING CAPTURED. A caught error that reaches the console and not
    // the pack is a failure the next reader has to reproduce; this is the same text in the artifact.
    consoleLog: (() => {
      let kept = window.__consoleLog || [];
      try {
        const stored = JSON.parse(sessionStorage.getItem('__consoleLog') || 'null');
        if (Array.isArray(stored) && stored.length > kept.length) kept = stored;
      } catch {}
      return kept.slice(-40);
    })(),
    // THE OTHER AXIS, BECAUSE A ROW CUT AT THE EDGE IS HORIZONTAL. scrollBoxes reads overflow-y and
    // clippedText reads hidden/clip, so an overflow-x-auto wrapper that hides the START of an RTL
    // row is invisible to both - which is how a 1024 cart row showed its tail for as long as that width
    // was never shot. This records, for every element whose computed overflow-x is auto or scroll, its
    // scrollWidth against its clientWidth, and names the widest descendant so the culprit is a path
    // rather than a hypothesis.
    scrollBoxesX: (() => {
      const boxes = [];
      const all = document.querySelectorAll('body *');
      for (let i = 0; i < all.length; i += 1) {
        const el = all[i];
        const cs = getComputedStyle(el);
        if (cs.overflowX !== 'auto' && cs.overflowX !== 'scroll') continue;
        let widest = null;
        let widestW = 0;
        for (const child of el.querySelectorAll('*')) {
          const w = child.scrollWidth || 0;
          if (w > widestW) {
            widestW = w;
            widest = path(child);
          }
        }
        boxes.push({
          path: path(el),
          clientWidth: el.clientWidth,
          scrollWidth: el.scrollWidth,
          overflows: el.scrollWidth > el.clientWidth + 1,
          scrollLeft: el.scrollLeft,
          widestChild: widest,
          widestWidth: widestW,
        });
      }
      return { count: boxes.length, elements: boxes };
    })(),
    // A SCROLLER THAT DOES NOT SCROLL, NAMED BEFORE ANYBODY GUESSES. Three attempts at bounding the
    // POS cart failed, and the last one failed because the fade reported no cues - the box was not
    // overflowing, so something else was clipping a cart line. That number existed and nobody had
    // asked for it: this records, for every element that declares overflow-y auto or scroll, its own
    // client and scroll height and its PARENT's, so "is this the scroller" is a fact in the pack
    // rather than a hypothesis in a diff.
    scrollBoxes: (() => {
      const boxes = [];
      const all = document.querySelectorAll('body *');
      for (let i = 0; i < all.length; i += 1) {
        const el = all[i];
        const cs = getComputedStyle(el);
        if (cs.overflowY !== 'auto' && cs.overflowY !== 'scroll') continue;
        const parent = el.parentElement;
        const pcs = parent ? getComputedStyle(parent) : null;
        boxes.push({
          path: path(el),
          clientHeight: el.clientHeight,
          scrollHeight: el.scrollHeight,
          overflows: el.scrollHeight > el.clientHeight + 1,
          overflowY: cs.overflowY,
          parent: parent && pcs
            ? {
                path: path(parent),
                clientHeight: parent.clientHeight,
                scrollHeight: parent.scrollHeight,
                overflowY: pcs.overflowY,
                display: pcs.display,
                height: pcs.height,
                minHeight: pcs.minHeight,
                flex: pcs.flex,
              }
            : null,
        });
      }
      return { count: boxes.length, elements: boxes };
    })(),
    // A CLIPPED LABEL IS AN ELEMENT, NOT A NUMBER. The manifest and the probe disagreed about the
    // same frames - 0 against 1 on four - and a count cannot settle that, because a count has no
    // subject. This names every element whose own box is narrower or shorter than its own text, and
    // prints both numbers beside it.
    clippedText: (() => {
      const clipped = [];
      // A SCREEN-READER LABEL IS CLIPPED ON PURPOSE: width 1px, height 1px, overflow hidden.
      // The first run of this instrument reported «كل القوائم» and «الإجمالي: 0.00 ج.م» as clipped
      // labels on every frame at 390, and both were sr-only text with a 1px box. A filter that
      // drops rows silently is a filter that can hide the answer, so the excluded rows are counted
      // and named here rather than thrown away.
      const srOnly = [];
      const all = document.querySelectorAll('body *');
      for (let i = 0; i < all.length; i += 1) {
        const el = all[i];
        const cs = getComputedStyle(el);
        const box0 = el.getBoundingClientRect();
        const own0 = (el.textContent || '').replace(/\\s+/g, ' ').trim();
        if (own0 && box0.width <= 1 && box0.height <= 1) {
          srOnly.push({ text: own0.slice(0, 40), w: Math.round(box0.width), h: Math.round(box0.height), path: path(el) });
          continue;
        }
        const hidesX = cs.overflowX === 'hidden' || cs.overflowX === 'clip';
        const hidesY = cs.overflowY === 'hidden' || cs.overflowY === 'clip';
        if (!hidesX && !hidesY) continue;
        const own = (el.textContent || '').replace(/\\s+/g, ' ').trim();
        if (!own) continue;
        const dx = el.scrollWidth - el.clientWidth;
        const dy = el.scrollHeight - el.clientHeight;
        const x = hidesX && dx > 1;
        const y = hidesY && dy > 1;
        if (!x && !y) continue;
        const lineHeight = parseFloat(cs.lineHeight) || 0;
        const boxHeight = el.getBoundingClientRect().height;
        clipped.push({
          path: path(el),
          tag: el.tagName.toLowerCase(),
          text: own.slice(0, 60),
          textLength: own.length,
          textTruncated: own.length > 60,
          axis: x && y ? 'both' : x ? 'x' : 'y',
          scrollWidth: el.scrollWidth,
          clientWidth: el.clientWidth,
          dx,
          scrollHeight: el.scrollHeight,
          clientHeight: el.clientHeight,
          dy,
          textOverflow: cs.textOverflow,
          whiteSpace: cs.whiteSpace,
          fontSize: cs.fontSize,
          lines: lineHeight ? Math.round(boxHeight / lineHeight) : null,
        });
      }
      return {
        count: clipped.length,
        elements: clipped,
        excluded: {
          rule: 'a box of 1px or less in both directions is screen-reader text, clipped on purpose',
          count: srOnly.length,
          sample: srOnly.slice(0, 5),
        },
      };
    })(),
    // AN EQUATION ENDS IN THE NUMBER IT PROVES. The 390 cart row prints the line total and, under
    // it, «2 × 30.00 = 60.00 ج.م». The last term is the same string as the total above it, so a
    // duplicate scan that cannot tell an equation from a second rendering reports every cart line
    // at 390 as a duplicate of itself - three states failed on exactly that tonight. The rows this
    // excused travel in the pack with the equation they were read from.
    equationEchoes: (() => {
      const out = [];
      Array.prototype.slice.call(document.querySelectorAll('[data-pos-line-arithmetic]')).forEach((p) => {
        const row = p.closest('[data-pos-line]');
        const totalEl = row ? row.querySelector('[data-pos-line-total]') : null;
        if (!totalEl) return;
        // THE SEPARATOR IS A NO-BREAK SPACE and the arithmetic run had already been normalised,
        // so a plain indexOf compared «12.00\u00a0ج.م» against «12.00 ج.م» and found nothing - the
        // rule was right and read the wrong string. Both sides are normalised the same way now.
        const norm = (v) => (v || '').replace(/\\s+/g, ' ').trim();
        const total = norm(totalEl.textContent);
        const line = norm(p.textContent);
        if (total && line.indexOf(total) >= 0) out.push({ text: totalEl.textContent.trim(), arithmetic: line.slice(0, 90) });
      });
      return out;
    })(),
    elementCount: elements.length,
    elements,
    focusOrder: focusable,
    animations,
  });
})()`;
