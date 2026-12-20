import { visibleAssertion, OV_DUPLICATES, AUDIT_SHEET_DUPLICATES } from './_shared.mjs';

export const financeStates = {
  ACCf: {
    page: 'finance',
    duplicates: {
      text: [
        {
          pattern: 'المصروفات',
          reason:
            'the shell names the open screen twice - once as the page heading and once as the tab in the strip - and the tab is the shell, not this screen',
        },
        {
          pattern: 'التصنيف',
          reason:
            'the filter and the table use the same word on purpose: one labels the control that narrows the list, the other labels the column that says what each row was spent on. Neither restates the other',
        },
      ],
    },
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter(vis);
      const body = document.body.innerText;
      const total = /12,546\.00/.test(body);
      const count = /عدد المصروفات: 5/.test(body);
      const h1 = Array.from(document.querySelectorAll('h1')).filter(vis).map((h) => h.textContent.trim());
      return { ok: rows.length === 5 && total && count && h1.includes('المصروفات'), rows: rows.length, total, count, h1 };
    })()`,
  },
  ACCfEmpty: {
    page: 'finance',
    // AN EMPTY LEDGER IS A SUCCESSFUL ANSWER WITH NOTHING IN IT. The endpoint it applies to travels in
    // `plantPath`, because `error` means the read failed and this read did not: it answered 200 with
    // no rows. Declaring both keys was the old way to say this, and a guard that refused the pair
    // disabled the only empty-plant state in the harness.
    plantPath: '/api/v1/finance/expenses',
    plant: 'empty',
    duplicates: {
      text: [
        {
          pattern: 'المصروفات',
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
        {
          pattern: 'إضافة مصروف',
          reason:
            'on an empty ledger the same act is offered twice: the toolbar keeps its add button because it is the screen persistent control, and the empty state carries one in the reader line of sight where the table would be. Both point at the same form, and neither is the only copy of the act',
        },
      ],
    },
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter(vis);
      const body = document.body.innerText;
      const empty = /لا توجد مصروفات/.test(body);
      const add = Array.from(document.querySelectorAll('button')).some((b) => vis(b) && /إضافة مصروف/.test(b.textContent || ''));
      const total = /عدد المصروفات/.test(body);
      return { ok: rows.length === 0 && empty && add && !total, rows: rows.length, empty, add, total };
    })()`,
  },

  ACCfError: {
    page: 'finance',
    error: '/api/v1/finance/expenses',
    duplicates: {
      text: [
        {
          pattern: 'المصروفات',
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
      ],
    },
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      // QueryState renders the failure as text plus a retry control, without role=alert. The
      // question this state exists to answer is whether the screen says the read FAILED or says
      // the ledger is EMPTY, so the assertion separates those two and does not require an ARIA
      // role the shared component does not use.
      const retry = Array.from(document.querySelectorAll('button')).filter((b) => vis(b) && /إعادة المحاولة/.test(b.textContent || ''));
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter(vis);
      const empty = /لا توجد مصروفات/.test(document.body.innerText);
      const total = /عدد المصروفات/.test(document.body.innerText);
      return { ok: retry.length > 0 && rows.length === 0 && !empty && !total, retry: retry.length, rows: rows.length, empty, total };
    })()`,
  },


  // A PERIOD THAT WAS ALREADY RECONCILED. The scorer's finding was that the headline total carries no
  // period, and the state that would show it could not be reached: the two dates were component state
  // with no address, so no selector could set them. The period now lives in `?range=` and the total
  // names its window, so this state is one parameter - and the same parameter is what lets a
  // pharmacist send an accountant the month rather than telling them to set two dates.
  ACCfPeriod: {
    page: 'finance',
    range: '2026-12-01..2026-12-31',
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const body = document.body.innerText;
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter(vis);
      const total = /12,546\.00/.test(body);
      const periodLine = /من .* إلى /.test(body);
      const from = document.querySelector('input[type="date"]');
      const carried = /range=2026-12-01\.\.2026-12-31/.test(window.location.href);
      return { ok: rows.length === 5 && total && periodLine && carried, rows: rows.length, total, periodLine, carried, dateInput: !!from };
    })()`,
  },
};
