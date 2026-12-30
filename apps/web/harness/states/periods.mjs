/**
 * THE PERIOD SCREEN (plan ٥.٣), WHICH HAD NO FRAME AT ALL.
 *
 * It was declared "unreachable with a reason" in `target-size-pages.json`, and that declaration was
 * true only in the narrow sense that no harness page rendered it. A month close is a signature on a
 * figure, so this screen's dialogs are decisions about money, and a decision nothing can open is a
 * decision nothing has measured.
 *
 * THE STATES, and what each one is for:
 *   PERlist        the screen as a pharmacy meets it: two months holding expenses nobody signed, above
 *                  a year of rows where eight are signed and two are open;
 *   PERclose       the close dialog, and the property that makes it honest - the total it asks a
 *                  person to sign is the total the row showed;
 *   PERdrawers     the same dialog REFUSING, because a drawer in that month is still open: the sign
 *                  button is disabled and the drawer is named. This is a rule, so it gets a frame;
 *   PERreopen      the reopen dialog: a reason field, and a confirm that stays disabled under five
 *                  characters, because a reopen without a reason is the thing the constraint forbids;
 *   PERbranchesFail  the failed branch read (the writer's branch);
 *   PERreadingFail   the failed month read inside the dialog (the writer's other branch) - a month
 *                  that cannot be read must not offer a signature.
 */

const VIS = `const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const buttons = Array.from(document.querySelectorAll('button')).filter(vis);`;

export const periodsStates = {
  PERlist: {
    page: 'periods',
    duplicates: {
      text: [
        {
          pattern: 'الفترات المحاسبية',
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
        {
          pattern: 'أقفل الشهر',
          reason:
            'the same act is offered twice on purpose: once on the unclosed month in the list that leads the screen, once on that month row in the twelve-month table. Both open the same dialog, and neither is the only copy of the act',
        },
      ],
    },
    assert: `(() => {
      ${VIS}
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter(vis);
      const body = document.body.innerText;
      const close = buttons.filter((b) => /أقفل الشهر/.test(b.textContent || ''));
      const reopen = buttons.filter((b) => /إعادة الفتح/.test(b.textContent || ''));
      const signed = (body.match(/موقَّع/g) || []).length;
      const open = (body.match(/مفتوح/g) || []).length;
      const leading = /أشهر لم تُقفل/.test(body) && /2026-12/.test(body) && /2026-11/.test(body);
      return {
        ok: rows.length === 12 && leading && close.length === 2 && reopen.length === 10 && signed >= 10 && open >= 2,
        rows: rows.length,
        close: close.length,
        reopen: reopen.length,
        signed,
        open,
        leading,
      };
    })()`,
  },

  // THE CLOSE DIALOG, and the only claim that matters about it: the figure it asks a person to sign
  // is the figure the row printed. Read from the row, compared to the dialog - not a literal in this
  // file, because a literal would pass on a dialog that shows a different month's money.
  PERclose: {
    page: 'periods',
    clicks: 'css=[data-periods-close]',
    duplicates: {
      text: [
        {
          pattern: 'الفترات المحاسبية',
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
      ],
    },
    assert: `(() => {
      ${VIS}
      const dialog = Array.from(document.querySelectorAll('[role="dialog"]')).filter(vis)[0];
      if (!dialog) return { ok: false, why: 'the close dialog did not open' };
      const text = dialog.innerText;
      const row = Array.from(document.querySelectorAll('tbody tr')).filter(vis)[0];
      const rowTotal = row ? (row.querySelectorAll('td')[2].textContent || '').trim() : '';
      const sign = Array.from(dialog.querySelectorAll('button')).filter((b) => vis(b) && /أوقّع الشهر/.test(b.textContent || ''));
      return {
        ok: !!rowTotal && text.includes(rowTotal) && sign.length === 1 && !sign[0].disabled && /إقفال الشهر/.test(text),
        rowTotal,
        showsTotal: !!rowTotal && text.includes(rowTotal),
        sign: sign.length,
        enabled: sign.length === 1 && !sign[0].disabled,
      };
    })()`,
  },

  // THE REFUSAL. A drawer still open in the month being closed disables the signature and names the
  // day - the rule the screen states in words above the button.
  PERdrawers: {
    page: 'periods',
    query: 'periods=drawers-open',
    clicks: 'css=[data-periods-close]',
    duplicates: {
      text: [
        {
          pattern: 'الفترات المحاسبية',
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
      ],
    },
    assert: `(() => {
      ${VIS}
      const dialog = Array.from(document.querySelectorAll('[role="dialog"]')).filter(vis)[0];
      if (!dialog) return { ok: false, why: 'the close dialog did not open' };
      const text = dialog.innerText;
      const sign = Array.from(dialog.querySelectorAll('button')).filter((b) => vis(b) && /أوقّع الشهر/.test(b.textContent || ''));
      return {
        ok: /أدراج لم تُقفل/.test(text) && /2026-12-29/.test(text) && sign.length === 1 && sign[0].disabled,
        says: /أدراج لم تُقفل/.test(text),
        namesDay: /2026-12-29/.test(text),
        disabled: sign.length === 1 && sign[0].disabled,
      };
    })()`,
  },

  PERreopen: {
    page: 'periods',
    clicks: 'css=[data-periods-reopen]',
    duplicates: {
      text: [
        {
          pattern: 'الفترات المحاسبية',
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
      ],
    },
    assert: `(() => {
      ${VIS}
      const dialog = Array.from(document.querySelectorAll('[role="dialog"]')).filter(vis)[0];
      if (!dialog) return { ok: false, why: 'the reopen dialog did not open' };
      const text = dialog.innerText;
      const field = dialog.querySelector('#reopen-reason');
      const confirm = Array.from(dialog.querySelectorAll('button')).filter((b) => vis(b) && /أعد الفتح/.test(b.textContent || ''));
      return {
        ok: /إعادة فتح شهر موقَّع/.test(text) && !!field && confirm.length === 1 && confirm[0].disabled && /السبب/.test(text),
        field: !!field,
        confirm: confirm.length,
        disabled: confirm.length === 1 && confirm[0].disabled,
      };
    })()`,
  },

  // THE WRITER'S FIRST FAILURE BRANCH: the branch list does not answer.
  PERbranchesFail: {
    page: 'periods',
    plant: 'branches-error',
    duplicates: {
      text: [
        {
          pattern: 'الفترات المحاسبية',
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
      ],
    },
    assert: `(() => {
      ${VIS}
      const body = document.body.innerText;
      const retry = buttons.filter((b) => /إعادة المحاولة/.test(b.textContent || ''));
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter(vis);
      return {
        ok: retry.length >= 1 && rows.length === 0 && /الفترات المحاسبية/.test(body),
        retry: retry.length,
        rows: rows.length,
        heading: /الفترات المحاسبية/.test(body),
      };
    })()`,
  },

  // THE WRITER'S SECOND FAILURE BRANCH: the month the dialog is about to sign cannot be read. The
  // dialog must say so and must not offer a signature - a month nobody could read is not a month
  // anybody can sign.
  PERreadingFail: {
    page: 'periods',
    error: '/api/v1/finance/periods/2026/12/reading',
    clicks: 'css=[data-periods-close]',
    duplicates: {
      text: [
        {
          pattern: 'الفترات المحاسبية',
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
      ],
    },
    assert: `(() => {
      ${VIS}
      const dialog = Array.from(document.querySelectorAll('[role="dialog"]')).filter(vis)[0];
      if (!dialog) return { ok: false, why: 'the close dialog did not open' };
      const retry = Array.from(dialog.querySelectorAll('button')).filter((b) => vis(b) && /إعادة المحاولة/.test(b.textContent || ''));
      const sign = Array.from(dialog.querySelectorAll('button')).filter((b) => vis(b) && /أوقّع الشهر/.test(b.textContent || ''));
      return { ok: retry.length >= 1 && sign.length === 0, retry: retry.length, sign: sign.length };
    })()`,
  },
};
