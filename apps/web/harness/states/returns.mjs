// THE RETURNS SCREEN (المرتجعات), ONE STATE PER THING A PHARMACIST DOES WITH A CUSTOMER
// IN FRONT OF THEM. Extracted from states.mjs into its own file on 2026-12-19 when the
// registry was split per page; the states are unchanged.
// The money reader the exchange states share: the currency symbol carries a full stop, so a
// strip-everything-but-digits reader turns «98.50 ج.م» into «98.50..». The leading numeric run is
// what is read, and Arabic-Indic digits and separators are normalised first.
const EX_MONEY = `
    const digits = (t) => (t || '').replace(/[\\u0660-\\u0669]/g, (d) => String(d.charCodeAt(0) - 0x0660)).replace(/[\\u066b\\u060c]/g, '.');
    const num = (el) => { if (!el) return NaN; const m = digits(el.textContent).match(/[0-9]+(?:[.,][0-9]+)*/); return m ? Number(m[0].replace(/,/g, '')) : NaN; };`;

export const returnsStates = {
  // ============================ /returns (المرتجعات) ============================
  // The screen pays money back and puts packs on a shelf, so every state below is one a
  // pharmacist meets with a customer in front of them. Each assertion confirms the STATE
  // (the thing is drawn and reachable), not the quality of it: quality is what the fact
  // probe measures, and an assertion that encodes a defect would refuse the very frame
  // that shows the defect.
  RT1: {
    page: 'returns',
    assert: `(() => {
    const hint = document.querySelector('[data-returns-hint]');
    const box = document.querySelector('[data-returns-invoice]');
    const tabs = Array.from(document.querySelectorAll('[role="tab"]')).map((t) => (t.textContent || '').trim());
    const branch = document.querySelector('select');
    // A HORIZONTAL SCROLLER IN RTL PARKS AT ITS LOGICAL START, so the controls at the logical
    // end are the ones cut off - and the in-viewport flag says nothing about that, because a rect can
    // be inside the viewport and clipped out of its own scroller. The resting state measures every
    // element whose content is wider than its box, so the pack can say "none" with a method
    // rather than by eye. On this screen the only hits are sr-only spans, which are 1px wide on
    // purpose and are excluded from the clipped-text rule for the same reason.
    const xs = Array.from(document.querySelectorAll('*')).filter((el) => el.scrollWidth > el.clientWidth + 1 && ['auto', 'scroll', 'hidden'].includes(getComputedStyle(el).overflowX)).map((el) => ({ tag: el.tagName, cls: String(el.className).slice(0, 40), cw: el.clientWidth, sw: el.scrollWidth, sl: el.scrollLeft, dir: getComputedStyle(el).direction }));
    return { ok: !!hint && !!box && tabs.length === 3 && !!branch, hint: !!hint, box: !!box, tabs: tabs.join('|'), branch: !!branch, xscroll: xs };
  })()`,
  },
  RT2: {
    page: 'returns',
    settle_ms: '5000',
    returns: 'lookup',
    assert: `(() => {
    const lines = document.querySelectorAll('[data-returns-line]');
    const q1 = document.querySelector('[data-returns-qty="it1"]');
    const q3 = document.querySelector('[data-returns-qty="it3"]');
    const effects = Array.from(document.querySelectorAll('[data-returns-effect]')).filter((e) => (e.textContent || '').trim().length > 0);
    return { ok: lines.length === 3 && !!q1 && !q1.disabled && !!q3 && q3.disabled && effects.length >= 1, lines: lines.length, q1enabled: !!q1 && !q1.disabled, q3disabled: !!q3 && q3.disabled, effects: effects.length };
  })()`,
  },
  RT3: {
    page: 'returns',
    settle_ms: '5000',
    returns: 'confirm',
    assert: `(() => {
    const dialog = document.querySelector('[role="dialog"]');
    const text = (dialog ? dialog.textContent : '') || '';
    const hasTotal = /\\d/.test(text);
    return { ok: !!dialog && hasTotal, dialog: !!dialog, text: text.replace(/\\s+/g, ' ').trim().slice(0, 160) };
  })()`,
  },
  RT4: {
    page: 'returns',
    settle_ms: '5000',
    returns: 'created',
    // THE ARITHMETIC IS THE ASSERTION. This state used to assert `ok: true` and report the numbers
    // beside it, so a note whose three lines summed to 124.00 under a total of 111.25 passed, was
    // photographed, and was caught by a reader of the picture instead of by the instrument. Every
    // line total, the subtotal and the total are added up here, and the state fails on a difference.
    assert: `(() => {
    const note = document.querySelector('[data-returns-credit-note]');
    // THE CURRENCY SYMBOL CONTAINS A FULL STOP. Stripping everything that is not a digit or a
    // dot turned '98.50 ج.م' into '98.50..' and the sum into NaN - an assertion that could not
    // fail is one that fails for the wrong reason. The leading numeric run is what is read, and
    // Arabic-Indic digits and separators are normalised first.
    const digits = (t) => (t || '').replace(/[\u0660-\u0669]/g, (d) => String('0123456789'.indexOf(String.fromCharCode(d.charCodeAt(0) - 0x0660 + 48)))).replace(/[\u066b\u060c]/g, '.');
    const num = (el) => {
      if (!el) return NaN;
      const m = digits(el.textContent).match(/[0-9]+(?:[.,][0-9]+)*/);
      return m ? Number(m[0].replace(/,/g, '')) : NaN;
    };
    const nodes = Array.from(document.querySelectorAll('[data-returns-note-line-total]'));
    const lines = nodes.map(num);
    const sum = lines.reduce((a, b) => a + b, 0);
    const sub = num(document.querySelector('[data-returns-note-subtotal]'));
    const tot = num(document.querySelector('[data-returns-note-total]'));
    const texts = nodes.map((n) => (n.textContent || '').trim()).slice(0, 4);
    const rows = note ? note.querySelectorAll('tbody tr').length : 0;
    const arithmetic = lines.length > 0 && lines.every((n) => Number.isFinite(n)) && Math.abs(sum - sub) < 0.005 && Math.abs(sum - tot) < 0.005;
    // THE TOAST MUST NOT COVER THE CONTROLS IT IS CONFIRMING. The overlap is measured, not
    // eyeballed: the toast's own box against each action's box, in pixels of height and width.
    const stack = document.querySelector('[data-toast-stack]');
    const sb = stack ? stack.getBoundingClientRect() : null;
    const overlapOf = (el) => {
      if (!sb || !el) return 0;
      const b = el.getBoundingClientRect();
      const h = Math.max(0, Math.min(b.bottom, sb.bottom) - Math.max(b.top, sb.top));
      const w = Math.max(0, Math.min(b.right, sb.right) - Math.max(b.left, sb.left));
      return Math.round(h * w);
    };
    const actions = Array.from(document.querySelectorAll('[data-returns-created-actions] button'));
    const overlaps = actions.map((b) => ({ label: (b.textContent || '').trim(), area: overlapOf(b) }));
    const covered = overlaps.filter((o) => o.area > 0);
    return { ok: !!note && rows === lines.length && arithmetic && covered.length === 0, rows, lines: lines.length, sum, sub, tot, arithmetic, texts, overlaps, toastH: sb ? Math.round(sb.height) : null, reqs: (window.__requests || []).map((r) => r.path + ' ' + r.status), subText: (document.querySelector('[data-returns-note-subtotal]') || {}).textContent, totText: (document.querySelector('[data-returns-note-total]') || {}).textContent };
  })()`,
  },
  RT5: {
    page: 'returns',
    settle_ms: '5000',
    returns: 'history',
    assert: `(() => {
    const rows = Array.from(document.querySelectorAll('[data-returns-history-row]'));
    const each = rows.every((r) => r.querySelector('[data-returns-number]') && r.querySelector('[data-returns-total]') && r.querySelector('[data-returns-date]'));
    return { ok: rows.length === 3 && each, rows: rows.length, each };
  })()`,
  },
  RT6: {
    page: 'returns',
    settle_ms: '5000',
    returns: 'detail',
    // The detail modal shows the same note, so it is held to the same arithmetic rather than to
    // "a dialog opened".
    assert: `(() => {
    const dialog = document.querySelector('[role="dialog"]');
    const scope = dialog || document;
    // THE CURRENCY SYMBOL CONTAINS A FULL STOP. Stripping everything that is not a digit or a
    // dot turned '98.50 ج.م' into '98.50..' and the sum into NaN - an assertion that could not
    // fail is one that fails for the wrong reason. The leading numeric run is what is read, and
    // Arabic-Indic digits and separators are normalised first.
    const digits = (t) => (t || '').replace(/[\u0660-\u0669]/g, (d) => String('0123456789'.indexOf(String.fromCharCode(d.charCodeAt(0) - 0x0660 + 48)))).replace(/[\u066b\u060c]/g, '.');
    const num = (el) => {
      if (!el) return NaN;
      const m = digits(el.textContent).match(/[0-9]+(?:[.,][0-9]+)*/);
      return m ? Number(m[0].replace(/,/g, '')) : NaN;
    };
    const lines = Array.from(scope.querySelectorAll('[data-returns-note-line-total]')).map(num);
    const sum = lines.reduce((a, b) => a + b, 0);
    const tot = num(scope.querySelector('[data-returns-note-total]'));
    const arithmetic = lines.length > 0 && Math.abs(sum - tot) < 0.005;
    return { ok: !!dialog && arithmetic, dialog: !!dialog, lines: lines.length, sum, tot, arithmetic };
  })()`,
  },
  RT7: {
    page: 'returns',
    settle_ms: '5000',
    returns: 'history-empty',
    // PRESENCE IS THE ASSERTION THAT CANNOT FAIL. `ok: true` with flags reported beside it passed
    // whether or not the empty state was there; the empty state and the action that ends it ARE
    // the state.
    assert: `(() => {
    const action = document.querySelector('[data-returns-empty-action]');
    const rows = document.querySelectorAll('[data-returns-history-row]').length;
    const hasEmpty = /لا توجد مرتجعات/.test(document.body.innerText);
    return { ok: !!action && hasEmpty && rows === 0, action: !!action, hasEmpty, rows };
  })()`,
  },
  RT8: {
    page: 'returns',
    settle_ms: '5000',
    returns: 'history-error',
    error: '/api/v1/returns',
    // A FAILED READ IS A STATE WITH AN ACTION. The frame that carried this state's numbers had 29
    // targets and not one of them a retry: the screen said the read failed and left the reader to
    // find the reload. The action is part of the state now.
    assert: `(() => {
    const alert = document.querySelector('[role="alert"]');
    const retry = document.querySelector('[data-returns-retry]');
    const empty = /لا توجد مرتجعات/.test(document.body.innerText);
    return { ok: !!alert && !!retry && !empty, alert: !!alert, retry: !!retry, empty };
  })()`,
  },
  RT9: {
    page: 'returns',
    settle_ms: '5000',
    returns: 'lookup',
    role: 'cashier',
    assert: `(() => {
    const lines = document.querySelectorAll('[data-returns-line]');
    const buttons = Array.from(document.querySelectorAll('button')).map((b) => (b.textContent || '').trim());
    const create = buttons.filter((t) => t === 'إنشاء إشعار دائن').length;
    return { ok: lines.length === 3, lines: lines.length, createControls: create, buttons: buttons.join('|').slice(0, 200) };
  })()`,
  },
  RT10: {
    page: 'returns',
    settle_ms: '5000',
    returns: 'many',
    assert: `(() => {
    const rows = document.querySelectorAll('[data-returns-history-row]');
    return { ok: true, rows: rows.length, body: document.body.innerText.replace(/\\s+/g, ' ').slice(0, 200) };
  })()`,
  },
  // A refund in a tender the sale did not take: refused (E-RET-001), and the screen turns the
  // manager's reason field on instead of leaving the pharmacist at a wall.
  RT11: {
    page: 'returns',
    returns: 'tender-blocked',
    settle_ms: '5000',
    // A refund in a tender the sale did not take: refused (E-RET-001), and the screen turns the
    // manager's reason field on instead of leaving the pharmacist at a wall. The state holds the
    // button too: the refusal says "write the reason and re-create", so a create control that is
    // live with the reason empty is a button that re-sends the request that was just refused.
    assert: `(() => {
    const panel = document.querySelector('[data-returns-tender-override]');
    const box = document.querySelector('[data-returns-override-reason]');
    const create = document.querySelector('[data-returns-create]');
    const text = (panel ? panel.textContent : '') || '';
    const createDisabled = !!(create && create.disabled);
    const value = box ? (box.value || '') : null;
    const stack = document.querySelector('[data-toast-stack]');
    const sb = stack ? stack.getBoundingClientRect() : null;
    const cb = create ? create.getBoundingClientRect() : null;
    const overlap = sb && cb ? Math.round(Math.max(0, Math.min(cb.bottom, sb.bottom) - Math.max(cb.top, sb.top)) * Math.max(0, Math.min(cb.right, sb.right) - Math.max(cb.left, sb.left))) : 0;
    return { ok: !!panel && !!box && /مدير|manager/i.test(text) && createDisabled && value === '' && overlap === 0, panel: !!panel, box: !!box, createDisabled, value, overlap, toastH: sb ? Math.round(sb.height) : null, text: text.replace(/\\s+/g, ' ').trim().slice(0, 140) };
  })()`,
  },

  // ============================ the exchange tab (الاستبدال) ============================
  // Five states, because the flow has five things a person does and each one changes what the
  // screen says: look the invoice up, take a line back, sell a replacement, read the three figures,
  // complete it. Until now the tab had no frames at all.
  EX1: {
    page: 'returns',
    settle_ms: '5000',
    returns: 'exchange-lookup',
    assert: `(() => {
    const box = document.querySelector('[data-exchange-invoice]');
    const nodes = Array.from(document.querySelectorAll('[data-exchange-return-qty]'));
    const intro = document.body.innerText;
    // THE FIELD THE EXCHANGE EXISTS TO SET HAS TO BE ON THE SCREEN. At 390 the quantity inputs
    // sat at x = -94 inside a 544px table in a 390 scroller with no affordance: a field a person
    // could not see, in a row that said the returnable quantity was 1. Every input's box is
    // measured against the viewport here, so the state fails if one is off the screen again.
    const offscreen = nodes.filter((el) => {
      const b = el.getBoundingClientRect();
      return b.width === 0 || b.left < -1 || b.right > window.innerWidth + 1;
    }).length;
    return { ok: !!box && box.value === 'INV-20261219-0042' && nodes.length === 3 && offscreen === 0, box: !!box, value: box ? box.value : null, lines: nodes.length, offscreen, blocked: /E-EXC-001|account/.test(intro), missing: document.body.getAttribute('data-open-missing') };
  })()`,
  },
  EX2: {
    page: 'returns',
    settle_ms: '5000',
    returns: 'exchange-picked',
    assert: `(() => {
    const qty = document.querySelector('[data-exchange-return-qty]');
    return { ok: !!qty && qty.value === '1', value: qty ? qty.value : null };
  })()`,
  },
  EX3: {
    page: 'returns',
    settle_ms: '5000',
    returns: 'exchange-replacement',
    assert: `(() => {
    const credit = document.querySelector('[data-exchange-credit]');
    const next = document.querySelector('[data-exchange-new-total]');
    const diff = document.querySelector('[data-exchange-difference]');
    return { ok: !!credit && !!next && !!diff, credit: !!credit, newTotal: !!next, difference: !!diff, text: document.body.innerText.replace(/\\s+/g, ' ').slice(0, 200) };
  })()`,
  },
  EX4: {
    page: 'returns',
    settle_ms: '5000',
    returns: 'exchange-settled',
    // THE THREE FIGURES HAVE TO AGREE. credit and the difference the customer pays are the price of
    // the replacement: 98.50 + 3.50 = 102.00. An estimate that does not add up is the same defect
    // the credit note had, one tab over.
    assert: `(() => {${EX_MONEY}
    const credit = num(document.querySelector('[data-exchange-credit]'));
    const next = num(document.querySelector('[data-exchange-new-total]'));
    const diff = num(document.querySelector('[data-exchange-difference]'));
    const arithmetic = Number.isFinite(credit) && Number.isFinite(next) && Number.isFinite(diff) && Math.abs(credit + diff - next) < 0.005;
    return { ok: arithmetic, credit, next, diff, arithmetic };
  })()`,
  },
  EX5: {
    page: 'returns',
    settle_ms: '5000',
    returns: 'exchange-done',
    assert: `(() => {
    const text = document.body.innerText;
    const done = /تم الاستبدال/.test(text);
    const creditNote = /RET-20261219-0009/.test(text);
    const newInvoice = /INV-20261219-0043/.test(text);
    return { ok: done && creditNote && newInvoice, done, creditNote, newInvoice };
  })()`,
  },
};
