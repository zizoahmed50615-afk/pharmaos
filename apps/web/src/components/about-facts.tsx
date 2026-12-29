'use client';

import { Ltr } from '@pharmaos/ui';

/**
 * The two shapes every support fact on the about screen is drawn with.
 *
 * They live here rather than inside the page because the card has TWO branches that print the same
 * facts - the read that worked, and the read that failed - and the failure branch is its own
 * component (so it can be rendered and asserted on its own). A label/value pair that drifted between
 * the two branches would be the same fact drawn two ways on one screen, which is what the pair
 * exists to prevent.
 */

/**
 * LABEL AND VALUE STAY ON ONE LINE, NEXT TO EACH OTHER, AT EVERY WIDTH.
 *
 * The first version stacked them inside a two-column grid, which reads correctly at 390 where the gap
 * is small and wrongly at 1440: with the card's 768px, «الإصدار» sat at the far right of one half and
 * `1.1.0` at the far left of the next, ~350px apart, so the eye pairs the label with the *other* fact's
 * value. A support fact is read as "this is that", and a layout that separates the two by a third of a
 * screen is asking the reader to match them up. Inline, wrapping when the value is long, removes the
 * question instead of tuning the gap.
 */
export function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
      <dt className="text-xs text-ink-muted">{label}:</dt>
      <dd className="min-w-0 break-words text-sm font-medium text-ink">{children}</dd>
    </div>
  );
}

/** A machine value inside an LTR island: a code read down a phone line keeps its shape. */
export function Code({ children }: { children: React.ReactNode }) {
  return (
    <Ltr>
      <span className="select-all font-mono tabular-nums text-ink">{children}</span>
    </Ltr>
  );
}
