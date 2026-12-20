import * as React from 'react';

import { cn } from './cn';

export type InputProps = React.InputHTMLAttributes<HTMLInputElement>;

export const Input = React.forwardRef<HTMLInputElement, InputProps>(
  ({ className, ...props }, ref) => (
    <input
      ref={ref}
      className={cn(
        // --control-h-md (44px): single-line fields align with default buttons.
        'flex h-[var(--control-h-md)] w-full rounded-[var(--radius-md)] border border-border-control bg-panel px-3 text-sm',
        'placeholder:text-ink-faint',
        // THE FOCUS INDICATOR IS AN OUTLINE ON `:focus`, WITH AN OFFSET, AND BOTH PARTS ARE MEASUREMENTS.
        //
        // `:focus` rather than `:focus-visible`, because `:focus-visible` is the browser's guess and a field is
        // the one control a dialog opens onto. Measured on the POS pay dialog with the ring on `:focus-visible`,
        // 390 and 1440, light and dark, three arrival paths - the dialog's own .focus(), a real Tab back onto
        // the field, a real tap on it: every one painted a ring in Chrome, because a text field matches
        // `:focus-visible` even when it is clicked. So this is hardening for the engines where the heuristic
        // differs, not a fix for a field that was drawing nothing.
        //
        // An outline with an offset rather than a box-shadow ring, so the gap between the field's border and
        // the ring is transparent and therefore the real backdrop on any surface. Same mechanism as Button.
        'focus:outline-2 focus:outline-offset-2 focus:outline-primary-500',
        'disabled:cursor-not-allowed disabled:opacity-60',
        className,
      )}
      {...props}
    />
  ),
);
Input.displayName = 'Input';
