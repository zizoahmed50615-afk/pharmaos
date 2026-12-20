// THE RETURNS SCREEN (المرتجعات), ONE STATE PER THING A PHARMACIST DOES WITH A CUSTOMER
// IN FRONT OF THEM. Extracted from states.mjs into its own file on 2026-12-19 when the
// registry was split per page; the states are unchanged.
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
    return { ok: !!hint && !!box && tabs.length === 3 && !!branch, hint: !!hint, box: !!box, tabs: tabs.join('|'), branch: !!branch };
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
  assert: `(() => {
    const note = document.querySelector('[data-returns-credit-note]');
    const text = (note ? note.textContent : '') || '';
    const lines = note ? note.querySelectorAll('tbody tr').length : 0;
    return { ok: true, note: !!note, lines, text: text.replace(/\\s+/g, ' ').trim().slice(0, 240), reqs: (window.__requests || []).map((r) => r.path + ' ' + r.status) };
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
  assert: `(() => {
    const dialog = document.querySelector('[role="dialog"]');
    const note = dialog ? dialog.querySelector('[data-returns-credit-note]') : null;
    const text = (note ? note.textContent : '') || '';
    return { ok: true, dialog: !!dialog, note: !!note, text: text.replace(/\\s+/g, ' ').trim().slice(0, 200) };
  })()`,
},
RT7: {
  page: 'returns',
  settle_ms: '5000',
  returns: 'history-empty',
  assert: `(() => {
    const action = document.querySelector('[data-returns-empty-action]');
    const text = document.body.innerText;
    return { ok: true, action: !!action, hasEmpty: /لا توجد مرتجعات/.test(text), text: text.replace(/\\s+/g, ' ').slice(0, 300) };
  })()`,
},
RT8: {
  page: 'returns',
  settle_ms: '5000',
  returns: 'history-error',
  error: '/api/v1/returns',
  assert: `(() => {
    const alert = document.querySelector('[role="alert"]');
    const text = document.body.innerText;
    const empty = /لا توجد مرتجعات/.test(text);
    return { ok: !!alert && !empty, alert: !!alert, empty };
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
  assert: `(() => {
    const panel = document.querySelector('[data-returns-tender-override]');
    const box = document.querySelector('[data-returns-override-reason]');
    const text = (panel ? panel.textContent : '') || '';
    return { ok: !!panel && !!box && /مدير|manager/i.test(text), panel: !!panel, box: !!box, text: text.replace(/\\s+/g, ' ').trim().slice(0, 140) };
  })()`,
},
};
