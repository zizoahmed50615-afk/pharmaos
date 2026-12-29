'use client';

import { cn } from '@pharmaos/ui';
import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query';

import { getCounterCount } from '@/lib/api';
import { t } from '@/lib/i18n';
import { type CounterDef, counterDisplay, counterPath } from '@/lib/home-counters';

/**
 * One dashboard counter badge (plan item 18).
 *
 * It owns no rule of its own: the number it shows, the dash while a read is in
 * flight, and the decision to show nothing at all when a read failed come from
 * counterDisplay in home-counters.ts. That is what keeps a stale number off the
 * screen when the endpoint is missing or erroring — the badge disappears rather
 * than keeping yesterday's count.
 */
export function CounterBadge({
  counter,
  branchId,
  enabled = true,
}: {
  counter: CounterDef;
  /** The branch the dashboard is showing. Empty until the branch list resolves;
   *  a counter is branch data, so there is nothing to ask for until then. */
  branchId: string;
  enabled?: boolean;
}) {
  // Two reasons not to read: the badge is switched off, or the API serves no
  // such path. The second one is the honest state for a counter with nothing
  // behind it — see the `served` note in home-counters.ts.
  const reading = enabled && counter.served && branchId.length > 0;
  const query = useQuery({
    queryKey: ['counter', counter.key, branchId],
    queryFn: () => getCounterCount(counterPath(counter, branchId)),
    enabled: reading,
    retry: 1,
    staleTime: 30_000,
  });

  const display = counterDisplay({
    enabled: reading,
    status: query.status === 'pending' ? 'loading' : query.status,
    value: query.data ?? null,
  });
  if (display.kind === 'hidden') return null;

  // THE PALETTE COLOURS WERE THE DEFECT, not a shortcut: bg-red-100 and text-red-900 are
  // Tailwind's own values and do not change when [data-theme='dark'] does, so in dark mode a
  // pale red pill carried near-black digits. These are the three theme pairs the design system
  // already declares for the same meanings - danger, primary, warning - and they invert with
  // the theme like every other surface.
  // A ZERO IS NOT A WARNING (scorer, r24: «منتهية الصلاحية 0» was a pale pink chip with a red
  // digit, and «نواقص الأصناف 0» kept the amber of the 3, so on the empty branch - the frame that
  // exists to show three zeros - the loudest ink on the page pointed at three nothings). Severity
  // colour is for a count above zero; at zero the chip is neutral ink and still shows a real 0.
  const isZero = display.kind === 'value' && display.text === '0';
  const tone = isZero
    ? 'bg-transparent text-[var(--text-muted)]'
    : counter.tone === 'red'
      ? 'bg-danger-soft text-danger-ink'
      : counter.tone === 'blue'
        ? 'bg-primary-50 text-primary-700'
        : 'bg-warning-soft text-warning-ink';

  // NEUTRAL UNTIL THE NUMBER ARRIVES. Both non-answers are drawn in the page's own ink rather
  // than in the counter's severity colour: a red dash or a red question mark on the expired
  // counter says "urgent" about a count nobody has read.
  if (display.kind === 'pending') {
    return (
      <span
        data-counter={counter.key}
        data-counter-state="pending"
        aria-label={t('home.counter_pending')}
        className="inline-flex h-3.5 w-5 items-center justify-center rounded-[3px] bg-[var(--border)]"
      />
    );
  }
  if (display.kind === 'unknown') {
    return (
      <span
        data-counter={counter.key}
        data-counter-state="unknown"
        aria-label={t('home.counter_unreadable')}
        title={t('home.counter_unreadable')}
        className="inline-flex min-w-6 items-center justify-center rounded-full border border-[var(--text-faint)] px-1.5 text-2xs font-semibold text-[var(--text-muted)]"
      >
        ؟
      </span>
    );
  }

  return (
    <span
      data-counter={counter.key}
      data-counter-state="value"
      className={cn(
        // THE SAME SHAPE CARRIES THE SAME BOUNDARY. This chip is a Badge in all but name, and the
        // Badge primitive's ring is what keeps a soft fill legible on a card in both themes. A fill
        // that separates from its panel by 1.20:1 cannot also be the only thing saying "state".
        'inline-flex min-w-6 items-center justify-center rounded-full border-2 border-[var(--border-control)] px-1.5 text-2xs font-semibold',
        tone,
      )}
    >
      {display.text}
    </span>
  );
}

/**
 * ONE LINE AND ONE RETRY FOR A CARD'S COUNTERS.
 *
 * Three counters on one card would otherwise carry three retries, and a reader with three
 * retry buttons has to guess whether they are the same failure. The queries here are the same
 * cache entries the badges read (same keys), so invalidating them re-runs every badge on the
 * card at once and the line disappears when they answer.
 */
export function CountersNotice({
  counters,
  branchId,
}: {
  counters: ReadonlyArray<CounterDef>;
  branchId: string;
}) {
  const client = useQueryClient();
  const results = useQueries({
    queries: counters.map((counter) => ({
      queryKey: ['counter', counter.key, branchId],
      queryFn: () => getCounterCount(counterPath(counter, branchId)),
      enabled: counter.served && branchId.length > 0,
      retry: 1,
      staleTime: 30_000,
    })),
  });
  if (!results.some((result) => result.status === 'error')) return null;
  return (
    <p
      data-home-counters-failed=""
      role="alert"
      className="flex items-center gap-2 border-b border-[var(--border)] px-4 py-1.5 text-xs text-[var(--text-muted)]"
    >
      <span>{t('home.counters_unreadable')}</span>
      <button
        type="button"
        onClick={() => {
          for (const counter of counters) {
            void client.invalidateQueries({ queryKey: ['counter', counter.key, branchId] });
          }
        }}
        className="inline-flex min-h-11 shrink-0 items-center rounded-[var(--radius-sm)] border border-[var(--border)] px-3 font-semibold text-[var(--text)] underline underline-offset-2 focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:outline-none"
      >
        {t('shell.retry')}
      </button>
    </p>
  );
}
