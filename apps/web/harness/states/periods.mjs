/**
 * THE PERIOD SCREEN (plan ٥.٣), WHICH HAD NO FRAME AT ALL.
 *
 * It was declared "unreachable with a reason" in `target-size-pages.json`, and that declaration was
 * true only in the narrow sense that no harness page rendered it. A month close is a signature on a
 * figure, so this screen's dialogs are decisions about money, and a decision nothing can open is a
 * decision nothing has measured.
 *
 * EVERY WORD HERE COMES FROM THE DICTIONARY AT RUN TIME, AND EVERY ELEMENT IS FOUND BY AN ATTRIBUTE.
 * The first version of this file pinned the sentences («الفترات المحاسبية», «أقفل الشهر») and found
 * controls by regex on rendered copy, which is the defect `check:state-copy-literals` exists for: a
 * state that pins a sentence goes red the day the sentence improves, and a state that matches copy is
 * measuring the copy instead of the behaviour. `window.say(key)` is read in the page (a module-scope
 * `window` does not exist - roles.mjs learned that on 22 Dec), and the screen carries
 * `data-periods-*` hooks for everything a state has to find.
 *
 * THE STATES, and what each one is for:
 *   PERlist        the screen as a pharmacy meets it: two months holding expenses nobody signed, above
 *                  a year of rows where ten are signed and two are open;
 *   PERclose       the close dialog, and the property that makes it honest - the total it asks a
 *                  person to sign is the total the row showed;
 *   PERdrawers     the same dialog REFUSING, because a drawer in that month is still open;
 *   PERreopen      the reopen dialog: a reason field and a confirm that stays disabled under five
 *                  characters;
 *   PERbranchesFail  the failed branch read;
 *   PERreadingFail   the failed month read inside the dialog;
 *   PERcashier       the same screen for a role without `finance.periods`: the months, the totals
 *                    and the unclosed list still render, and NO act is offered - because the server
 *                    refuses the close and the reopen for that role, and a control that answers 403
 *                    is worse than an absent one.
 */

const VIS = `const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const say = (key) => window.say(key);
      const buttons = Array.from(document.querySelectorAll('button')).filter(vis);`;

export const periodsStates = {
  PERlist: {
    page: 'periods',
    duplicates: {
      text: [
        {
          get pattern() {
            return globalThis.window?.say?.('periods.title') ?? 'periods.title';
          },
          unit: 'page',
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
        {
          get pattern() {
            return globalThis.window?.say?.('periods.close_month') ?? 'periods.close_month';
          },
          unit: 'page',
          reason:
            'the same act is offered twice on purpose: on the unclosed month in the list that leads the screen, and on that month row in the twelve-month table. Both open the same dialog, and neither is the only copy of the act',
        },
      ],
    },
    assert: `(() => {
      ${VIS}
      const rows = Array.from(document.querySelectorAll('[data-periods-row]')).filter(vis);
      const unclosed = Array.from(document.querySelectorAll('[data-periods-unclosed]')).filter(vis);
      const close = Array.from(document.querySelectorAll('[data-periods-close]')).filter(vis);
      const reopen = Array.from(document.querySelectorAll('[data-periods-reopen]')).filter(vis);
      const signed = rows.filter((r) => r.getAttribute('data-periods-status') === 'closed');
      const open = rows.filter((r) => r.getAttribute('data-periods-status') === 'open');
      const months = rows.map((r) => r.getAttribute('data-periods-month'));
      // THE CLOSE BUTTON IS OFFERED TWICE PER UNSIGNED MONTH - once in the list that leads the screen
      // and once on that month's row - which is exactly what this state's own duplicate declaration
      // says. An earlier version asserted 2 and could only be right if one of the two was missing,
      // so it was red on correct work: a count that contradicts the declaration beside it.
      const expectedClose = unclosed.length + open.length;
      return {
        ok:
          rows.length === 12 &&
          unclosed.length === 2 &&
          close.length === expectedClose &&
          reopen.length === signed.length &&
          signed.length === 10 &&
          open.length === 2 &&
          months.includes('2026-12') &&
          months.includes('2026-01'),
        rows: rows.length,
        unclosed: unclosed.length,
        close: close.length,
        expectedClose,
        reopen: reopen.length,
        signed: signed.length,
        open: open.length,
        first: months[0] ?? null,
        last: months[months.length - 1] ?? null,
      };
    })()`,
  },

  // THE CLOSE DIALOG, and the only claim that matters about it: the figure it asks a person to sign
  // is the figure the row printed. Read from the row's own hook and compared to the dialog - not a
  // literal in this file, because a literal would pass on a dialog showing a different month's money.
  PERclose: {
    page: 'periods',
    clicks: 'css=[data-periods-close]',
    assert: `(() => {
      ${VIS}
      const dialog = Array.from(document.querySelectorAll('[role="dialog"]')).filter(vis)[0];
      if (!dialog) return { ok: false, why: 'the close dialog did not open' };
      const row = Array.from(document.querySelectorAll('[data-periods-row]')).filter(vis)[0];
      const totalCell = row ? row.querySelector('[data-periods-total]') : null;
      const rowTotal = totalCell ? (totalCell.textContent || '').trim() : '';
      const reading = dialog.querySelector('[data-periods-reading]');
      const sign = Array.from(dialog.querySelectorAll('[data-periods-sign]')).filter(vis);
      return {
        ok:
          !!rowTotal &&
          !!reading &&
          (reading.textContent || '').includes(rowTotal) &&
          sign.length === 1 &&
          !sign[0].disabled &&
          (dialog.textContent || '').includes(say('periods.close_dialog_title')),
        rowTotal,
        showsTotal: !!reading && (reading.textContent || '').includes(rowTotal),
        sign: sign.length,
        enabled: sign.length === 1 && !sign[0].disabled,
      };
    })()`,
  },

  // THE REFUSAL. A drawer still open in the month being closed disables the signature and names the
  // day - the rule the screen states in words above the button.
  PERdrawers: {
    page: 'periods',
    query: 'drawers-open',
    clicks: 'css=[data-periods-close]',
    assert: `(() => {
      ${VIS}
      const dialog = Array.from(document.querySelectorAll('[role="dialog"]')).filter(vis)[0];
      if (!dialog) return { ok: false, why: 'the close dialog did not open' };
      const drawers = dialog.querySelector('[data-periods-drawers]');
      const sign = Array.from(dialog.querySelectorAll('[data-periods-sign]')).filter(vis);
      return {
        ok: !!drawers && (drawers.textContent || '').includes('2026-12-29') && sign.length === 1 && sign[0].disabled,
        says: !!drawers,
        namesDay: !!drawers && (drawers.textContent || '').includes('2026-12-29'),
        disabled: sign.length === 1 && sign[0].disabled,
      };
    })()`,
  },

  PERreopen: {
    page: 'periods',
    clicks: 'css=[data-periods-reopen]',
    assert: `(() => {
      ${VIS}
      const dialog = Array.from(document.querySelectorAll('[role="dialog"]')).filter(vis)[0];
      if (!dialog) return { ok: false, why: 'the reopen dialog did not open' };
      const field = dialog.querySelector('#reopen-reason');
      const confirm = Array.from(dialog.querySelectorAll('[data-periods-reopen-confirm]')).filter(vis);
      return {
        ok:
          !!field &&
          confirm.length === 1 &&
          confirm[0].disabled &&
          (dialog.textContent || '').includes(say('periods.reopen_dialog_title')),
        field: !!field,
        confirm: confirm.length,
        disabled: confirm.length === 1 && confirm[0].disabled,
      };
    })()`,
  },

  // THE FIRST FAILURE BRANCH: the branch list does not answer.
  PERbranchesFail: {
    page: 'periods',
    plant: 'branches-error',
    assert: `(() => {
      ${VIS}
      const retry = buttons.filter((b) => (b.textContent || '').includes(say('common.retry')));
      const rows = Array.from(document.querySelectorAll('[data-periods-row]')).filter(vis);
      const heading = Array.from(document.querySelectorAll('h1')).filter(vis).some((h) => (h.textContent || '').includes(say('periods.title')));
      return { ok: retry.length >= 1 && rows.length === 0 && heading, retry: retry.length, rows: rows.length, heading };
    })()`,
  },

  // THE SECOND FAILURE BRANCH: the month the dialog is about to sign cannot be read. The dialog must
  // say so and must not offer a signature - a month nobody could read is not a month anybody can sign.
  PERreadingFail: {
    page: 'periods',
    error: '/api/v1/finance/periods/2026/12/reading',
    clicks: 'css=[data-periods-close]',
    assert: `(() => {
      ${VIS}
      const dialog = Array.from(document.querySelectorAll('[role="dialog"]')).filter(vis)[0];
      if (!dialog) return { ok: false, why: 'the close dialog did not open' };
      const retry = Array.from(dialog.querySelectorAll('button')).filter((b) => vis(b) && (b.textContent || '').includes(say('common.retry')));
      const sign = Array.from(dialog.querySelectorAll('[data-periods-sign]')).filter(vis);
      return { ok: retry.length >= 1 && sign.length === 0, retry: retry.length, sign: sign.length };
    })()`,
  },
  // A ROLE WITHOUT THE PERMISSION SEES THE MONTH AND NO ACT ON IT. The close and the reopen are
  // gated on `finance.periods` in the page (the server asks for it on both routes), and the harness
  // derives the effective permission set from the role in the URL, so `?role=cashier` is the same
  // screen a cashier gets. The rows must still be there: reading the month is not signing it, and a
  // state that only counted zero controls would pass on a page that failed to render at all.
  PERcashier: {
    page: 'periods',
    query: 'role=cashier',
    assert: `(() => {
      ${VIS}
      const rows = Array.from(document.querySelectorAll('[data-periods-row]')).filter(vis);
      const unclosed = Array.from(document.querySelectorAll('[data-periods-unclosed]')).filter(vis);
      const close = Array.from(document.querySelectorAll('[data-periods-close]')).filter(vis);
      const reopen = Array.from(document.querySelectorAll('[data-periods-reopen]')).filter(vis);
      const heading = Array.from(document.querySelectorAll('h1')).filter(vis).some((h) => (h.textContent || '').includes(say('periods.title')));
      // THE HEADER GOES WITH THE CONTROLS. A column called «إجراء» over twelve empty cells tells a
      // cashier an act exists that the screen never offers, which is the same defect as a button that
      // answers 403 one step quieter - so the state that proves the controls are gone proves the
      // column is gone too, and that the rows it used to sit beside are still painted.
      const actionHeader = Array.from(document.querySelectorAll('th')).filter(
        (th) => vis(th) && (th.textContent || '').includes(say('periods.action')),
      );
      return {
        ok:
          heading &&
          rows.length === 12 &&
          unclosed.length === 2 &&
          close.length === 0 &&
          reopen.length === 0 &&
          actionHeader.length === 0,
        heading,
        rows: rows.length,
        unclosed: unclosed.length,
        close: close.length,
        reopen: reopen.length,
        actionHeader: actionHeader.length,
      };
    })()`,
  },
};
