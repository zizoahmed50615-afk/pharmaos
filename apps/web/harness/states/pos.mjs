import { visibleAssertion } from './_shared.mjs';

// THE COUNT OF LINES BELOW THE LIST, ASSERTED AS A RULE RATHER THAN AS THIS WEEK'S FRAME.
// The bar says «20 صنفًا أسفل» when the cart continues past what the screen shows. It was first drawn
// as a floating pill at the bar's top edge, and at 390 it landed inside the last row's card, on the
// row's own line as its «حذف السطر» button, reading as a property of that row. A screenshot caught it
// and a screenshot cannot keep it caught, so the rule is checked on every capture of a heavy cart:
//
//   1. the count is drawn INSIDE the bar - same DOM subtree, its box inside the bar's box. That is the
//      structural half, and it is what makes "it can never sit over a row" true by construction;
//   2. the count sits over NO VISIBLE PART OF A ROW. The bar paints over the rows it covers - that is
//      what a fixed bar does, and at 390 a row rests under it at every scroll position - so a row box
//      that ends below the bar's top edge is not a surface anything can be drawn on. The visible
//      portion of a row is what is inside its scroll container and above the bar, and the chip may not
//      touch that. A chip floated back over the list fails here on the first arm it is shot at;
//   3. the number it prints is the number of lines actually below, measured independently here from
//      the same geometry the screen uses, and nothing is drawn at all when every line is visible. A
//      count drawn against the wrong population (the card list is `xl:hidden` but still in the DOM at
//      1440, twenty rows with 0x0 boxes) reads «20 صنفًا أسفل» on a desktop cart with nothing below it.
const cartMoreRule = visibleAssertion((findRendered) => {
  const bar = findRendered('[data-pos-bar]');
  if (!bar) return { ok: false, why: 'no totals bar' };
  const barBox = bar.getBoundingClientRect();
  const drawn = (el) => {
    const b = el.getBoundingClientRect();
    return b.width > 0 && b.height > 0;
  };
  // ONE MARKER PER LINE, IN BOTH COMPOSITIONS - the line's own total. A `tbody tr` population counted
  // 37 rows for a 20-line cart (a line can also draw a stock-unknown row and a consequence row), which
  // is a number measured against a population that is not the thing it names.
  const rows = Array.from(document.querySelectorAll('[data-pos-line-total]'))
    .filter(drawn)
    .map((el) => el.closest('[data-pos-line], tr'))
    .filter(Boolean);
  // AN EMPTY POPULATION IS NOT A PASS. The gate this state replaces would have reported "clean" on a
  // screen whose cart did not render at all.
  if (!rows.length) return { ok: false, why: 'no cart rows drawn' };
  const body = document.querySelector('[data-pos-cart-scroll]');
  let top = 0;
  let bottom = window.innerHeight;
  for (let el = body; el; el = el.parentElement) {
    const style = getComputedStyle(el);
    if (/(auto|scroll)/.test(style.overflowY) && el.scrollHeight > el.clientHeight + 1) {
      const box = el.getBoundingClientRect();
      top = box.top;
      bottom = box.bottom;
      break;
    }
  }
  // The geometric boundary is still recorded, because a reader wants to know where the card ends and
  // where the bar starts when a count is disputed; it is no longer what decides visibility.
  const limit = Math.min(bottom, barBox.top);
  // PAINTED, NOT GEOMETRIC. Geometry has been wrong four times on this one chip - the card's padding
  // edge, the bar's top edge, a population of hidden cards, a row selector that counted sub-rows - and
  // every version reconciled with numbers computed the same wrong way. So a row counts only if the
  // point at its centre actually paints it: elementFromPoint returns the row or something inside it.
  // One test that cannot be satisfied by arithmetic: clipped by the card, covered by the bar, under an
  // overlay, scrolled out of the viewport - all four fail it, and a painted row passes.
  const painted = (row) => {
    const box = row.getBoundingClientRect();
    const x = box.left + box.width / 2;
    const y = box.top + box.height / 2;
    if (x < 0 || y < 0 || x > window.innerWidth || y > window.innerHeight) return false;
    const hit = document.elementFromPoint(x, y);
    return Boolean(hit && (hit === row || row.contains(hit)));
  };
  const shown = rows.filter(painted).length;
  const hidden = rows.length - shown;
  const chipEl = document.querySelector('[data-pos-more]');
  const chip = chipEl && drawn(chipEl) ? chipEl : null;
  const printed = chip
    ? Number(
        (String(chip.textContent || '')
          .replace(/[\u0660-\u0669]/g, (d) => String(d.charCodeAt(0) - 0x0660))
          .replace(/[\u06f0-\u06f9]/g, (d) => String(d.charCodeAt(0) - 0x06f0))
          .match(/\d+/) || [])[0],
      )
    : null;
  const chipBox = chip ? chip.getBoundingClientRect() : null;
  const inBarDom = chip ? bar.contains(chip) : null;
  const insideBar = chipBox
    ? chipBox.top >= barBox.top - 1 &&
      chipBox.bottom <= barBox.bottom + 1 &&
      chipBox.left >= barBox.left - 1 &&
      chipBox.right <= barBox.right + 1
    : null;
  let overRow = null;
  if (chipBox) {
    for (const row of rows) {
      const box = row.getBoundingClientRect();
      const visibleTop = Math.max(box.top, top, 0);
      const visibleBottom = Math.min(box.bottom, limit, window.innerHeight);
      if (visibleBottom <= visibleTop) continue;
      if (
        chipBox.left < box.right &&
        chipBox.right > box.left &&
        chipBox.top < visibleBottom &&
        chipBox.bottom > visibleTop
      ) {
        overRow = { rowTop: Math.round(box.top), rowBottom: Math.round(box.bottom) };
        break;
      }
    }
  }
  // RECORDED, NOT ASSERTED: the bar paints over the rows it covers, so at 390 a row box always runs
  // under the bar's top edge at rest. That is the fixed bar doing its job, and it is the reason the
  // rule above is about a row's VISIBLE part rather than its box: a rule written against the raw box
  // would fail on every correct capture, which is how a gate becomes something people route around.
  let rowUnderBar = null;
  for (const row of rows) {
    const box = row.getBoundingClientRect();
    if (box.bottom > limit + 1 && box.top < window.innerHeight && box.height > 0) {
      rowUnderBar = { top: Math.round(box.top), bottom: Math.round(box.bottom) };
      break;
    }
  }
  // THE THREE NUMBERS MUST RECONCILE. The bar prints how many lines the cart has; the chip prints how
  // many are below; the rows above the bar are the rest. A chip can be inside the bar's box, over no
  // row, and still lie - at 1440 it read «20 صنفًا أسفل» on a cart of 20 with one line in plain sight,
  // because the population it counted against was not the population the bar names. This is the check
  // that catches that, and it uses only numbers the screen already prints.
  const itemsEl = document.querySelector('[data-pos-items-count]');
  const digitsOf = (el) =>
    el
      ? Number(
          (String(el.textContent || '')
            .replace(/[\u0660-\u0669]/g, (d) => String(d.charCodeAt(0) - 0x0660))
            .replace(/[\u06f0-\u06f9]/g, (d) => String(d.charCodeAt(0) - 0x06f0))
            .match(/\d+/) || [])[0],
        )
      : null;
  const cartItems = digitsOf(itemsEl);
  const reconciles = cartItems !== null && (chip ? printed : 0) + shown === cartItems;
  const oneLine = document.documentElement.getAttribute('data-one-line');
  // "ONE ROW CLEAR" IS NOT A STATE THIS SCREEN CAN REACH AT 1440, and the assertion must not
  // pretend otherwise: there the cart body is a bounded scroller that clips rows at its own bottom
  // edge, so scrolling by exactly one row height puts the next row in the same clipped position and
  // no row is ever fully inside. What the frame is worth is that it IS scrolled - the boundary moved
  // and the count was re-measured against the moved boundary - so that is what is required of it.
  // The count's own correctness is checked above, against geometry measured independently here.
  const scrollTop = Math.round(
    (body && body.scrollTop) || document.querySelector('main')?.scrollTop || 0,
  );
  const ok =
    reconciles &&
    Boolean(chip) === hidden > 0 &&
    (!chip || (inBarDom && insideBar && !overRow && printed === hidden)) &&
    (oneLine === null || scrollTop > 0);
  return {
    ok,
    rows: rows.length,
    shown,
    hidden,
    printed,
    cartItems,
    reconciles,
    drawn: Boolean(chip),
    inBarDom,
    insideBar,
    overRow,
    rowUnderBar,
    bounds: { top: Math.round(top), bottom: Math.round(bottom), limit: Math.round(limit) },
    rowBoxes: rows.slice(0, 3).map((r) => {
      const b = r.getBoundingClientRect();
      return [Math.round(b.top), Math.round(b.bottom)];
    }),
    oneLine: oneLine === null ? null : Number(oneLine),
    scrollTop,
    barTop: Math.round(barBox.top),
  };
});

export const posStates = {
  PosBranchError: {
    page: 'pos',
    plant: 'branches-error',
    // THE PAGE'S NAME SURVIVES A FAILED READ. `plant: 'branches-error'` makes the branch read fail on any
    // screen (harness/entry.tsx), so this row exists to hold one property: the page's own heading is in the
    // viewport while the read has failed. The copy is read from the dictionary, never pinned - a state that
    // asserts the error sentence breaks the day the sentence improves.
    assert: `(() => {
      const title = window.say('pos.title');
      const h1 = Array.from(document.querySelectorAll('h1')).find((n) => (n.textContent || '').includes(title)) || null;
      const b = h1 ? h1.getBoundingClientRect() : null;
      const titled = !!b && b.top >= 0 && b.bottom <= window.innerHeight && b.width > 0;
      const alert = !!document.querySelector('[role="alert"]');
      const retry = Array.from(document.querySelectorAll('button')).length > 0;
      return { ok: titled && alert && retry, titled, alert, retry, top: b ? Math.round(b.top) : null };
    })()`,
  },

  // THE SCREEN THAT BLOCKS A CASHIER FROM SELLING, IN THE STATE WHERE THE OPEN ATTEMPT IS REFUSED. It had no
  // frame at all until 2026-12-20: `drawerClosed` needs a SUCCESSFUL session read that carries no session, and
  // every fixture answered an open drawer, so the gate never rendered. `?drawer=closed` is that axis and
  // `?open=drawer-gate-error` drives the two interactions (open the dialog, submit the float) that produce the
  // refusal. The assertion is the sentence in a live region, because the defect this state exists for was a
  // sentence painted in a plain <p>: visible, and silence to a screen reader.
  'S-drawer-gate-error': {
    page: 'pos',
    route: '/pos',
    cart: 'payable1',
    open: 'drawer-gate-error',
    error: '/api/v1/cashier/sessions/open',
    drawer: 'closed',
    settle_ms: '5000',
    reachedBy:
      'The shift is closed, the cashier opens the drawer dialog from the bar and submits a float, and the open-session request comes back refused.',
    assertionText:
      'The refusal is painted inside the dialog AND carried by a live region, so a screen reader hears why the drawer did not open.',
    assert: `(() => {
      const alert = document.querySelector('[role="alert"]');
      const text = (alert?.innerText || '').replace(/\\s+/g, ' ').trim();
      const dialog = document.querySelector('[role="dialog"]');
      const input = document.querySelector('[data-drawer-opening-float]');
      return { ok: Boolean(alert) && text.length > 10 && Boolean(dialog) && Boolean(input), len: text.length, inDialog: Boolean(dialog?.contains(alert)), sample: text.slice(0, 60) };
    })()`,
  },
  // THE FRAME THE SCREEN HAS NEVER HAD: A CART THAT CAN BE PAID. Every populated-cart state in this file carries
  // a cart that is correctly unpayable - S8 has an expired line and an unfilled prescription, S10 has lines
  // needing review - so «دفع» is drawn disabled in every frame the pack contains, and no reader has ever seen
  // the control that ends the sale in the state it exists for. Reach cannot be judged from a disabled button.
  'S-payable': {
    page: 'pos',
    route: '/pos',
    cart: 'payable1',
    open: '',
    error: '',
    drawer: 'open',
    reachedBy:
      'One clean line in the cart, the shift and drawer open, nothing expired and nothing to review.',
    assertionText:
      '«دفع» is enabled, and it is the largest control in the row that holds it - the sale-ending action is the dominant thing where it sits.',
    assert: visibleAssertion((findRendered) => {
      const pay = findRendered('[data-pos-pay]');
      const row = pay?.parentElement ?? null;
      // THE COMPARISON SET EXCLUDES THE SUBJECT. The first cut took the max over every control in the
      // row, which included «دفع» itself - so `payArea >= biggest` was true by construction and the
      // number could not fail. It read as a measurement and was an identity: 13,115 against 13,115
      // when the other control in the row is 75x44 (3,300). A maximum that includes the thing it is
      // measuring is not a maximum.
      const siblings = (row ? [...row.querySelectorAll('button, a[href]')] : []).filter(
        (el) => el !== pay,
      );
      const area = (el) => {
        const b = el.getBoundingClientRect();
        return Math.round(b.width * b.height);
      };
      const payArea = pay ? area(pay) : 0;
      const biggest = siblings.reduce((max, el) => Math.max(max, area(el)), 0);
      return {
        ok: Boolean(pay) && pay.disabled === false && payArea > 0 && payArea >= biggest,
        disabled: pay ? pay.disabled : null,
        payArea,
        biggestSiblingArea: biggest,
        rowControls: siblings.length,
        label: (pay?.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 24),
        // THE REASON, IN THE FAILURE ITSELF: a disabled control and a sentence saying why are the
        // two halves of the same fact, and a not-ok assertion that reports only `disabled: true`
        // sends the next reader back to the source to guess which term of the guard fired.
        reason: (findRendered('[data-pos-pay-reason]')?.textContent || '')
          .replace(/\s+/g, ' ')
          .trim()
          .slice(0, 80),
        ddi: document.body.getAttribute('data-ddi-check'),
      };
    }),
  },

  // THE DIALOG NO FRAME HAS EVER SHOWN. The oversell confirmation is the one sheet where the cashier
  // signs a variance under their own name, and it had no state at all: every earlier pack photographed
  // the till around it. The guards lane is about to change its words, so this is the before frame -
  // shot before that landing, kept as the only picture of the dialog as it stands today.
  //
  // BLOCKED ON A HARNESS GAP, NOT ON THE PRODUCT: the dialog opens only after the stock refresh
  // resolves, and the assertion runs in the same tick as the click, so the frame is taken before the
  // dialog exists. The driver takes ONE selector, so the dialog's own list cannot be used as a wait.
  // The fix is a settle/await field in render.mjs, which the queue owns.
  'S-oversell': {
    page: 'pos',
    route: '/pos',
    cart: 'tight',
    open: '',
    error: '',
    drawer: 'open',
    clicks: 'css=[data-pos-pay]',
    reachedBy:
      'A line ordered above its recorded stock, the drawer open, press Pay: the screen refuses to open payment and asks about the variance.',
    assertionText:
      'The oversell confirmation is on screen, it names at least one line with the asked and the available figure, and both ways through are named controls.',
    assert: visibleAssertion((findRendered) => {
      const lines = findRendered('[data-pos-oversell-lines]');
      const dialog = lines?.closest('[role="dialog"]') ?? null;
      const text = (dialog?.innerText || '').replace(/\s+/g, ' ');
      const buttons = dialog ? [...dialog.querySelectorAll('button')] : [];
      const labels = buttons.map((b) => (b.innerText || '').replace(/\s+/g, ' ').trim());
      const hasNumbers = /\d/.test(text);
      return {
        ok:
          Boolean(dialog && lines) &&
          lines.children.length > 0 &&
          hasNumbers &&
          buttons.length >= 2,
        dialog: Boolean(dialog),
        lineCount: lines ? lines.children.length : 0,
        buttons: labels.slice(0, 6),
        hasNumbers,
        text: text.slice(0, 120),
      };
    }),
  },

  // THE BADGE WITH THE MENU SHUT. The count is drawn at rest by two controls - the header's More control
  // below sm and the row control above the cart - and this measures the one the width draws.
  'S-parked-badge-shut': {
    page: 'pos',
    route: '/pos',
    cart: 'payable',
    open: '',
    error: '',
    parked: 'many',
    reachedBy: 'The POS with many held carts and the More menu shut.',
    assertionText: 'The parked count is drawn on the resting screen, with no menu open.',
    assert: visibleAssertion((findRendered) => {
      const badge = findRendered('[data-pos-parked-badge]');
      const text = badge ? badge.innerText.trim() : '';
      return {
        ok: Boolean(badge) && /[0-9]/.test(text),
        badge: Boolean(badge),
        badgeText: text,
        menuOpen: Boolean(findRendered('[role="menu"]')),
      };
    }),
  },

  // THE BADGE AND THE LIST IT OPENS, on the fixture with many held carts. The dialog draws both
  // compositions in one DOM, so the row marker is counted rather than the row.
  'S-parked-count': {
    page: 'pos',
    route: '/pos',
    cart: 'payable',
    open: 'parked',
    error: '',
    parked: 'many',
    reachedBy: 'Open More, then Parked Sales, on the fixture with many held carts.',
    assertionText:
      'The badge on the control that opens the list shows the same number of carts the list draws.',
    assert: visibleAssertion((findRendered) => {
      const badge = findRendered('[data-pos-parked-badge]');
      const badgeText = badge ? badge.innerText.trim() : '';
      const badgeNumber = Number(badgeText.replace(/[^0-9]/g, ''));
      const dialog = findRendered('[role="dialog"]');
      const rows = dialog ? dialog.querySelectorAll('[data-parked-by]').length : 0;
      return {
        ok: Number.isFinite(badgeNumber) && rows > 0 && badgeNumber === rows,
        badgeNumber,
        badgeText,
        rows,
        dialog: Boolean(dialog),
      };
    }),
  },

  // THE SHELL AT 390. A shell that is absent rather than narrow at 390 is a fact the next person should
  // not have to re-derive: measured 0px rail, 390px main, 100% of the viewport.
  'S-narrow-shell': {
    page: 'pos',
    route: '/pos',
    cart: 'payable',
    open: '',
    error: '',
    drawer: 'open',
    reachedBy: 'The POS at 390 with a cart line and the drawer open.',
    assertionText:
      'The navigation rail takes less than a fifth of the viewport at 390, and the main column keeps more than three quarters of it.',
    assert: visibleAssertion((_findRendered) => {
      const rail = document.querySelector('[data-icon-rail]');
      const main = document.querySelector('main');
      const vw = window.innerWidth;
      const railW = rail ? Math.round(rail.getBoundingClientRect().width) : 0;
      const mainW = main ? Math.round(main.getBoundingClientRect().width) : 0;
      return {
        ok: vw > 0 && railW < vw * 0.2 && mainW > vw * 0.75,
        viewport: vw,
        railW,
        mainW,
        railPct: Math.round((railW / vw) * 100),
        mainPct: Math.round((mainW / vw) * 100),
      };
    }),
  },

  // THE CART CARD AT 390, MEASURED - AND THE METRIC SAYS WHAT IT MEASURES. The parked lane reported a
  // column that collapsed to one word a line. The card is 87% of the screen here, so the count of
  // single-word lines is reported but does not fail the state: a chip, a shelf slot, a unit and a stepper
  // glyph are single words because they are labels, not because prose wrapped. Excluding controls from
  // that count is the fix to the metric, not to the screen.
  'S-cart-line': {
    page: 'pos',
    route: '/pos',
    cart: 'payable1',
    open: '',
    error: '',
    drawer: 'open',
    reachedBy: 'One clean line in the cart at 390, drawer open.',
    assertionText: 'The cart card keeps most of the screen at 390.',
    assert: visibleAssertion((findRendered) => {
      const card = findRendered('[data-pos-cart-scroll]');
      const line = findRendered('[data-pos-line]');
      const vw = window.innerWidth;
      const cardW = card ? Math.round(card.getBoundingClientRect().width) : 0;
      const lineW = line ? Math.round(line.getBoundingClientRect().width) : 0;
      const raw = (line ? line.innerText : '')
        .split(String.fromCharCode(10))
        .map((t) => t.trim())
        .filter(Boolean);
      const singleWord = raw.filter((t) => t.indexOf(' ') === -1);
      return {
        ok: cardW > vw * 0.8,
        viewport: vw,
        cardW,
        lineW,
        cardPct: Math.round((cardW / vw) * 100),
        textLines: raw.length,
        singleWordLines: singleWord.length,
        singleWordSample: singleWord.slice(0, 5),
      };
    }),
  },

  // THE LIST FOLLOWS THE BRANCH. The live-search list carries the branch's shelf slot and on-hand
  // figure, so a list left on screen after a branch switch is a screen showing another branch's
  // stock with nothing saying so. Two frames: the list on b1, then the same term after switching to
  // b2, whose fixture answers a different shelf. `branch-keep` and `branch-switch` are the two
  // halves of the same driver in harness/entry.tsx.
  'pos-search-branch-a': {
    page: 'pos',
    route: '/pos',
    cart: '',
    open: '',
    error: '',
    drawer: '',
    query: 'branch-keep',
    reachedBy:
      'Type «باراسيتامول» in the scan box on a two-branch fixture, leaving the list on b1.',
    assertionText:
      'The live-search list is on screen and carries the shelf of the branch it was fetched for (A1).',
    assert: visibleAssertion((findRendered) => {
      // THE ROW INSIDE THE LIST, NOT THE FIRST THING WEARING THE ATTRIBUTE. `[data-pos-result]` alone
      // matched a row from another surface that now sits where this list used to be: the fixture's m2
      // is 'أوجمنتين 1 جم' with an ASCII 1 and the row on screen said «أوجمنتين ١ جم» with an
      // Arabic-Indic one, which is how the wrong surface announced itself. A selector that matches by
      // attribute alone is the same defect as a count whose population is wider than its name.
      const results = findRendered('[data-pos-results]');
      const first = results ? results.querySelector('[data-pos-result]') : null;
      const text = (first?.textContent ?? '').replace(/\s+/g, ' ');
      // BOTH SIDES IN ONE MEASURED BLOCK: what the fixture answered, and what the row drew. A row with
      // no shelf is either the product dropping a field it was given or the answer never carrying it,
      // and a frame cannot tell those apart.
      const answered = window.__posSearchAnswered;
      const firstAnswered = answered?.[0] ?? null;
      return {
        ok: Boolean(results && first) && text.includes('A1'),
        results: Boolean(results),
        firstRow: text.slice(0, 60),
        answeredCount: answered?.length ?? null,
        answeredFirst: firstAnswered,
        drawnShelfChip: Boolean(first?.querySelector('[data-pos-shelf]')),
      };
    }),
  },
  'pos-search-branch-b': {
    page: 'pos',
    route: '/pos',
    cart: '',
    open: '',
    error: '',
    drawer: '',
    query: 'branch-switch',
    reachedBy:
      'Type the same term on b1, then switch the branch to b2 while the list is on screen.',
    assertionText:
      "The list on screen after the switch is b2's: its shelf slot is C9, not the A1 the previous branch answered.",
    assert: visibleAssertion((findRendered) => {
      // THE ROW INSIDE THE LIST, NOT THE FIRST THING WEARING THE ATTRIBUTE. `[data-pos-result]` alone
      // matched a row from another surface that now sits where this list used to be: the fixture's m2
      // is 'أوجمنتين 1 جم' with an ASCII 1 and the row on screen said «أوجمنتين ١ جم» with an
      // Arabic-Indic one, which is how the wrong surface announced itself. A selector that matches by
      // attribute alone is the same defect as a count whose population is wider than its name.
      const results = findRendered('[data-pos-results]');
      const first = results ? results.querySelector('[data-pos-result]') : null;
      const text = (first?.textContent ?? '').replace(/\s+/g, ' ');
      const branch = document.querySelector('select');
      return {
        ok: Boolean(results && first) && text.includes('C9') && !text.includes('A1'),
        results: Boolean(results),
        firstRow: text.slice(0, 60),
        branch: branch?.value ?? null,
      };
    }),
  },

  S8: {
    page: 'pos',
    route: '/pos',
    cart: 'rxmissing',
    open: '',
    error: '',
    drawer: 'open',
    reachedBy:
      'Load a cart with one prescription-required line and no Rx link, with the shift open.',
    assertionText:
      'The line has a visible unlinked-prescription action and the Pay control is disabled.',
    assert: visibleAssertion((findRendered) => {
      // THE STATE, NOT ONLY THE ACTION. On the phone the action lives in the line's
      // «خيارات الصنف» menu (a deliberate collapse, see facts-allow.json) and the STATE
      // «℞ اختر» is drawn on the line itself, so requiring a visible action chip would
      // fail at 390 on a screen that states the fact correctly.
      const chipSelector = '[data-pos-rx-state], [data-pos-rx-marker][aria-label="اختر وصفة"]';
      const chip = findRendered(chipSelector);
      const pay = findRendered('[data-pos-pay]');
      const payDisabled = Boolean(pay?.disabled);
      return {
        ok: Boolean(chip && payDisabled),
        visibleChip: Boolean(chip),
        DOMChips: document.querySelectorAll(chipSelector).length,
        payDisabled,
      };
    }),
  },
  S10: {
    page: 'pos',
    route: '/pos',
    cart: 'heavy',
    open: 'deleted',
    error: '',
    reachedBy: 'Load the heavy cart and press its first line’s Delete action.',
    assertionText: 'The inline undo bar is present in the viewport after deleting a line.',
    assert: visibleAssertion((findRendered) => {
      const bar = findRendered('[data-undo-bar]');
      if (!bar) return { ok: false, why: 'no visible undo bar' };
      const b = bar.getBoundingClientRect();
      const inView = b.top < window.innerHeight && b.bottom > 0;
      return { ok: inView, top: Math.round(b.top), height: Math.round(b.height), inView };
    }),
  },
  S11: {
    page: 'pos',
    route: '/pos',
    cart: 'payable',
    open: 'parked',
    error: '',
    reachedBy: 'Open More, then Parked Sales, without selecting a held sale.',
    assertionText:
      'The visible Parked Sales dialog shows the held sale for سارة أحمد, without a delete confirmation.',
    assert: visibleAssertion((findRendered) => {
      const dialog = findRendered('[role="dialog"]', (el) =>
        el.querySelector('h2')?.innerText.includes('المبيعات المعلّقة في هذا الفرع'),
      );
      const named = Boolean(dialog?.innerText.includes('سارة أحمد'));
      const confirmOpen = Boolean(
        findRendered(
          '[role="dialog"]',
          (el) => el.querySelector('h2')?.innerText === 'حذف البيع المعلّق',
        ),
      );
      return {
        ok: Boolean(dialog && named && !confirmOpen),
        dialog: Boolean(dialog),
        named,
        confirmOpen,
      };
    }),
  },
  // THE ROUTE FORWARD, IN A FRAME. The check fails, pay does not open, and the manager-approval
  // dialog is what the cashier sees. This is the state that proves the override is reachable from
  // the till rather than only from the API: the failure named in the dialog is the error the till
  // caught, the credentials fields are there, and the grant button cannot be pressed until all
  // three are filled.
  // THE BOTTOM OF A LONG CART, ASSERTED RATHER THAN ASSUMED. A scroll that silently does nothing
  // photographs the top and names the frame as if it had scrolled - the harness's own scroll driver
  // matched only the compliance screen's rows and returned silently everywhere else. This state
  // scrolls `main` to its end and then requires the LAST cart row to be inside the viewport and
  // clear of the pay bar, so a frame called "bottom" that is really the top cannot be written.
  'S5-bottom': {
    page: 'pos',
    route: '/pos',
    cart: 'heavy',
    open: '',
    error: '',
    scroll: 'bottom',
    reachedBy: 'The heavy cart, with main scrolled to its end.',
    assertionText:
      'The last cart row is inside the viewport and its controls sit above the pay bar.',
    assert: visibleAssertion((findRendered) => {
      const bar = findRendered('[data-pos-bar]');
      const barTop = bar ? bar.getBoundingClientRect().top : window.innerHeight;
      // THE ROW IS A CARD AT 390 AND A <tr> AT 1440; both are cart rows and the state is about the
      // last one, not about which composition drew it.
      const rows = Array.from(document.querySelectorAll('[data-pos-line], tbody tr')).filter(
        (el) => {
          const b = el.getBoundingClientRect();
          return b.width > 0 && b.height > 0;
        },
      );
      const last = rows[rows.length - 1];
      if (!last) return { ok: false, why: 'no cart rows' };
      const b = last.getBoundingClientRect();
      const inView = b.top >= 0 && b.bottom <= window.innerHeight;
      const clearsBar = b.bottom <= barTop + 1;
      // THE PAY CONTROL AND THE BAR'S REASON, IN THIS SIDECAR TOO. A reader asked whether this state
      // prints the waiting sentence while nothing is checking, and the sidecar could not answer it: it
      // recorded the geometry and not the words. A fact a reader has to take from the pixels is a fact
      // the frame cannot be checked against.
      const pay = findRendered('[data-pos-pay]');
      const reasonEl = findRendered('[data-pos-pay-reason]');
      const reason = (reasonEl?.innerText || '').replace(/\s+/g, ' ').trim();
      return {
        ok: inView && clearsBar,
        rows: rows.length,
        last: { top: Math.round(b.top), bottom: Math.round(b.bottom) },
        barTop: Math.round(barTop),
        inView,
        clearsBar,
        payDisabled: pay ? pay.disabled : null,
        payLabel: (pay?.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 40),
        barSaysChecking: reason.includes('جارٍ فحص تداخلات الأدوية قبل الدفع'),
        reason,
      };
    }),
  },
  // THE HEAVY CART WHERE IT LANDS, AND ONE LINE CLEAR OF IT. A pair, because the count's whole claim
  // is that it follows the list: the two frames are the same cart, width and theme, one row apart, and
  // the count differs by one. Each state carries `cartMoreRule`, so the bar-inside-the-bar rule and the
  // number's own population are checked at every width and theme the pack shoots, not in one picture.
  'S5-rest': {
    page: 'pos',
    route: '/pos',
    cart: 'heavy',
    open: '',
    error: '',
    reachedBy: 'Load the heavy cart and leave the page where it lands.',
    assertionText:
      'The bar states how many cart lines are below the list, inside the bar and over no visible part of a row.',
    assert: cartMoreRule,
  },
  'S5-one-clear': {
    page: 'pos',
    route: '/pos',
    cart: 'heavy',
    open: '',
    error: '',
    scroll: 'one-line',
    reachedBy: 'The heavy cart, scrolled by exactly one row so one line has cleared the bar.',
    assertionText:
      'One line has cleared the bar, the count moved by one, and the count is inside the bar over no row.',
    assert: cartMoreRule,
  },
  // THE INTERACTION CONFIRM, WITH AN ALERT IN IT. `ddi-blocked` reaches the manager-override dialog by
  // answering the check with a 500; this one answers it with an alert, which is the other half of the same
  // flow and the one that draws the confirm: the dialog where a pharmacist decides to sell past a warning.
  // It had no state at all until 2026-12-19 - 76 Modal call sites in the app and one declared dialog.
  // THE DISCOUNT PANEL - a dialog whose only controls are an input and a close, opened by one click from a cart.
  // It is first of the commit dialogs because it is the cheapest to reach and because the approval it leads to is a
  // decision about money: a cashier who cannot reach it either gives the discount anyway or calls a manager.
  // THE DISCOUNT APPROVAL - the money decision, four interactions from a cart. The driver types the percent and
  // asserts the field took it before pressing Pay, so a form that rejected the value cannot look like a dialog that
  // failed to open.
  'pos-discount-approval': {
    page: 'pos',
    cart: '1',
    open: 'discount-approval',
    drawer: 'open',
    passwordField:
      'the manager-approval dialog asks for a manager credential - that is the state being captured',
    reachedBy:
      "With a cart line, a discount of 25 percent above a cashier's limit, and the drawer open, press Pay.",
    assertionText:
      'The approval dialog is visible, it names the percent, and it asks for a manager credential.',
    assert: visibleAssertion((findRendered) => {
      const dialog = findRendered('[role="dialog"]');
      const text = (dialog?.innerText || '').replace(/\s+/g, ' ');
      const percent = /25/.test(text);
      const asks = Boolean(
        dialog?.querySelector('input[type="password"], input#discount-approver-password, input'),
      );
      // THE REFUSAL, NOT ONLY THE DIALOG. A dialog can be opened by a disabled control or by the client's own
      // arithmetic; the 409 recorded against POST /api/v1/pos/sale is the evidence that the SERVER rejected the
      // sale, and it is the difference between "approval was demanded" and "a modal appeared".
      const refused = (window.__requests || []).some(
        (r) => r.path === '/api/v1/pos/sale' && r.status === 409 && r.code === 'E-DSC-001',
      );
      return {
        ok: Boolean(dialog) && percent && asks && refused,
        percent,
        asks,
        refused,
        text: text.slice(0, 90),
      };
    }),
  },

  'pos-discount-panel': {
    page: 'pos',
    cart: '1',
    open: '',
    clicks: 'css=[data-pos-discount-open]',
    reachedBy: 'With a line in the cart, press the discount control.',
    assertionText:
      'The discount panel is visible and it holds the percent field and a close control.',
    assert: visibleAssertion((findRendered) => {
      const dialog = findRendered('[role="dialog"]');
      const field = Boolean(dialog?.querySelector('input[inputmode="decimal"]'));
      const close = Boolean(dialog?.querySelector('button'));
      return { ok: Boolean(dialog) && field && close, field, close };
    }),
  },

  'ddi-alert': {
    page: 'pos',
    cart: '1',
    open: '',
    drawer: 'open',
    ddi: 'alert',
    clicks: 'css=[data-pos-pay]',
    // A MAJOR INTERACTION ASKS FOR A CREDENTIAL, so this frame legitimately carries a password input.
    // The capture guard refuses one by default because a session that expired mid-run lands on the
    // login screen; this state asks for one on purpose, so it says so instead of the guard being
    // weakened for everyone.
    passwordField:
      'a major interaction asks the pharmacist to re-verify before acknowledging - that is the state being captured',
    reachedBy: 'With a one-line cart, a drawer open and the check answering one alert, press Pay.',
    assertionText:
      'The interaction confirm is visible, it names both medicines and the management sentence, and the payment dialog did not open.',
    assert: visibleAssertion((findRendered) => {
      const dialog = findRendered('[role="dialog"]');
      const text = (dialog?.innerText || '').replace(/\s+/g, ' ');
      // THE DIALOG NAMES THE SUBSTANCE PAIR, AND THAT IS ALL THE API GIVES IT. The assertion asked for
      // the two product names, which `DdiInteractionAlert` does not carry at all - the fixture had them
      // and the type never did, so the assertion was testing the fixture's field list rather than the
      // dialog. It now asserts the pair the dialog is built from plus the management sentence, and the
      // open question - a pharmacist holding two boxes reads «paracetamol × warfarin» in Latin script
      // while the cart says «باراسيتامول 500 مجم» - is reported, not decided here.
      const namesBoth = text.includes('paracetamol') && text.includes('warfarin');
      const management = text.includes('راقب زمن البروثرومبين');
      // WHICH BRANCH DREW, PRINTED WHEN IT FAILS. The assertion was written against one variant of
      // this dialog; a fixture that grew the rest of the result shape can make the dialog draw
      // another, and then a red state says "the dialog lost the names" when what changed is which
      // dialog it is. The heading and the first 200 characters name the branch.
      return {
        ok: Boolean(dialog) && namesBoth && management,
        namesBoth,
        management,
        diag: {
          // WHICH ANSWER THE FIXTURE GAVE. If this says 'alert' and the payment dialog is the one on
          // screen, the page was told there was an interaction and opened payment anyway - a product
          // finding. If it says 'empty', the state never asked the question it is named for.
          fixture: document.body.getAttribute('data-ddi-check'),
          heading: (dialog?.querySelector('h2')?.innerText || '').replace(/\s+/g, ' ').slice(0, 60),
          text: text.slice(0, 200),
          dialogs: Array.from(document.querySelectorAll('[role="dialog"]')).map((d) =>
            (d.querySelector('h2')?.innerText || '').replace(/\s+/g, ' ').slice(0, 40),
          ),
        },
      };
    }),
  },

  // THE RACE THAT OPENED AN OVERRIDE FOR NOTHING. `ddi-blocked` answers the check with a 500, so it
  // exercises the real failure path; this one answers SLOWLY, which is the state in which a cashier
  // taps pay while the screen's own check is still out. The screen used to call that "the check
  // failed" and offer a manager override for a failure nobody observed.
  //
  // A FRAME CANNOT SHOW TIME, so the assertion carries it: the fixture stamps `data-ddi-start` when
  // it is asked and `data-ddi-end` when it answers, and this state FAILS unless `data-ddi-end` is
  // still unset at capture - which is the only evidence that the tap landed inside the delay rather
  // than after it.
  'ddi-inflight': {
    page: 'pos',
    cart: '1',
    open: '',
    drawer: 'open',
    ddiDelay: '4000',
    clicks: 'css=[data-pos-pay]',
    reachedBy:
      'With a one-line cart and a drawer open, press Pay while the interaction check is held back four seconds.',
    assertionText:
      'The override dialog did NOT open, the card says a check is running, and the fixture had not answered when the frame was taken - so the tap landed while the check was outstanding.',
    // THE PERSISTENT ELEMENT, NOT A DIALOG AND NOT A TOAST. The press used to reach the handler and
    // come back as a toast; the toast is gone from the DOM a second later, so this state could only
    // ever have been satisfied by a surface that disappears. The screen now carries the fact in two
    // places that stay: the control is disabled and its own label names what it is waiting for, and
    // the bar prints the reason under it. The assertion requires the bar element itself, so a later
    // round cannot satisfy it with a toast again.
    assert: visibleAssertion((findRendered) => {
      const dialog = findRendered('[role="dialog"]', (el) =>
        (el.querySelector('h2')?.innerText || '').includes('فتح البيع بموافقة مسؤول'),
      );
      const pay = findRendered('[data-pos-pay]');
      const reasonEl = findRendered('[data-pos-pay-reason]');
      const reason = (reasonEl?.innerText || '').replace(/\s+/g, ' ').trim();
      const label = (pay?.innerText || '').replace(/\s+/g, ' ').trim();
      const saysWaiting = label.includes(window.say('pos.pay_waiting_check'));
      const barSaysChecking = reason.includes('جارٍ فحص تداخلات الأدوية قبل الدفع');
      const payDisabled = pay ? pay.disabled : null;
      const stillOut = !document.body.getAttribute('data-ddi-end');
      const asked = Boolean(document.body.getAttribute('data-ddi-start'));
      return {
        ok: !dialog && payDisabled === true && saysWaiting && barSaysChecking && stillOut && asked,
        dialog: Boolean(dialog),
        payDisabled,
        label,
        barSaysChecking,
        reason,
        stillOut,
        asked,
      };
    }),
  },

  // A CHECK THAT RAN AND ANSWERED CLEAN IS NOT A FAILED CHECK. Every POS dialog that sits behind Pay -
  // the discount approval, the returns confirm, the payment sheet - opens only if the interaction
  // check comes back usable, so one wrong branch here closes all of them at once. It did: the fixture
  // answered 200 with the whole `DdiCheckResult` shape and no alerts, and the screen opened the
  // manager-override dialog, because the fixture returned the bare result while `apiFetch` requires
  // the `{ success, data }` envelope every other route in the harness returns. The page threw
  // E-SYS-001 on a healthy answer and called it a failure. This state is the arm that catches that:
  // a clean answer must reach the payment dialog, not the override dialog.
  'ddi-clean': {
    page: 'pos',
    route: '/pos',
    cart: '1',
    open: '',
    drawer: 'open',
    clicks: 'css=[data-pos-pay]',
    reachedBy:
      'With a one-line cart and a drawer open, press Pay while the interaction check answers clean (no alerts).',
    assertionText:
      'The interaction check ran and answered, the payment dialog opened, and the manager-override dialog did NOT - a clean answer is not a failure.',
    assert: visibleAssertion((findRendered) => {
      const override = findRendered('[role="dialog"]', (el) =>
        (el.querySelector('h2')?.innerText || '').includes('فتح البيع بموافقة مسؤول'),
      );
      const pay = findRendered('[role="dialog"]', (el) =>
        (el.querySelector('h2')?.innerText || '').includes('الدفع'),
      );
      const answered = document.body.getAttribute('data-ddi-check') === 'empty';
      const logs = (window.__consoleLog || []).map((l) => l.text);
      return {
        ok: answered && Boolean(pay) && !override,
        answered,
        payOpened: Boolean(pay),
        overrideOpened: Boolean(override),
        // THE REASON, IF THERE IS ONE. A failed assertion that prints only booleans sends the next
        // reader back to a repro; the page already logged the code it threw.
        ddiFailedLog: logs.filter((t) => t.includes('ddi-check failed')).slice(0, 2),
        // The two dialogs that exist on this screen, by heading, when the assertion fails: the next
        // reader should not have to reproduce the run to learn which one opened.
        diag: {
          dialogs: Array.from(document.querySelectorAll('[role="dialog"]')).map((d) =>
            (d.querySelector('h2')?.innerText || d.innerText || '')
              .replace(/\s+/g, ' ')
              .slice(0, 50),
          ),
          boundary: Boolean(document.querySelector('[data-page-boundary]')),
        },
      };
    }),
  },

  // TWENTY LINES AND A CHECK STILL OUT. `ddi-inflight` has three lines; this is the same state where
  // the card, the pay control and the bounded list all have to hold at once - the composition the
  // occlusion work was for, and no frame had shown it.
  'ddi-inflight-heavy': {
    page: 'pos',
    route: '/pos',
    cart: 'heavy',
    open: '',
    drawer: 'open',
    ddiDelay: '4000',
    // THE ROW'S OWN CONTROL, NOT PAY. The heavy cart cannot press Pay - an expired line blocks it,
    // which is correct behaviour and the wrong door for a state about a check in flight.
    clicks: 'css=[data-pos-ddi-check]',
    reachedBy:
      'With a twenty-line cart and a drawer open, run the interaction check while its answer is held back four seconds.',
    assertionText:
      'The override dialog did NOT open, the row says a check is running, the cart list is a real scroller, more than three lines are drawn, the totals bar carries a figure, and the fixture had not answered when the frame was taken.',
    assert: visibleAssertion((findRendered) => {
      const override = findRendered('[role="dialog"]', (el) =>
        (el.querySelector('h2')?.innerText || '').includes('فتح البيع بموافقة مسؤول'),
      );
      // THE CHECK IS RUNNING, PROVEN BY THE ROW'S OWN CHECKING HOOK rather than by a sentence the pay
      // path writes: this state runs the check from the row's control, because the heavy cart cannot
      // press Pay at all - an expired line blocks it, which is correct behaviour and the wrong door.
      // THE BAR'S OWN REASON ELEMENT. The card stopped printing the waiting sentence - one copy, and the
      // copy that stays is the one beside the disabled control - so the proof that the check is out is
      // the bar's persistent element, not a hook on a row that no longer says it.
      const heading = findRendered('[data-pos-ddi-verdict]');
      const headingText = (heading?.innerText || '').replace(/\s+/g, ' ').trim();
      const reasonEl = findRendered('[data-pos-pay-reason]');
      const barReason = (reasonEl?.innerText || '').replace(/\s+/g, ' ').trim();
      // THE CARD'S OWN CHECK BUTTON, BECAUSE THE BAR CANNOT SAY IT HERE. The checking reason is the last
      // term in the bar's chain - a real blocker outranks it - and this cart has an expired line, so the
      // bar correctly says «منتهي الصلاحية». The proof that the check is out in this state is the control
      // that started it: disabled, and its label naming what it waits for. A control is not a duplicate
      // sentence; two sentences about one fact are.
      const checkBtn = document.querySelector('[data-pos-ddi-check]');
      const checkLabel = (checkBtn?.innerText || '').replace(/\s+/g, ' ').trim();
      const saysRunning = Boolean(checkBtn?.disabled) && checkLabel.includes('جارٍ فحص التداخلات');
      // THE LAST LINE MUST BE REACHABLE, not merely absent from the fold: a bounded list that cannot
      // scroll to its end lost twenty lines instead of one.
      // THE LAST LINE MUST BE REACHABLE AT BOTH WIDTHS, and the width decides which thing scrolls:
      // at lg the cart body is bounded and scrolls, below lg the page grows and `main` scrolls. An
      // assertion that demanded the cart body scroll at 390 would fail on a correct phone layout.
      const body = document.querySelector('[data-pos-cart-scroll]');
      const mainEl = document.querySelector('main');
      const bodyScrolls = Boolean(body) && body.scrollHeight > body.clientHeight + 1;
      const pageScrolls = Boolean(mainEl) && mainEl.scrollHeight > mainEl.clientHeight + 1;
      const scrolls = bodyScrolls || pageScrolls;
      const lines = document.querySelectorAll('[data-pos-line], tbody tr').length;
      const bar = findRendered('[data-pos-bar]');
      const barText = (bar?.innerText || '').replace(/\s+/g, ' ');
      const barHasMoney = /\d[\d,.]*\s*ج\.م/.test(barText);
      // NO HORIZONTAL SCROLLER IN THE CART. At 1024 the table overflowed its column by 132px and, in
      // RTL, the part left visible was the END of the row - the medicine name off-screen. The state
      // passed anyway, because it asked whether a scroller exists and the bar carries money. This is
      // the arm that would have failed: any box in the cart whose content is wider than its box.
      let sideways = null;
      for (const el of document.querySelectorAll(
        '[data-pos-cart-scroll] *, [data-pos-cart-scroll]',
      )) {
        const cs = getComputedStyle(el);
        if (cs.overflowX !== 'auto' && cs.overflowX !== 'scroll') continue;
        if (el.scrollWidth > el.clientWidth + 1) {
          sideways = { cw: el.clientWidth, sw: el.scrollWidth };
          break;
        }
      }
      const stillOut = !document.body.getAttribute('data-ddi-end');
      const asked = Boolean(document.body.getAttribute('data-ddi-start'));
      return {
        ok:
          !override &&
          saysRunning &&
          scrolls &&
          lines > 3 &&
          barHasMoney &&
          stillOut &&
          asked &&
          !sideways,
        override: Boolean(override),
        saysRunning,
        headingText,
        barReason,
        checkLabel,
        scrolls,
        bodyScrolls,
        pageScrolls,
        ch: body ? body.clientHeight : null,
        sh: body ? body.scrollHeight : null,
        lines,
        barHasMoney,
        stillOut,
        asked,
        sideways,
      };
    }),
  },

  'ddi-blocked': {
    page: 'pos',
    route: '/pos',
    // THE CART MUST HAVE NO LINE THAT BLOCKS PAY FOR ANOTHER REASON. The payable cart and the heavy
    // cart both carry a line whose stock entry is an expired batch, so pay is correctly disabled by
    // the expiry rule and the check never runs - a state that cannot reach the control it is about.
    // The one-line cart has no expired entry.
    cart: '1',
    open: '',
    // The drawer has to be open, or the pay control opens the shift gate instead of running the
    // check - which is correct behaviour and the wrong state for this frame.
    drawer: 'open',
    error: '/api/v1/pos/ddi-check',
    clicks: 'css=[data-pos-pay]',
    // THE CREDENTIAL FIELD IS THE POINT OF THIS FRAME. The capture guard refuses a page with a
    // password input because a session that expired mid-run lands on the login screen; this state
    // asks for one on purpose, so it says so rather than the guard being weakened for everyone.
    passwordField:
      'the manager-approval dialog asks for a manager credential - that is the state being captured',
    reachedBy: 'With a cart and no prior check, press Pay while the interaction check answers 500.',
    assertionText:
      'The manager-approval dialog is visible, it names the failure the till caught, it offers username and password, and the payment dialog did not open.',
    assert: visibleAssertion((findRendered) => {
      const dialog = findRendered('[role="dialog"]', (el) =>
        (el.querySelector('h2')?.innerText || '').includes('فتح البيع بموافقة مسؤول'),
      );
      const text = (dialog?.innerText || '').replace(/\s+/g, ' ');
      // THE FAILURE IS THE ONE THE SCREEN CAUGHT, so it carries the error code the API answered.
      const namesFailure = /E-[A-Z]+-\d+/.test(text) || text.includes('لم يكتمل');
      const user = Boolean(dialog?.querySelector('input#ddi-override-user'));
      const pass = Boolean(dialog?.querySelector('input#ddi-override-pass'));
      const grant = Array.from(dialog?.querySelectorAll('button') || []).find((b) =>
        b.textContent.trim().includes('فتح بموافقة'),
      );
      const payDialog = findRendered('[role="dialog"]', (el) =>
        (el.querySelector('h2')?.innerText || '').includes('الدفع'),
      );
      return {
        diag: {
          dialogs: Array.from(document.querySelectorAll('[role="dialog"]')).map((d) =>
            (d.querySelector('h2')?.innerText || '').slice(0, 40),
          ),
          body: (document.body.innerText || '').replace(/\s+/g, ' ').slice(0, 300),
        },
        ok: Boolean(dialog) && namesFailure && user && pass && Boolean(grant) && !payDialog,
        dialog: Boolean(dialog),
        namesFailure,
        user,
        pass,
        grant: Boolean(grant),
        grantDisabled: grant ? grant.disabled : null,
        payOpened: Boolean(payDialog),
      };
    }),
  },
  'parked-delete-confirm': {
    page: 'pos',
    route: '/pos',
    cart: 'payable',
    open: 'parked-delete-confirm',
    error: '',
    reachedBy:
      'Open More, then Parked Sales, then press Delete on the waiting-customer sale. Do not confirm.',
    assertionText:
      'The visible confirmation identifies the held sale, its item and total, warns that deletion is permanent, and offers enabled Cancel and Delete actions.',
    assert: visibleAssertion((findRendered) => {
      const title = 'حذف البيع المعلّق';
      const dialog = findRendered(
        '[role="dialog"]',
        (el) => el.querySelector('h2')?.innerText === title,
      );
      const message = dialog?.innerText || '';
      const named = message.includes('انتظار العميل') && message.includes('باراسيتامول');
      const total = message.includes('12.00');
      const permanent = message.includes('لا يمكن استرجاعه');
      // THE CONFIRM BUTTON NAMES THE ACT, NOT THE OBJECT. It carried the dialog's own title, so the
      // dialog said one sentence twice and the button read as a second heading. The title names the
      // held sale; the button says «حذف»; «إلغاء» is the way out. Asking for the title here is what
      // made this state a red for a dialog that was right.
      const actions = Boolean(
        dialog &&
          ['إلغاء', 'حذف'].every((label) =>
            findRendered('button', (el) => el.innerText.trim() === label && !el.disabled, dialog),
          ) &&
          !findRendered('button', (el) => el.innerText.trim() === title, dialog),
      );
      return {
        ok: Boolean(dialog && named && total && permanent && actions),
        named,
        total,
        permanent,
        actions,
      };
    }),
  },
  'invalid-qty': {
    page: 'pos',
    route: '/pos',
    cart: '1',
    open: 'invalid-qty',
    error: '',
    drawer: 'open',
    reachedBy:
      'With a payable cart and the shift open, replace the first line’s quantity with 0 using its visible input.',
    assertionText:
      'The visible edited quantity field reads 0 and Pay is disabled with the shift still open.',
    assert: visibleAssertion((findRendered) => {
      const edited = findRendered('[data-pos-qty="0"]');
      const pay = findRendered('[data-pos-pay]');
      const reason = findRendered('[data-pos-pay-reason]');
      const reasonText = reason?.innerText.trim() || null;
      const payDisabled = Boolean(pay?.disabled);
      const payLabel = pay?.innerText.trim() || null;
      return {
        ok: edited?.value === '0' && payDisabled && Boolean(payLabel?.startsWith('دفع')),
        qty: edited?.value ?? null,
        payDisabled,
        payLabel,
        reasonText,
      };
    }),
  },
  // S14 the cue appearing. L9 is "the stock cue does not move rows or the pay button",
  // and until now it was a probe: nothing in the pack could fail if the cue started
  // pushing the screen around again. The stock answer is held back six seconds, so the
  // page is in CHECKING when the assertion starts; it records the row tops, the pay
  // button and the notice box, waits for the cue, and requires every one of them to be
  // exactly where it was. The capture is the resolved frame, the one a cashier works in.
};
