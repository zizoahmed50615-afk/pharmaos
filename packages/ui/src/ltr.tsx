'use client';

import type { ReactNode } from 'react';

import { cn } from './cn';

/**
 * A left-to-right run inside Arabic text: a number, a code, a date, a barcode.
 *
 * The Unicode bidi algorithm decides where a neutral character goes from the
 * paragraph's direction, so `#f1f5f9` written inside an Arabic sentence renders
 * as `f1f5f9#` - the hash is neutral, so it takes the right-to-left paragraph
 * direction and lands on the wrong side of the digits. The same thing happens to
 * a phone number with a leading +, an invoice number with a leading #, an ISO
 * date, and a price written with a currency symbol in front.
 *
 * `dir="ltr"` alone is not enough: it fixes the run's own order but still lets
 * the surrounding Arabic reorder around it. `unicode-bidi: isolate` gives the
 * run its own bidi context, so it neither borrows the paragraph's direction nor
 * leaks its own into the sentence. That pair is the whole primitive, and it is a
 * primitive so that a receipt, a stock label and a form field cannot each get it
 * half right.
 *
 * What reverses and what does not, the at-risk set, and the reading-order test
 * that catches a wrapper used the wrong way round: see `bidi.md` beside this
 * file.
 */
export function Ltr({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span
      dir="ltr"
      data-ltr-run=""
      className={cn('inline-block [unicode-bidi:isolate]', className)}
    >
      {children}
    </span>
  );
}
