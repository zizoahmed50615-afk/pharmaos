/**
 * F-06b — the counter's Z report, rendered headless with a mocked API.
 *
 * Same shape as the branches harness: the real component, hydrated query cache,
 * assertions on the DOM it produces. What it pins is the part a browser cannot
 * tell you later: the Arabic dictionary is what renders, the seal is on the
 * printable block (that is the line the cashier hands over), and the print
 * action is a real focusable button.
 */

import { writeFileSync } from 'node:fs';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterAll, describe, expect, it, vi } from 'vitest';

import { counted, SHIFTS } from '@/lib/arabic-count';

import { setI18nLocale, t } from '@/lib/i18n';

import { TillZReport } from './till-z-report';

vi.mock('@/lib/api', () => ({
  getTillZReport: vi.fn(async () => {
    throw new Error('not used');
  }),
  getSessionZ: vi.fn(async () => {
    throw new Error('not used');
  }),
}));

const TILL = { id: 't1', code: 'T-01', label: 'كاشير ١' };

// These are FIXTURE numbers, not a computation — the component prints what the
// API sends. They are chosen so the drawer arithmetic holds:
//   opening float 100 + cash 250 + movements in 20 - movements out 0 = 370.00
// The card total (100.00) is deliberately NOT part of that sum: card money never
// enters the drawer, and a fixture where expected = cash + card would hide a
// real bug behind a plausible-looking screenshot.
const REPORT = {
  till: TILL,
  day: '2026-12-12',
  sessions: [
    {
      session_id: 's1',
      cashier_id: 'u1',
      status: 'closed',
      opened_at: '2026-12-12T08:00:00+02:00',
      closed_at: '2026-12-12T16:00:00+02:00',
      cash_total: '250.00',
      card_total: '100.00',
      expected_cash: '370.00',
      counted_cash: '370.00',
      discrepancy: '0.00',
    },
  ],
  session_count: 1,
  cash_total: '250.00',
  card_total: '100.00',
  cash_in_total: '20.00',
  cash_out_total: '0.00',
  opening_float_total: '100.00',
  cash_expenses_total: '0.00',
  // THE SUPPLIER-PAYMENTS LINE THE SHEET NOW PRINTS. The API declares it on the till Z response
  // (`supplier_payments: CountTotalData`, required), so a fixture without it is not a report the server
  // can send - and the component threw on it, which is how this test found the omission rather than the
  // product. Zero here on purpose: the money paid to suppliers out of the drawer is part of cash_out
  // above (0.00), and the equation this file asserts is the drawer's own.
  supplier_payments: { total: '0.00', count: 0, suppliers: [] },
  expected_cash: '370.00',
  counted_cash: '370.00',
  unattributed_sessions: 2,
};

const SEAL = {
  chain_seq: 4242,
  row_hash: 'a'.repeat(64),
  sealed_at: '2026-12-12T16:00:00+02:00',
};

function render(tills = [TILL], sessionTillId: string | null = TILL.id): string {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(['till-z', 'b1', TILL.id], REPORT);
  client.setQueryData(['till-z-seal', 's1'], {
    session: { id: 's1' },
    summary: {},
    audit_seal: SEAL,
  });
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <TillZReport branchId="b1" tills={tills} sessionTillId={sessionTillId} currency="EGP" />
    </QueryClientProvider>,
  );
}

// THE BRANCH THIS FILE NOW EXISTS FOR AS WELL: a response without supplier_payments. The API declares
// the field required, so this only happens when something upstream is already wrong - and the sheet's
// answer is decided: keep the line, say «لم تُذكر», and state at the top of the figures that the report
// is incomplete. 0.00 is the answer that was rejected, because a plausible number on a fiscal document
// is filed as fact.
it('says a figure was not provided instead of printing zero, and marks the sheet incomplete', () => {
  setI18nLocale('ar');
  const { supplier_payments: _omitted, ...partial } = REPORT;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(['till-z', 'b1', TILL.id], partial);
  client.setQueryData(['till-z-seal', 's1'], { session: { id: 's1' }, summary: {}, audit_seal: SEAL });
  const markup = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <TillZReport branchId="b1" tills={[TILL]} sessionTillId={TILL.id} currency="EGP" />
    </QueryClientProvider>,
  );
  expect(markup).toContain(t('cashier.till_z_not_provided'));
  expect(markup).toContain(t('cashier.till_z_not_provided_notice'));
  // The control: the same sheet WITH the field says none of it, so a green here is not a green there.
  const whole = render();
  expect(whole).not.toContain(t('cashier.till_z_not_provided_notice'));
});

// THE OTHER HALF OF THE SAME DECISION: the block is PRESENT and its breakdown is not.
//
// On 25 Dec a response arrived with `supplier_payments: {count, total}` and no `suppliers`, and this
// component read `.length` off it. The API's type declares `suppliers` required, so the read looked
// safe and the payload disagreed - and the throw did not produce a wrong figure, it produced a page:
// the shell's boundary replaced the entire cashier screen with «تعذر عرض هذه الصفحة لأن رد الخادم لم
// يكن بالشكل المتوقع». One optional block, one whole screen.
//
// What the sheet must do: print the figure it has, and say as much of the note as the payload carried.
// Not 0 suppliers - that is a plausible number on a fiscal document and it would be filed as fact.
it('prints the supplier figure and a note without the breakdown when the breakdown is absent', () => {
  setI18nLocale('ar');
  const partial = {
    ...REPORT,
    supplier_payments: { count: 3, total: '120.00' },
  } as unknown as typeof REPORT;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(['till-z', 'b1', TILL.id], partial);
  client.setQueryData(['till-z-seal', 's1'], { session: { id: 's1' }, summary: {}, audit_seal: SEAL });
  const markup = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <TillZReport branchId="b1" tills={[TILL]} sessionTillId={TILL.id} currency="EGP" />
    </QueryClientProvider>,
  );
  // The figure is the sheet's, and it is printed.
  expect(markup).toContain('120.00');
  // The note says what the payload carried, and no number it did not carry.
  expect(markup).toContain(t('cashier.supplier_payments_note_no_suppliers', { count: '3' }).slice(0, 12));
  expect(markup).not.toContain('undefined');
  // The control: with the breakdown present the same sheet carries the full note and not the short one.
  const whole = render();
  expect(whole).toContain(t('cashier.supplier_payments_note', { count: '0', suppliers: '0' }).slice(0, 12));
  expect(whole).not.toContain(t('cashier.supplier_payments_note_no_suppliers', { count: '3' }).slice(0, 12));
});

// AND THE THIRD ARM: a REQUIRED block that is malformed still fails loudly.
//
// The two arms above are about what the sheet does with a payload that is missing something it can
// do without. This one is the other half of that decision: when something the sheet cannot compute
// without is malformed, the sheet must NOT print a plausible figure. A fiscal document that quietly
// prints 0.00 for a figure nobody sent is worse than a screen that refuses, because the paper is
// filed as fact and the number is not.
//
// The error path is the shell's boundary - the same one that showed «تعذر عرض هذه الصفحة لأن رد
// الخادم لم يكن بالشكل المتوقع» on 25 Dec. Here it is measured at the component: rendering throws
// instead of producing a sheet.
it('fails loudly when a required block is malformed instead of printing a plausible number', () => {
  setI18nLocale('ar');
  const malformed = { ...REPORT, sessions: null } as unknown as typeof REPORT;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(['till-z', 'b1', TILL.id], malformed);
  client.setQueryData(['till-z-seal', 's1'], { session: { id: 's1' }, summary: {}, audit_seal: SEAL });

  expect(() =>
    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TillZReport branchId="b1" tills={[TILL]} sessionTillId={TILL.id} currency="EGP" />
      </QueryClientProvider>,
    ),
  ).toThrow();

  // The control: the same render with the block present produces a sheet, so the throw above is the
  // payload's doing and not a component that never renders.
  expect(render().length).toBeGreaterThan(1000);
});

// Optional artifact for the manual visual check (Chrome at 80mm):
// PHARMAOS_RENDER_OUT=<path> vitest run.
afterAll(() => {
  const out = process.env.PHARMAOS_RENDER_OUT;
  if (!out) return;
  setI18nLocale('ar');
  writeFileSync(out, render());
});

describe('till Z report, rendered headless', () => {
  it('renders the Arabic dictionary with no raw keys', () => {
    setI18nLocale('ar');
    const markup = render();

    expect(markup).toContain(t('cashier.till_z_title'));
    expect(markup).toContain(t('cashier.till_z_print'));
    expect(markup).not.toMatch(/cashier\.till_[a-z_]+/);
  });

  it('prints the counter numbers and the audit seal on the 80mm block', () => {
    setI18nLocale('ar');
    const markup = render();

    const printBlock = markup.slice(markup.indexOf('receipt-print'));
    expect(printBlock).toContain('till-z-print');
    expect(printBlock).toContain('250.00');
    // The drawer number the API computed, printed as given — and NOT the
    // cash+card sum a reader might expect.
    expect(printBlock).toContain('370.00');
    expect(printBlock).not.toContain('350.00');
    // The seal is the last line on paper: position + full hash, isolated LTR.
    expect(printBlock).toContain('4242');
    expect(printBlock).toContain('a'.repeat(64));
    expect(printBlock).toContain('dir="ltr"');
  });

  it('prints a drawer block whose visible lines add up to the expected cash', () => {
    setI18nLocale('ar');
    const markup = render();
    const block = markup.slice(markup.indexOf('till-z-drawer'));

    const rows = [...block.matchAll(/<tr[^>]*>(.*?)<\/tr>/gs)]
      .map((row) => {
        const cells = row[1] ?? '';
        return {
          label: /<th[^>]*>(.*?)<\/th>/s.exec(cells)?.[1] ?? '',
          // THE CELL PRINTS MONEY, so it carries grouping and its unit: "1,200.00 ج.م". The assertion is that the
          // lines ADD UP, so the number is read out of the cell rather than Number() taking the whole string - which
          // returned NaN for every row and made the block look empty. Digits, separators and a leading minus only.
          // THE CELL PRINTS MONEY, so it carries grouping and its unit: "1,200.00 ج.م". Number() on the whole string
          // is NaN, and so is stripping non-digits, because the unit's own dot survives and leaves "100.00.". The
          // assertion is that the lines ADD UP, so the FIRST numeric run is what the cell is asked for and the unit
          // is ignored. Arabic-Indic digits are folded to ASCII first, because formatMoney can print either.
          value: (() => {
            const cell = (/<td[^>]*>(.*?)<\/td>/s.exec(cells)?.[1] ?? '')
              .replace(/<[^>]*>/g, '')
              .replace(/[\u0660-\u0669]/g, (d) => String('٠١٢٣٤٥٦٧٨٩'.indexOf(d)))
              .replace(/\u2212/g, '-');
            const run = /-?\d[\d,]*(?:\.\d+)?/.exec(cell);
            return run ? Number(run[0].replace(/,/g, '')) : Number.NaN;
          })(),
        };
      })
      .filter((row) => Number.isFinite(row.value));

    // Five terms and the total — the equation, one line each.
    expect(rows).toHaveLength(6);
    const terms = rows.slice(0, -1);
    const total = rows[rows.length - 1];

    // What a cashier gets by adding the printed lines up. If a term is missing
    // or a term that is not drawer money sneaks in, this is where it shows.
    const signed = terms.reduce(
      (sum, term) => sum + (term.label.includes('\u2212') ? -term.value : term.value),
      0,
    );
    expect(signed).toBeCloseTo(total?.value ?? Number.NaN, 2);
    expect(total?.value).toBe(370);
    expect(total?.label).toContain(t('cashier.till_z_total'));

    // The opening float has to be one of the terms: money in the drawer that no
    // sale explains, and the line whose absence made the paper read as +100.
    const openingFloat = terms[0];
    expect(openingFloat?.label).toContain(t('cashier.opening_float'));
    expect(openingFloat?.value).toBe(100);

    // Card money is still on the paper, and said out loud to be outside the sum.
    expect(markup).toContain(t('cashier.till_z_not_in_drawer'));
    expect(markup).toContain('100.00');
  });

  it('says how many sessions belong to no counter instead of hiding them', () => {
    setI18nLocale('ar');
    const markup = render();

    expect(markup).toContain(t('cashier.till_z_unattributed', { n: counted(2, SHIFTS) }));
  });

  it('reaches the counter picker and the print button by keyboard, with a ring', () => {
    setI18nLocale('ar');
    const markup = render();

    const select = /<select[^>]*id="till-z-select"[^>]*>/.exec(markup)?.[0] ?? '';
    expect(select).toContain('id="till-z-select"');
    const printButton = /<button[^>]*>[^<]*طباعة التقرير/.exec(markup)?.[0] ?? '';
    expect(printButton).toContain('type="button"');
    expect(printButton).toMatch(/focus-visible:(?:outline-2|ring-2)/);
  });

  it('explains the empty state when the branch has no counters', () => {
    setI18nLocale('ar');
    const markup = render([]);

    expect(markup).toContain(t('cashier.till_z_no_tills'));
    expect(markup).not.toContain('receipt-print');
  });
});
