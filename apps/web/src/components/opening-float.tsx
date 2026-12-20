'use client';

/**
 * رصيد بداية الوردية - the money that was already in the drawer when this shift opened.
 *
 * The figure comes from the open cash session itself (`opening_float` on
 * getCurrentCashSession), because that field is the shift's own float. It is NOT taken from
 * the day's Z report: `opening_float_total` there sums every session the till ran today, so
 * with a morning and an evening shift it would be both shifts' floats added together, shown
 * as though it were this one's. It is NOT derived from sales either - a sale cannot explain
 * money that was in the drawer before the first one.
 *
 * Every state that is not "a sourced figure" says so in Arabic. There is no fallback number
 * here: no open shift, a failed request, or a branch we cannot ask about each render their own
 * sentence. A wrong opening float is worse than a blank, because a cashier reconciles the
 * drawer against it at the end of the shift.
 */
import { useQuery } from '@tanstack/react-query';

import { getCurrentCashSession } from '@/lib/api';
import { formatMoney } from '@/lib/format';
import { t } from '@/lib/i18n';

const SEPARATOR = '\u00b7';

export function OpeningFloat({
  branchId,
  currency,
  name,
}: {
  branchId: string;
  currency: string;
  /** Who is signed in. It rides on this line but is a different kind of fact: the float changes
   *  with the shift and can be unavailable, the name is fixed for the session. The separator and
   *  the muted weight keep the no-shift sentence from reading as though the name were the shift. */
  name: string;
}) {
  const sessionQuery = useQuery({
    queryKey: ['cash-session-current', branchId],
    queryFn: () => getCurrentCashSession(branchId),
    enabled: branchId.length > 0,
  });

  const session = sessionQuery.data?.session ?? null;
  const loading = branchId.length === 0 || sessionQuery.isPending;

  const hasValue = session !== null && !sessionQuery.isError && !loading;

  let body: React.ReactNode;
  if (loading) {
    body = <span className="text-[var(--text-muted)]">{t('home.opening_float.loading')}</span>;
  } else if (sessionQuery.isError) {
    body = <span className="text-danger">{t('home.opening_float.error')}</span>;
  } else if (session === null) {
    body = <span className="text-[var(--text-muted)]">{t('home.opening_float.no_shift')}</span>;
  } else {
    body = (
      <span
        data-opening-float-value=""
        className="font-semibold tabular-nums whitespace-nowrap text-ink"
      >
        {formatMoney(session.opening_float, currency)}
      </span>
    );
  }

  return (
    <p
      data-opening-float=""
      aria-live="polite"
      className="flex flex-wrap items-center justify-center gap-2 text-sm text-[var(--text-muted)]"
    >
      {/* The label explains a NUMBER. With no number there is nothing for it to explain, and a
          label followed by a sentence reads aloud as one run-on phrase - so the no-shift state is
          the sentence alone, with the name still beside it. */}
      {hasValue ? <span>{t('home.opening_float.label')}</span> : null}
      {body}
      {name ? (
        <>
          <span aria-hidden className="text-[var(--text-faint)]">
            {SEPARATOR}
          </span>
          <span data-opening-float-user="" className="text-[var(--text-muted)]">
            {name}
          </span>
        </>
      ) : null}
    </p>
  );
}
