'use client';

import type { ReactNode } from 'react';

import { Card, CardContent } from './card';
import { cn } from './cn';

/**
 * A row of figures, compact on a phone and carded from `sm` up.
 *
 * WHY THIS EXISTS: reports and inventory each grew their own KPI card, and by the time the phone
 * captures were read the reports screen was five screens of scroll at 390 and seven at 320. Two
 * full-width cards per figure is most of that length on a screen whose job is to be read at a
 * glance. The two local cards also disagreed: one reserved two lines for its label so six captions
 * did not put their figures on two baselines, the other did not; one stepped its figure down when
 * the row's longest value needed it, the other had no way to.
 *
 * WHAT IT KEEPS FROM BOTH, because those were measurements rather than shapes:
 * - the label reserves two lines from `sm` up (six captions, one baseline);
 * - the figure takes `lg` when the row's longest value needs it (`size`), chosen by the row rather
 *   than per tile, so one number never sits on a different baseline than its neighbours;
 * - `sub` says what a total is made of, and stays visible on a phone: a card that shows a total and
 *   no composition asks the reader to trust arithmetic they cannot check.
 *
 * `state` is the figure's own condition - positive, negative, neutral - and it is deliberately not
 * called `tone`: the two cards this replaces meant two different things by that word, one a state
 * colour and one a severity. A figure is good, bad, or neither; that is the one thing this means.
 */
export type StatState = 'neutral' | 'positive' | 'negative';

/**
 * MONEY IS NOT A STRING, AND THE FORMATTER IS NOT REIMPLEMENTED HERE.
 *
 * A figure whose unit is optional is a figure that will eventually print without one - it happened
 * on four screens in one night, all written after the formatter existed. So a money figure declares
 * its currency in the type and this component renders it.
 *
 * It does NOT format the digits itself: `Intl.NumberFormat(..., { style: 'currency' })` would need
 * no app dependency and would look like the cheap answer, but the `ج.م` suffix, the grouping and the
 * piastre handling are one decision in this product and they live in one function. A second
 * formatter agrees today and diverges the first time one of them learns a rounding rule.
 *
 * So the app registers its formatter once. AND IF NONE IS REGISTERED THIS THROWS: a hidden
 * dependency that renders a wrong number silently is worse than one that fails loudly at the first
 * render, naming the component.
 *
 * UPGRADE PATH, when a second component needs this: a `<StatMoneyProvider formatter={...}>` at the
 * app root, with tests rendering their own provider. One consumer does not justify a provider.
 */
let moneyFormatter: ((amount: string | number, currency: string) => string) | null = null;

export function setMoneyFormatter(fn: (amount: string | number, currency: string) => string): void {
  moneyFormatter = fn;
}

export function StatRow({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div
      className={cn(
        // Below sm the figures are one per line and read across rather than down: label on the
        // inline start, value on the inline end. From 380px two fit side by side, and the old
        // six-across grid returns at lg.
        'grid grid-cols-1 gap-2 min-[380px]:grid-cols-2 sm:grid-cols-3 sm:gap-3 lg:grid-cols-6',
        className,
      )}
    >
      {children}
    </div>
  );
}

type CommonProps = {
  label: string;
  state?: StatState;
  /** What the number is made of, when it is a sum of things the reader can see separately. */
  sub?: string;
  /** Chosen by the row from its longest value, never per tile. */
  size?: 'xl' | 'lg';
  className?: string;
};

export function Stat(
  props:
    | ({ money: { amount: string | number; currency: string }; value?: never } & CommonProps)
    | ({ value: string; money?: never } & CommonProps),
) {
  const { label, state = 'neutral', sub, size = 'xl', className } = props;
  let value: string;
  if (props.money) {
    if (!moneyFormatter) {
      throw new Error(
        'Stat: a money figure was rendered before any formatter was registered. Call setMoneyFormatter(formatMoney) at the app root; rendering the amount as a string here would be the weak contract wearing the strong one\'s clothes.',
      );
    }
    value = moneyFormatter(props.money.amount, props.money.currency);
  } else {
    value = props.value;
  }
  const color =
    state === 'positive' ? 'text-success-ink' : state === 'negative' ? 'text-danger' : 'text-ink';
  return (
    <Card className={className}>
      <CardContent className="flex items-baseline justify-between gap-3 p-3 sm:block sm:space-y-1 sm:pt-5">
        <div className="min-w-0 text-xs text-ink-muted sm:min-h-10">{label}</div>
        <div
          className={cn(
            'shrink-0 font-semibold tabular-nums',
            size === 'lg' ? 'text-lg' : 'text-2xl',
            color,
          )}
        >
          {value}
        </div>
        {sub && <div className="mt-1 text-xs text-ink-faint sm:mt-0">{sub}</div>}
      </CardContent>
    </Card>
  );
}
