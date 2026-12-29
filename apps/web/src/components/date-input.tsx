'use client';

import { DayFirstDateInput, type DayFirstDateInputProps } from '@pharmaos/ui';

import { useLocaleStore } from '@/lib/locale-store';

/**
 * The product's date field: DD/MM/YYYY, day first, whatever the browser thinks.
 *
 * ADOPTED 2026-12-18 from the reports lane, which found the defect and proved the fix: a native
 * `<input type="date">` renders in the BROWSER's locale, not the document's, so an Egyptian pharmacy on
 * an Arabic screen was reading 12/18/2026 - and 01/02 is a coin flip between January 2nd and February 1st.
 * The replacement takes an ISO `yyyy-mm-dd` in and out, formats day-first, refuses 31/02 and month 13,
 * restores the value on blur so the box never claims a period the report is not showing, reads a pasted
 * ISO before falling back to day-first, and renders as an isolated LTR island (dir="ltr" +
 * unicode-bidi:isolate) so a run of digits and slashes cannot reorder inside Arabic text.
 *
 * THIS WRAPPER KEEPS THE OLD PROP SHAPE ON PURPOSE. Twenty-two call sites pass `value` and `onChange`
 * with a DOM event; changing them all would be twenty-two chances to introduce a defect in the same
 * commit that removes one. So the event is synthesised here, once, and the call sites are untouched.
 */
export type DateInputProps = Omit<DayFirstDateInputProps, 'value' | 'onValueChange' | 'locale'> & {
  /** ISO `yyyy-mm-dd`, or '' for no date - the same shape the API takes. */
  value: string;
  /** Called with a DOM-shaped event whose `target.value` is the ISO date, as the old field did. */
  onChange?: (event: { target: { value: string } }) => void;
  locale?: 'ar' | 'en';
};

export function DateInput({ value, onChange, locale, ...rest }: DateInputProps) {
  const activeLocale = useLocaleStore((s) => s.locale);
  return (
    <DayFirstDateInput
      {...rest}
      locale={locale ?? activeLocale}
      value={value ?? ''}
      onValueChange={(iso) => onChange?.({ target: { value: iso } })}
    />
  );
}

export {
  DateFormatHint,
  DayFirstDateInput,
  parseDayFirst,
  toDayFirstDisplay,
  DATE_FORMAT_HINT_AR,
  DATE_FORMAT_HINT_LTR,
  LRM,
  bidiDatePlaceholder,
  parseIsoInput,
} from '@pharmaos/ui';
