import { cva, type VariantProps } from 'class-variance-authority';
import * as React from 'react';

import { cn } from './cn';

// A BADGE IS A SHAPE, NOT A FILL. The neutral tone was `bg-surface`, which is slate-50 on a white row in
// light - visible - and identical to the card surface in dark, so the «نفدت» pill on the batches tab
// disappeared entirely while its neighbours kept their colour. A state expressed only as a fill
// disappears the moment the fill matches its parent, and the fix is not a different fill: it is a boundary
// that is 3:1 against BOTH the page and the card, in both themes, which is what --border-control is for
// (#82909f light, 3.26:1; #5b6b85 dark, 3.28:1).
//
// THE RING IS TWO PIXELS BECAUSE OF THE SCREEN, NOT THE TOKEN. The token measures 3.28:1, and a 1px ring
// drawn from it measures 2.92:1 at 1x - never the token's value, because a 1px stroke on a box whose edge
// falls between device pixels is spread across two columns. Measured in Chrome at device scale 1, five
// offsets: 1px -> 2.92:1 best column, 1.5px -> 2.92:1 (Chrome rounds border widths to whole device pixels,
// so 1.5 is silently 1), 2px -> 3.28:1 with two full columns at every offset. In the batches modal the
// same 1px ring measured 1.78:1 on the «نفدت» pill, which is the pill this whole comment is about.
// A stroke of two device pixels is the smallest one that always lands a full column, so the ring a
// pharmacist on a 1x screen sees is the ring the token promised.
const badgeVariants = cva(
  'inline-flex items-center gap-1.5 rounded-full border-2 border-[var(--border-control)] px-2.5 py-0.5 text-xs font-medium',
  {
    variants: {
      tone: {
        neutral: 'bg-surface text-ink',
        success: 'bg-success-soft text-success-ink',
        warning: 'bg-warning-soft text-warning-ink',
        danger: 'bg-danger-soft text-danger-ink',
        primary: 'bg-primary-50 text-primary-700',
      },
    },
    defaultVariants: { tone: 'neutral' },
  },
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, tone, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ tone }), className)} {...props} />;
}
