import { cva, type VariantProps } from 'class-variance-authority';
import * as React from 'react';

import { cn } from './cn';

export const buttonVariants = cva(
  'inline-flex items-center justify-center gap-2 rounded-[var(--radius-md)] text-sm font-semibold ' +
    // THE FOCUS INDICATOR IS AN OUTLINE WITH AN OFFSET, WHICH IS THE ONLY FORM WHOSE GAP IS THE BACKDROP ITSELF.
    //
    // A ring that hugs a filled control is not an indicator, it is a slightly lighter edge: measured on the pay
    // dialog's «إتمام بيع», rgb(37, 99, 235) against a rgb(29, 78, 216) fill with no gap. A box-shadow offset
    // fixes that but has to name a colour for the gap, and the gap has to be whatever is behind the control -
    // --panel inside a dialog, --surface on a bare page, which differ in light (#ffffff against #f8fafc). An
    // outline with outline-offset paints the ring outside the border box and leaves the offset band
    // TRANSPARENT, so the gap is the backdrop on every surface, in every theme, with no token to get wrong.
    // Radius follows the border, and the outline takes no part in layout, so the 4px clearance to a neighbour
    // at 390 is unchanged.
    'transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-500 ' +
    'disabled:pointer-events-none disabled:opacity-60',
  {
    variants: {
      variant: {
        primary:
          // A disabled primary used to be a fill with no border and no shadow, which on a
          // white card is 1.05:1 - the control disappeared and the only sign of it was
          // the absence of something. Disabled text is exempt from the contrast rule;
          // a disabled object is not exempt from being visible, so it keeps an edge.
          'bg-primary-600 text-[var(--on-primary)] hover:bg-[var(--primary-fill-hover)] shadow-sm disabled:border disabled:border-border disabled:bg-surface disabled:text-ink-faint disabled:shadow-none disabled:opacity-100',
        outline:
          'border border-border-control bg-panel text-ink hover:bg-primary-50 hover:text-primary-700 shadow-xs',
        danger: 'bg-danger text-on-danger hover:opacity-90 shadow-sm',
        ghost: 'text-ink hover:bg-primary-50 hover:text-primary-700',
      },
      size: {
        // Heights come from the --control-h-* tokens (globals.css) — never
        // hardcode px here. sm 36px stays the dense/table floor (wave UX-1
        // raised it from h-8); md 44px is the default control height so
        // buttons and single-line fields align inside one row; lg 48px is
        // reserved for page-level primary actions.
        sm: 'h-[var(--control-h-sm)] px-3',
        md: 'h-[var(--control-h-md)] px-4',
        lg: 'h-[var(--control-h-lg)] px-6 text-base',
      },
    },
    defaultVariants: { variant: 'primary', size: 'md' },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {}

/**
 * The fill a disabled button actually gets.
 *
 * The variant strings carry both `bg-primary-600` and `disabled:bg-surface`, and
 * on a real disabled button the plain utility wins: measured three ways, the
 * button kept its saturated fill and only its label faded, which gave the
 * product's most important control 1.41:1 and made a disabled button look
 * enabled. Rather than win a cascade argument with more selectors, the fill is
 * chosen in JavaScript when the button is disabled - one class or the other,
 * never both, so there is nothing for the cascade to decide.
 */
const DISABLED_FILL = 'bg-surface text-ink-faint shadow-none';

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, type, disabled, ...props }, ref) => (
    <button
      ref={ref}
      type={type ?? 'button'}
      disabled={disabled}
      className={cn(
        buttonVariants({ variant, size }),
        // tailwind-merge drops the variant's bg-* when the disabled fill is
        // passed after it, so exactly one background class reaches the element
        // and the cascade has nothing to decide.
        disabled && DISABLED_FILL,
        className,
      )}
      {...props}
    />
  ),
);
Button.displayName = 'Button';
