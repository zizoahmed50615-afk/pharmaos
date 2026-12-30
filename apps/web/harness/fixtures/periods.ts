/**
 * THE PERIOD SCREEN (plan ٥.٣), which had no fixture and therefore no frame.
 *
 * The screen's whole argument is that a month is signed, not computed: the unclosed list leads, the
 * table carries the twelve months beside it, and the close dialog re-reads the month it is about to
 * sign. So the fixture is shaped to make those three claims visible at once - two months holding
 * expenses that nobody signed, and ten months behind them where eight are signed and two are open.
 *
 * THE NUMBERS ARE DERIVED FROM THE LIST, NOT CHOSEN TWICE. `unclosed[].expenses_total` and the same
 * month's row in `periods[]` are the same figure, because the screen prints the row's own total in
 * both places and a fixture that disagreed with itself would render a frame arguing with its own
 * arithmetic. `periods-fixture.test.ts` asserts the agreement.
 *
 * `open_drawers` is zero on every row: the close dialog disables its sign button while a drawer in
 * that month is still open, and the state that shows that refusal sets the count itself rather than
 * putting it on the default, so the default frame is the one a pharmacy signs.
 */
import type { PeriodList } from '@/lib/api';

const months = [
  { period_id: 'p2026-12', period_start: '2026-12-01', period_end: '2026-12-31', status: 'open' as const, closed_at: null, closed_by: null, expenses_total: '12546.00', expenses_count: 5, open_drawers: 0 },
  { period_id: 'p2026-11', period_start: '2026-11-01', period_end: '2026-11-30', status: 'open' as const, closed_at: null, closed_by: null, expenses_total: '3180.50', expenses_count: 2, open_drawers: 0 },
  { period_id: 'p2026-10', period_start: '2026-10-01', period_end: '2026-10-31', status: 'closed' as const, closed_at: '2026-11-02 09:14', closed_by: 'سارة محمد', expenses_total: '9420.00', expenses_count: 4, open_drawers: 0 },
  { period_id: 'p2026-09', period_start: '2026-09-01', period_end: '2026-09-30', status: 'closed' as const, closed_at: '2026-10-01 08:40', closed_by: 'سارة محمد', expenses_total: '8100.25', expenses_count: 3, open_drawers: 0 },
  { period_id: 'p2026-08', period_start: '2026-08-01', period_end: '2026-08-31', status: 'closed' as const, closed_at: '2026-09-01 08:05', closed_by: 'حسن محمود', expenses_total: '7640.00', expenses_count: 6, open_drawers: 0 },
  { period_id: 'p2026-07', period_start: '2026-07-01', period_end: '2026-07-31', status: 'closed' as const, closed_at: '2026-08-01 08:12', closed_by: 'حسن محمود', expenses_total: '6990.75', expenses_count: 2, open_drawers: 0 },
  { period_id: 'p2026-06', period_start: '2026-06-01', period_end: '2026-06-30', status: 'closed' as const, closed_at: '2026-07-01 08:30', closed_by: 'سارة محمد', expenses_total: '10230.00', expenses_count: 7, open_drawers: 0 },
  { period_id: 'p2026-05', period_start: '2026-05-01', period_end: '2026-05-31', status: 'closed' as const, closed_at: '2026-06-01 08:00', closed_by: 'سارة محمد', expenses_total: '5475.50', expenses_count: 3, open_drawers: 0 },
  { period_id: 'p2026-04', period_start: '2026-04-01', period_end: '2026-04-30', status: 'closed' as const, closed_at: '2026-05-01 08:20', closed_by: 'حسن محمود', expenses_total: '4890.00', expenses_count: 2, open_drawers: 0 },
  { period_id: 'p2026-03', period_start: '2026-03-01', period_end: '2026-03-31', status: 'closed' as const, closed_at: '2026-04-01 08:10', closed_by: 'سارة محمد', expenses_total: '6120.00', expenses_count: 4, open_drawers: 0 },
  { period_id: 'p2026-02', period_start: '2026-02-01', period_end: '2026-02-28', status: 'closed' as const, closed_at: '2026-03-01 08:15', closed_by: 'حسن محمود', expenses_total: '3980.00', expenses_count: 1, open_drawers: 0 },
  { period_id: 'p2026-01', period_start: '2026-01-01', period_end: '2026-01-31', status: 'closed' as const, closed_at: '2026-02-01 08:00', closed_by: 'سارة محمد', expenses_total: '4410.00', expenses_count: 2, open_drawers: 0 },
];

const unclosed = months.filter((m) => m.status === 'open');

export const periodsFixtures: Record<string, unknown> = {
  '/api/v1/finance/periods': {
    success: true,
    data: { today: '2026-12-30', unclosed, periods: months } satisfies PeriodList,
  } satisfies { success: true; data: PeriodList },
};
