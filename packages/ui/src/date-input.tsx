import * as React from 'react';

import { cn } from './cn';

/**
 * BiDi-safe date input (PharmaOS UX — Arabic RTL-first).
 *
 * Problem: inside `dir="rtl"` containers the Unicode Bidirectional Algorithm
 * reorders neutral characters (`/`, `-`) mixed with Latin format tokens
 * (`yyyy/mm/dd`) and Arabic words, so placeholders/hints render corrupted
 * (e.g. `yyyy/رهش/موى` instead of `yyyy/mm/dd`).
 *
 * Fix applied here (works identically on web + Electron/Chromium):
 * - The <input> itself is ALWAYS isolated LTR (`dir="ltr"` +
 *   `unicode-bidi: isolate`). The ISO value (`yyyy-mm-dd`) is inherently LTR.
 * - Latin placeholders are prefixed with LEFT-TO-RIGHT MARK (`\u200E`).
 * - A global `.bidi-date-input` CSS companion (see apps/web globals.css)
 *   forces `::placeholder` + WebKit datetime segments to LTR/isolate.
 * - Native `type="date"` ignores `placeholder` in Chrome/Edge/Safari, so any
 *   human-readable format hint must be rendered OUTSIDE the input with
 *   `<bdi dir="ltr">` (see `DateFormatHint` below) — never as raw mixed text.
 *
 * Outer RTL layout is untouched: wrap <DateInput/> in your normal RTL
 * <label>/<div>; only the input box is LTR-isolated.
 */

export const LRM = '\u200E';

/** Canonical LTR format hint (Gregorian, ISO-style with slashes). */
export const DATE_FORMAT_HINT_LTR = 'yyyy/mm/dd' as const;

/** Localized Arabic format hint — pure RTL words, slashes resolve to RTL. */
export const DATE_FORMAT_HINT_AR = 'السنة/الشهر/اليوم' as const;

/**
 * Make a placeholder string safe to render inside an LTR-isolated input.
 * - Latin-containing placeholders get an LRM prefix so leading neutrals and
 *   the first strong-LTR run anchor correctly even if inherited dir is RTL.
 * - Pure Arabic placeholders are returned unchanged (RLM/LRM would corrupt
 *   their single RTL run).
 * - Idempotent: an existing leading LRM/RLM is not duplicated.
 */
export function bidiDatePlaceholder(format: string): string {
  if (!format) return format;
  const first = format.charAt(0);
  if (first === LRM || first === '\u200F') return format;
  // Latin letters or digits => needs LTR anchoring.
  if (/[A-Za-z0-9]/.test(format)) return `${LRM}${format}`;
  return format;
}

export type DateInputProps = Omit<
  React.InputHTMLAttributes<HTMLInputElement>,
  'type' | 'children'
> & {
  /**
   * Native date (default) keeps OS picker + a11y. `text` is a fallback for
   * manual `yyyy/mm/dd` entry where the native picker is unavailable.
   * @default 'date'
   */
  inputType?: 'date' | 'text';
  /**
   * Locale of the surrounding UI. Only affects the DEFAULT hint/placeholder:
   * 'ar' => `السنة/الشهر/اليوم`, 'en' => `yyyy/mm/dd`.
   * An explicit `placeholder` prop always wins.
   * @default 'ar'
   */
  locale?: 'ar' | 'en';
};

const DEFAULT_HINT: Record<NonNullable<DateInputProps['locale']>, string> = {
  ar: DATE_FORMAT_HINT_AR,
  en: DATE_FORMAT_HINT_LTR,
};

export const DateInput = React.forwardRef<HTMLInputElement, DateInputProps>(
  (
    {
      className,
      inputType = 'date',
      locale = 'ar',
      placeholder,
      style,
      dir = 'ltr',
      lang,
      ...props
    },
    ref,
  ) => {
    // Native date inputs ignore `placeholder` in Chromium/WebKit — still pass
    // a BiDi-safe value through for engines that DO show it (Firefox) and for
    // the `text` fallback mode where the placeholder is the format guide.
    const rawPlaceholder = placeholder ?? (inputType === 'text' ? DEFAULT_HINT[locale] : undefined);
    const safePlaceholder =
      rawPlaceholder !== undefined ? bidiDatePlaceholder(rawPlaceholder) : undefined;

    // DAY FIRST, EVERYWHERE. A native date input renders its segments in the language of the
    // element, and with no lang it takes the document's - which is a bare 'ar' or 'en' with no
    // region, so Chromium falls back to its own default and a person in Cairo is taught
    // mm/dd/yyyy by a placeholder they cannot change. The market reads 12/05 as 12 May, so the
    // element names a day-first region and every date field in the app inherits it.
    const segmentLang = lang ?? (locale === 'ar' ? 'ar-EG' : 'en-GB');
    return (
      <input
        ref={ref}
        type={inputType}
        dir={dir}
        lang={segmentLang}
        placeholder={safePlaceholder}
        data-bidi-date="true"
        // Inline isolation: survives even where globals.css is not loaded
        // (Electron setup wizard, print contexts). The class adds the
        // ::placeholder + ::-webkit-datetime-edit companions.
        style={{ direction: 'ltr', unicodeBidi: 'isolate', ...style }}
        className={cn(
          'bidi-date-input',
          // --control-h-md (44px): matches Input and default buttons.
          'flex h-[var(--control-h-md)] w-full rounded-[var(--radius-md)] border border-border-control bg-panel px-3 text-sm',
          'placeholder:text-ink-faint',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500',
          'disabled:cursor-not-allowed disabled:opacity-60',
          // Dates are numeric — tabular figures keep segments aligned.
          'numeric',
          className,
        )}
        {...props}
      />
    );
  },
);
DateInput.displayName = 'DateInput';

/**
 * Isolated format hint to render next to/under a date field.
 * Uses <bdi dir="ltr"> so `yyyy/mm/dd` never reorders inside RTL labels,
 * and renders Arabic hints as a single RTL run.
 *
 * @example
 * <Label>من تاريخ <DateFormatHint /></Label>
 */
export function DateFormatHint({
  locale = 'en',
  className,
}: {
  locale?: 'ar' | 'en';
  className?: string;
}) {
  const text = locale === 'ar' ? DATE_FORMAT_HINT_AR : `${LRM}${DATE_FORMAT_HINT_LTR}`;
  return (
    <bdi dir={locale === 'ar' ? 'rtl' : 'ltr'} className={cn('bidi-isolate', className)}>
      {text}
    </bdi>
  );
}

/**
 * DAY-FIRST DATE FIELD - a controlled field that always reads DD/MM/YYYY.
 *
 * Why this exists, and why it is not `lang` on a native input: `<input type="date">` draws its
 * segments in a locale the BROWSER decides. Setting `lang="ar-EG"` on the element helps in some
 * engines and does nothing in others, and headless Chromium ignores it entirely - so the same
 * build shows "18/12/2026" in one browser and "12/18/2026" in another, and 12/05 is either 12 May
 * or 5 December with no way for the reader to tell. In a market that writes day first, that is a
 * date that is plausibly wrong, which is worse than a date that looks broken.
 *
 * So the display is ours: the field renders text as DD/MM/YYYY, the caller keeps the ISO value
 * (`yyyy-mm-dd`, the same value the native input produced and the same value the API takes), and
 * the browser's locale stops mattering. Typing digits forms the slashes; a date that does not
 * exist is refused rather than passed on; leaving the field with an unparseable value restores the
 * last real one, so the box never claims a period the report is not showing.
 */
export type DayFirstDateInputProps = Omit<
  React.InputHTMLAttributes<HTMLInputElement>,
  'type' | 'value' | 'defaultValue' | 'onChange' | 'children'
> & {
  /** ISO `yyyy-mm-dd`, or '' for no date. */
  value: string;
  /** Called with ISO `yyyy-mm-dd`, or '' when the field is cleared. */
  onValueChange: (iso: string) => void;
  locale?: 'ar' | 'en';
};

const ISO_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

/** ISO -> the text a person reads. */
export function toDayFirstDisplay(iso: string): string {
  const m = ISO_RE.exec(iso ?? '');
  return m ? `${m[3]}/${m[2]}/${m[1]}` : '';
}

function daysInMonth(year: number, month: number): number {
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

/**
 * The text a person typed -> ISO, or null when it is not a real date.
 * Accepts digits with any separators ("18/12/2026", "18-12-2026", "18122026"),
 * and rejects the dates that look fine and are not: 31/02, month 13, day 0.
 */
export function parseDayFirst(text: string): string | null {
  const digits = (text ?? '').replace(/\D/g, '');
  if (digits.length !== 8) return null;
  const day = Number(digits.slice(0, 2));
  const month = Number(digits.slice(2, 4));
  const year = Number(digits.slice(4, 8));
  if (year < 1900 || year > 2999) return null;
  if (month < 1 || month > 12) return null;
  if (day < 1 || day > daysInMonth(year, month)) return null;
  return `${digits.slice(4, 8)}-${digits.slice(2, 4)}-${digits.slice(0, 2)}`;
}

/**
 * A pasted value that names its own order: `2026-12-18` (ISO, the API's and most exports'),
 * `2026/12/18`, or a day-first text with separators. Null when the text does not name one.
 */
export function parseIsoInput(text: string): string | null {
  const iso = /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/.exec((text ?? '').trim());
  if (!iso) return null;
  const year = Number(iso[1]);
  const month = Number(iso[2]);
  const day = Number(iso[3]);
  if (year < 1900 || year > 2999) return null;
  if (month < 1 || month > 12) return null;
  if (day < 1 || day > daysInMonth(year, month)) return null;
  return `${iso[1]}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

/** Digits -> the display text, slashes included as far as the digits go. */
function formDisplay(digits: string): string {
  const d = digits.slice(0, 8);
  if (d.length <= 2) return d;
  if (d.length <= 4) return `${d.slice(0, 2)}/${d.slice(2)}`;
  return `${d.slice(0, 2)}/${d.slice(2, 4)}/${d.slice(4)}`;
}

export const DayFirstDateInput = React.forwardRef<HTMLInputElement, DayFirstDateInputProps>(
  (
    {
      className,
      value,
      onValueChange,
      locale = 'ar',
      placeholder,
      style,
      onBlur,
      onKeyDown,
      ...props
    },
    ref,
  ) => {
    const [text, setText] = React.useState(() => toDayFirstDisplay(value));
    const lastGood = React.useRef(value);
    const [invalid, setInvalid] = React.useState(false);

    // The caller owns the value: when it changes from outside (a preset range, a reset), the text
    // follows. Typing inside the field does not fight this, because the caller only changes the
    // value once the typed text parses.
    React.useEffect(() => {
      setText(toDayFirstDisplay(value));
      lastGood.current = value;
      setInvalid(false);
    }, [value]);

    const commit = (raw: string) => {
      // A PASTED DATE ARRIVES IN WHATEVER ORDER THE SOURCE USED, and the source is usually not this
      // field: an ISO date from a lab export, a dd/mm/yyyy copied out of a message. Typing is
      // day-first by contract, but reading a pasted 2026-12-18 as day 20 of month 26 would refuse
      // a date the person can see is right. So an explicit order in the text wins over the default.
      const pastedIso = parseIsoInput(raw);
      if (pastedIso) {
        setText(toDayFirstDisplay(pastedIso));
        setInvalid(false);
        onValueChange(pastedIso);
        return;
      }
      const digits = raw.replace(/\D/g, '');
      const next = formDisplay(digits);
      setText(next);
      if (next === '') {
        setInvalid(false);
        onValueChange('');
        return;
      }
      const iso = parseDayFirst(next);
      setInvalid(iso === null);
      if (iso) onValueChange(iso);
    };

    return (
      <input
        ref={ref}
        {...props}
        type="text"
        inputMode="numeric"
        autoComplete="off"
        dir="ltr"
        lang={locale === 'ar' ? 'ar-EG' : 'en-GB'}
        placeholder={placeholder ?? bidiDatePlaceholder(DEFAULT_HINT[locale])}
        aria-invalid={invalid || undefined}
        data-bidi-date="true"
        data-day-first="true"
        value={text}
        onChange={(e) => commit(e.target.value)}
        onBlur={(e) => {
          // Leaving with something unreadable restores the last real date rather than leaving a
          // box that looks like a period the report is not using.
          if (text !== '' && parseDayFirst(text) === null)
            setText(toDayFirstDisplay(lastGood.current));
          onBlur?.(e);
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter') (e.currentTarget as HTMLInputElement).blur();
          onKeyDown?.(e);
        }}
        style={{ direction: 'ltr', unicodeBidi: 'isolate', ...style }}
        className={cn(
          'bidi-date-input',
          'flex h-[var(--control-h-md)] w-full rounded-[var(--radius-md)] border border-border-control bg-panel px-3 text-sm',
          'placeholder:text-ink-faint',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500',
          'disabled:cursor-not-allowed disabled:opacity-60',
          'numeric',
          invalid && 'border-danger',
          className,
        )}
      />
    );
  },
);
DayFirstDateInput.displayName = 'DayFirstDateInput';
