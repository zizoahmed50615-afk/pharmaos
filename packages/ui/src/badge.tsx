import { cva, type VariantProps } from 'class-variance-authority';
import * as React from 'react';

import { cn } from './cn';

// A BADGE IS A SHAPE, NOT A FILL. The neutral tone was `bg-surface`, which is slate-50 on a white row in
// light - visible - and identical to the card surface in dark, so the «نفدت» pill on the batches tab
// disappeared entirely while its neighbours kept their colour. A state expressed only as a fill
// disappears the moment the fill matches its parent, and the fix is not a different fill: it is a boundary
// that is 3:1 against BOTH the page and the card, in both themes. That boundary is --border-status
// (#66768a light, 4.44:1 on --surface; #6e809e dark), declared apart from --border-control because a
// grouping and a target must not share a value - and a shared value is a coupling, not a coincidence.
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
  'inline-flex items-center gap-1.5 rounded-full border-2 border-[var(--border-status)] px-2.5 py-0.5 text-xs font-medium',
  {
    variants: {
      tone: {
        neutral: 'bg-surface text-ink',
        success: 'bg-success-soft text-success-ink',
        warning: 'bg-warning-soft text-warning-ink',
        // SEVERITY HAS TO SURVIVE GREYSCALE, SO DANGER CARRIES WEIGHT AND A THICKER RING, NOT A LOUDER
        // HUE. check-state-hierarchy measured the dark theme inverting - danger ink 10.22:1 against its
        // own ground where warning ink measures 11.13:1 - so the more severe state read SOFTER than the
        // less severe one. Raising danger's ink would have made the ratio true and kept the hierarchy
        // dependent on hue, which is the thing that fails when a report is printed in black and white or
        // read on a bad monitor. So the difference is carried where greyscale cannot erase it: a heavier
        // weight and a thicker ring, both of which survive the conversion.
        //
        // THE GATE CANNOT SEE THIS AND SAYS SO in its own header ("AREA, WEIGHT, ICONS, POSITION ... None
        // of that is measured here"), which is why the inversion is recorded in that gate's ratchet with
        // this reason, and why check:badge-severity-guard below fails if the weight or the ring goes.
        danger: 'bg-danger-soft text-danger-ink font-semibold border-[3px]',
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
