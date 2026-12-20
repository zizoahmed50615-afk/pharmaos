import { visibleAssertion, OV_DUPLICATES, AUDIT_SHEET_DUPLICATES } from './_shared.mjs';

export const cashierStates = {
  ACCc: {
    page: 'cashier',
    // NO DECLARATIONS LEFT, AND THAT IS THE RESULT. The cashier states used to declare 19 collisions
    // between the shift card and the day card; the day sheet now names its period and its till, and
    // the duplicate gate keys on the label as well as the text, so 17 were deleted and the states
    // still shot. The last two exempted nothing - the gate reported them as matching no group - and
    // a declaration that exempts nothing is a rule nobody is enforcing, kept in a list that reads as
    // if someone were.
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const body = document.body.innerText;
      const drawer = /النقدية المتوقعة بالدرج/.test(body);
      const expected = /1,610\.00/.test(body);
      const open = /مفتوحة/.test(body);
      const tiles = Array.from(document.querySelectorAll('p')).filter((p) => vis(p) && /tabular-nums/.test(p.className)).length;
      return { ok: drawer && expected && open && tiles >= 5, drawer, expected, open, tiles };
    })()`,
  },

  ACCcError: {
    page: 'cashier',
    error: '/api/v1/cashier/sessions/current',
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const alert = Array.from(document.querySelectorAll('[role=alert]')).filter(vis);
      const retry = Array.from(document.querySelectorAll('button')).filter((b) => vis(b) && /إعادة المحاولة/.test(b.textContent || ''));
      const openForm = Array.from(document.querySelectorAll('input')).filter((i) => vis(i) && /رصيد البداية/.test(i.getAttribute('aria-label') || ''));
      const noShift = /لا توجد وردية/.test(document.body.innerText);
      return { ok: alert.length > 0 && retry.length > 0 && openForm.length === 0 && !noShift, alert: alert.length, retry: retry.length, openForm: openForm.length, noShift };
    })()`,
  },

  ACCcPostClose: {
    page: 'cashier',
    plant: 'postclose',
    duplicates: {
      text: [
        {
          pattern: 'ورديات الكاشير',
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
      ],
    },
    // EXISTING IS NOT VISIBLE. This sentence is the reason the state exists, and a frame named for it
    // would be trusted even if the sentence sat a thousand pixels below the fold: an existence check
    // passes on a paragraph nobody can see, and the pack would then file a layout finding against a
    // layout that was never the problem. So the sentence's own rect has to meet the viewport, and the
    // geometry travels in the pack beside the verdict.
    assert: `(() => {
      const body = document.body.innerText;
      const moved = /بعد إغلاق هذا الدرج/.test(body);
      const amount = /150\.00/.test(body);
      const dated = /23:04|11:04/.test(body);
      const el = Array.from(document.querySelectorAll('p, div, span')).filter((n) => /بعد إغلاق هذا الدرج/.test(n.textContent || '') && !Array.from(n.children).some((c) => /بعد إغلاق هذا الدرج/.test(c.textContent || '')))[0] || null;
      const b = el ? el.getBoundingClientRect() : null;
      const inView = !!b && b.top < window.innerHeight && b.bottom > 0;
      return { ok: moved && amount && dated && inView, moved, amount, dated, inView, top: b ? Math.round(b.top) : null, vp: window.innerHeight };
    })()`,
  },

  ACCcPostCloseZero: {
    page: 'cashier',
    plant: 'postclose-zero',
    duplicates: {
      text: [
        {
          pattern: 'ورديات الكاشير',
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
      ],
    },
    // Same rule as the moved arm: the zero sentence is the state's whole reason to exist, so it has to
    // be in the viewport, not merely in the document. The absent arm has no frame at all - a state with
    // no sentence is photographed by saying nothing about it, and this one says something.
    assert: `(() => {
      const body = document.body.innerText;
      const still = /لا حركة بعد الإغلاق، حتى/.test(body);
      const dated = /23:04|11:04/.test(body);
      const el = Array.from(document.querySelectorAll('p, div, span')).filter((n) => /لا حركة بعد الإغلاق، حتى/.test(n.textContent || '') && !Array.from(n.children).some((c) => /لا حركة بعد الإغلاق، حتى/.test(c.textContent || '')))[0] || null;
      const b = el ? el.getBoundingClientRect() : null;
      const inView = !!b && b.top < window.innerHeight && b.bottom > 0;
      return { ok: still && dated && inView, still, dated, inView, top: b ? Math.round(b.top) : null, vp: window.innerHeight };
    })()`,
  },
  // ============================ /audit ============================
  // The audit trail. Seven states: a window with entries, a past window with none, a window
  // whose entries are all filtered out, a ledger whose chain no longer holds, a healthy chain
  // after a check, the same broken chain with the named entry opened, and one entry's evidence
  // block expanded. Each assertion reads the screen's own words, so a state that stopped
  // applying fails the run instead of writing a frame of the default.
  //
  // A3broken, A6intact and A7reach are DRIVEN states: the chain is verified by pressing the
  // screen's own button (the screen does not verify on load - see the page's header), so the
  // run that shoots them passes HARNESS_CLICKS and a longer settle. A run without that click
  // fails the assertion rather than shooting the resting card.
};
