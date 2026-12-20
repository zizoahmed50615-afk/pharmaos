'use client';

import { useId } from 'react';

import { cn } from './cn';

/**
 * A form field: label, control, hint and error as one relationship.
 *
 * Every form in this app wrote that relationship by hand, and three of them put
 * `justify-between` between a label and its control, which in a right-to-left
 * layout pushes the label to one edge and the control to the other and reads as
 * two unrelated things. The defects that followed were all the same defect:
 * a label with no `htmlFor`, an error that a screen reader never announced, a
 * hint that vanished when the field was invalid.
 *
 * So the control is not passed as markup - it is a function that receives the
 * wiring it must have. A field cannot then be built without its label bound,
 * and `required`, `disabled`, `aria-invalid` and `aria-describedby` are decided
 * in one place instead of per screen.
 *
 * `numeric` is for the fields a pharmacy types numbers into - phone, barcode,
 * quantity, price. The value stays left-to-right inside the control while the
 * field itself stays on the inline start of the Arabic page, which is what a
 * barcode scanner and a phone keypad both expect.
 */
export type FieldControlProps = {
  id: string;
  'aria-describedby': string | undefined;
  'aria-invalid': true | undefined;
  'aria-required': true | undefined;
  disabled: boolean | undefined;
  required: boolean | undefined;
};

export function Field({
  label,
  hint,
  error,
  required,
  disabled,
  numeric,
  id,
  className,
  children,
}: {
  label: string;
  hint?: string;
  error?: string;
  required?: boolean;
  disabled?: boolean;
  numeric?: boolean;
  id?: string;
  className?: string;
  children: (control: FieldControlProps & { className: string }) => React.ReactNode;
}) {
  const autoId = useId();
  const fieldId = id ?? `field-${autoId}`;
  const hintId = hint ? `${fieldId}-hint` : undefined;
  const errorId = error ? `${fieldId}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(' ') || undefined;

  return (
    <div data-field="" className={cn('flex flex-col gap-1.5', className)}>
      <label htmlFor={fieldId} className="text-sm font-medium text-ink">
        {label}
        {required ? (
          <span aria-hidden className="text-danger">
            {' *'}
          </span>
        ) : null}
      </label>
      {children({
        id: fieldId,
        'aria-describedby': describedBy,
        'aria-invalid': error ? true : undefined,
        'aria-required': required ? true : undefined,
        disabled,
        required,
        // A numeric field once forced `direction: ltr` on the control, on the reasoning
        // that a barcode or a price reads left to right. That attribute was the defect:
        // it laid an Arabic placeholder out left to right, so the hint started at the
        // wrong end and its "2D" run came apart from the digits (POS serial field, both
        // widths). It was also doing nothing useful - digits and Latin are strong
        // left-to-right runs in bidi without it, and a bare input inheriting rtl from the
        // page resolves an Arabic placeholder right to left on its own. So the direction
        // is gone, the field inherits the page, its text sits on the inline start, and
        // `numeric` now means only what it says: ask for a numeric keyboard.
        className: 'text-start',
        ...(numeric ? { inputMode: 'decimal' as const } : {}),
      })}
      {hint ? (
        <p id={hintId} className="text-xs text-ink-muted">
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={errorId} role="alert" className="text-xs font-medium text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
}
