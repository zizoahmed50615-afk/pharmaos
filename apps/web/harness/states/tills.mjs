import { visibleAssertion, OV_DUPLICATES, AUDIT_SHEET_DUPLICATES } from './_shared.mjs';

export const tillsStates = {
  ACCt: {
    page: 'tills',
    duplicates: {
      text: [
        {
          pattern: 'نقاط البيع والبوابة',
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
        {
          pattern: 'مفتوح',
          reason:
            'one setting stated in the two places that read it and change it: the verdict card says what the gateway currently reports about LAN access, and the switch card carries the badge on the control that changes it. The word repeats because the value does',
        },
        {
          pattern: '192.168.1.31',
          reason:
            'the divergence panel exists to put «what the gateway admits now» beside «what the till log requires», and a comparison whose two sides are not allowed to repeat an address could not be made. The third copy is the till row own device address, which is the same address as a fact about that till rather than about the file',
        },
        {
          pattern: '192.168.1.32',
          reason:
            'the second address of the same comparison: allowed in the file, required by the log, and the device address of the second till. Same reason as the first',
        },
      ],
    },
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter(vis);
      const body = document.body.innerText;
      const gateway = /حالة البوابة/.test(body);
      const counts = /النشط: 2 من 3/.test(body);
      const addresses = (body.match(/192\.168\.1\.3[12]/g) || []).length;
      return { ok: rows.length === 3 && gateway && counts && addresses >= 4, rows: rows.length, gateway, counts, addresses };
    })()`,
  },

  // The two states the scorer could not score: what the screen says when the answer is
  // nothing, and what it says when the answer never came. `fail` answers 500; `plant=empty`
  // answers 200 with an empty list, which is the shape a broken read used to take. Both are
  // declared here so a frame cannot be shot of a state the assertion did not confirm.
  // PLANTED, AND THE PACK SAYS SO. `error` answers 500; `plant=empty` answers 200 with an
  // empty list, which is the shape a broken read used to take. A planted empty and a real
  // empty are the same pixels and different evidence, so this state is named as planted
  // wherever it is cited.
  ACCtError: {
    page: 'tills',
    error: '/api/v1/tills/status',
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const alert = Array.from(document.querySelectorAll('[role=alert]')).filter(vis);
      const retry = Array.from(document.querySelectorAll('button')).filter((b) => vis(b) && /إعادة المحاولة/.test(b.textContent || ''));
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter(vis);
      const healthy = /حالة البوابة/.test(document.body.innerText);
      return { ok: alert.length > 0 && retry.length > 0 && rows.length === 0 && !healthy, alert: alert.length, retry: retry.length, rows: rows.length, healthy };
    })()`,
  },

  // MONEY THAT MOVED THROUGH A CLOSED DRAWER, ON THE PAPER THE CASHIER HANDS OVER.
  //
  // The two sentences are already photographed on the SCREEN (cashier.mjs ACCcPostClose and
  // ACCcPostCloseZero, both planted). What had no frame is the same sentence where this screen
  // actually ends - inside the 80mm sheet, styled by .till-z-post-close, which was a class with no
  // rule in any commit until 404a9cf3 gave it one. A frame of the screen's warning card says
  // nothing about what comes out of the printer.
  //
  // Planted, and the plant is the real fixture: entry.tsx answers
  // /api/v1/cashier/sessions/s1/report under ?plant=postclose|postclose-zero, and the till Z
  // component asks that path for the newest closed drawer. The assertion requires the boundary the
  // rule draws (a dashed top border and 600 weight), so a frame cannot pass on the sentence alone.
  TZPostCloseMoved: {
    page: 'zreport',
    plant: 'postclose',
    assert: `(() => {
      const sheet = document.querySelector('.till-z-print');
      if (!sheet) return { ok: false, sheet: false };
      const line = Array.from(sheet.querySelectorAll('p')).find((n) => /بعد إغلاق هذا الدرج/.test(n.textContent || '')) || null;
      const b = line ? line.getBoundingClientRect() : null;
      const cs = line ? getComputedStyle(line) : null;
      const marked = !!cs && cs.fontWeight === '600' && cs.borderTopStyle === 'dashed';
      const inView = !!b && b.top < window.innerHeight && b.bottom > 0;
      const amount = /150\.00/.test(sheet.innerText);
      const dated = /23:04|11:04/.test(sheet.innerText);
      return { ok: !!line && marked && inView && amount && dated, marked, inView, amount, dated, weight: cs && cs.fontWeight, border: cs && cs.borderTopStyle, top: b ? Math.round(b.top) : null };
    })()`,
  },

  TZPostCloseStill: {
    page: 'zreport',
    plant: 'postclose-zero',
    assert: `(() => {
      const sheet = document.querySelector('.till-z-print');
      if (!sheet) return { ok: false, sheet: false };
      const line = Array.from(sheet.querySelectorAll('p')).find((n) => /لا حركة بعد الإغلاق، حتى/.test(n.textContent || '')) || null;
      const b = line ? line.getBoundingClientRect() : null;
      const cs = line ? getComputedStyle(line) : null;
      // The boundary marks the section in BOTH arms; only the arm that asks for a review is
      // weighted, which is the distinction the screen makes too.
      const marked = !!cs && cs.borderTopStyle === 'dashed' && cs.fontWeight === '400';
      const inView = !!b && b.top < window.innerHeight && b.bottom > 0;
      const dated = /23:04|11:04/.test(sheet.innerText);
      return { ok: !!line && marked && inView && dated, marked, inView, dated, weight: cs && cs.fontWeight, border: cs && cs.borderTopStyle, top: b ? Math.round(b.top) : null };
    })()`,
  },
};
