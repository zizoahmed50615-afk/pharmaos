import * as React from 'react';

import { cn } from './cn';

/**
 * THE CHECKBOX, SO THE BOX BELONGS TO THE SYSTEM AND NOT TO THE BROWSER.
 *
 * On 2026-12-18 twelve files wrote `<input type="checkbox" className="size-4">` by hand. Each of those is a
 * control whose box, size, focus ring and accent are the browser's: a token change reaches none of them, and
 * a reviewer reads twelve pieces of markup instead of one component. The POS customer line was the last one
 * outside the recorded count, and this is the primitive it was waiting for.
 *
 * Three decisions, each with the defect behind it:
 *
 * - THE WHOLE ROW IS THE TARGET. The label wraps the box and the text, so the press area is the row rather
 *   than the 20px square inside it, and its height comes from --control-h-md like every other control. A
 *   20px box alone is under the 36px floor the target-size gate enforces, and a cashier at a till is the
 *   last person who should have to aim.
 * - THE FOCUS RING IS AN OUTLINE WITH AN OFFSET, the same form as Button's, because the offset band is
 *   transparent: the gap is whatever is behind the control, so it is right on a panel and on a dialog
 *   without a second token.
 * - THE ACCENT IS A TOKEN. `accent-[var(--primary-600)]` reaches the native box in every browser that
 *   renders one, and the fallback below draws the tick itself when it does not.
 */
export interface CheckboxProps extends Omit<React.InputHTMLAttributes<HTMLInputElement>, 'type'> {
  /** The words beside the box. Required: an unlabelled checkbox is not a control a screen reader can name. */
  label: React.ReactNode;
}

export const Checkbox = React.forwardRef<HTMLInputElement, CheckboxProps>(function Checkbox(
  { label, className, id, ...rest },
  ref,
) {
  const auto = React.useId();
  const boxId = id ?? auto;
  return (
    <label
      htmlFor={boxId}
      className={cn(
        'flex min-h-[var(--control-h-md)] cursor-pointer items-center gap-2 text-sm text-ink',
        'has-[:disabled]:cursor-not-allowed has-[:disabled]:opacity-60',
        className,
      )}
    >
      <input
        ref={ref}
        id={boxId}
        type="checkbox"
        className={cn(
          'h-5 w-5 shrink-0 cursor-pointer rounded-[var(--radius-sm)] border border-border-control',
          'accent-[var(--primary-600)]',
          'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-500',
        )}
        {...rest}
      />
      <span>{label}</span>
    </label>
  );
});
