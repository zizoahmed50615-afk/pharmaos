/**
 * THE TRACE PANEL, RENDERED WITH THE FIELDS REMOVED RATHER THAN EMPTY.
 *
 * The night a lot is recalled, this panel is what a pharmacy reads. check:nested-reads flagged five nested
 * reads in it (`data.totals.walk_in`, `data.totals.invoices`, `data.batches.length`, `data.batches.map`,
 * `data.invoices.length`), and the fix hoists them into locals with an explicit default - which is a guard
 * only if the screen still renders when the server leaves the field out. A guard nobody has removed the
 * field for is a guard nobody has tested, so this test deletes `totals`, `batches` and `invoices` from the
 * payload entirely and asserts the panel renders and says the sentence the screen chose.
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

import { setI18nLocale, t } from '@/lib/i18n';

const PAYLOAD_MISSING_FIELDS = {
  batch: { id: 'b1', batch_number: 'LOT-2291', expiry_date: null, status: 'active', on_hand: '0' },
};

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
    traceLot: vi.fn(async () => PAYLOAD_MISSING_FIELDS),
  };
});

import { BatchTracePanel } from './page';

function renderWith(payload: unknown): string {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(['lot-trace', 'branch-1', 'LOT-2291'], payload);
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <BatchTracePanel branchId="branch-1" lotNumber="LOT-2291" onClose={() => {}} />
    </QueryClientProvider>,
  );
}

describe('the trace panel when the payload leaves fields out', () => {
  it('renders instead of throwing, and says no unit was sold', () => {
    setI18nLocale('ar');
    const html = renderWith(PAYLOAD_MISSING_FIELDS);
    expect(html).toContain(t('inventory.trace_none_sales'));
    // The header is what prints the counts, so a zero is visible rather than blank.
    expect(html).toContain(t('inventory.trace_header_all_named', { invoices: '0' }));
  });

  it('still renders a payload that carries every field', () => {
    setI18nLocale('ar');
    const html = renderWith({
      batch: PAYLOAD_MISSING_FIELDS.batch,
      batches: [
        { ...PAYLOAD_MISSING_FIELDS.batch, id: 'b1' },
        { ...PAYLOAD_MISSING_FIELDS.batch, id: 'b2' },
      ],
      invoices: [],
      totals: { batches: 2, invoices: 0, with_customer: 0, walk_in: 0 },
    });
    expect(html).toContain(t('inventory.trace_batches'));
    expect(html).toContain(t('inventory.trace_none_sales'));
  });
});
