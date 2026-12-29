'use client';

import { useEffect, useRef, type ReactNode } from 'react';

import { cn } from './cn';
import { Icon } from './icon';

/**
 * The search control.
 *
 * Two screens had hand-rolled it and drifted: the dashboard carried a magnifier
 * and a key hint, the catalogue carried a bare rectangle with a placeholder, and
 * the same job looked like two different products. A design system that lets a
 * screen write its own search box will not hold, so the box lives here and the
 * two modes below are the only two shapes the product needs.
 *
 * - `palette`: the field is an affordance, not an editor. Focusing or clicking it
 *   hands the caret to the one command palette the shell already has, and the key
 *   legend is printed rather than hidden in a title, because a search box that
 *   silently opens something else does not read as a search box.
 * - `submit`: an ordinary field in a form. Enter submits, the parent owns the
 *   value, and no key hint is shown because there is no global key to show.
 *
 *   TYPING IS ALSO THE ACT. It used to be submit-only, and on a phone there is no visible submit
 *   control: a pharmacist typed a medicine, waited, and the list did not move, which says the
 *   medicine is not stocked. So a submit field now submits itself after a short pause in typing,
 *   and Enter still works for anyone who presses it - the two are the same act, one of them just
 *   does not need to be learned.
 *
 *   A pause and not every keystroke: three characters would otherwise send three queries, and the
 *   slowest answer could land last and show results for a prefix the reader has already left. The
 *   caller keys its cache on the value it submitted, so a late answer for an old value lands in
 *   its own entry rather than on top of the current list - the display always follows the value
 *   in the box, whatever order the answers arrive in.
 *
 * The magnifier is the first DOM child, which puts it on the inline start in both
 * directions: in Arabic the leading icon is the rightmost, and an icon that
 * arrives after the input lands on the wrong side.
 */
export function SearchField({
  mode,
  value,
  onChange,
  onSubmit,
  onActivate,
  placeholder,
  label,
  keyHint,
  autoFocus,
  className,
  children,
}: {
  mode: 'palette' | 'submit';
  value?: string;
  onChange?: (value: string) => void;
  onSubmit?: () => void;
  onActivate?: () => void;
  placeholder: string;
  /** Accessible name. A placeholder is a hint, never a name. */
  label: string;
  keyHint?: string;
  autoFocus?: boolean;
  className?: string;
  children?: ReactNode;
}) {
  const lastSubmitted = useRef(value ?? '');
  // The submit callback in a ref: callers pass an inline arrow, so its identity changes on every
  // render. Depending on it would restart the pause on any unrelated render and, on a busy screen,
  // never let the pause finish - the field would look debounced and never submit at all.
  const submitRef = useRef(onSubmit);
  submitRef.current = onSubmit;
  useEffect(() => {
    if (mode !== 'submit') return;
    const next = value ?? '';
    if (next === lastSubmitted.current) return;
    const timer = setTimeout(() => {
      lastSubmitted.current = next;
      submitRef.current?.();
    }, 280);
    return () => clearTimeout(timer);
  }, [mode, value]);

  const field = (
    <div
      data-search-field={mode}
      className={cn(
        // THE FOCUS INDICATOR IS A RING, NOT A BORDER COLOUR CHANGE. The input inside carries
        // `focus:outline-none`, so before this the ONLY cue that the field had focus was its 1px border
        // going from #e2e8f0 to primary-500 - invisible at a glance and gone entirely for a keyboard user
        // moving through a form. WCAG 2.4.7 asks for a visible focus indicator; a colour change on the
        // resting boundary is not one. The ring is drawn on the wrapper because the input is transparent.
        'flex w-full items-center gap-3 rounded-[var(--radius-lg)] border border-[var(--border-control)] bg-[var(--panel)] px-4 py-0 text-sm shadow-sm',
        'focus-within:border-primary-500 focus-within:ring-2 focus-within:ring-primary-500',
        className,
      )}
    >
      <Icon name="search" size={18} className="shrink-0" />
      <input
        type="search"
        aria-label={label}
        value={value}
        onChange={(event) => onChange?.(event.target.value)}
        onFocus={mode === 'palette' ? onActivate : undefined}
        onClick={mode === 'palette' ? onActivate : undefined}
        placeholder={placeholder}
        autoFocus={autoFocus}
        className="min-h-11 min-w-0 flex-1 bg-transparent py-1 text-start text-sm text-[var(--text)] placeholder:text-ink-faint focus:outline-none"
      />
      {keyHint ? (
        // A key legend, not copy: the keys the palette answers to.
        <span aria-hidden className="hidden shrink-0 text-xs sm:block">
          {keyHint}
        </span>
      ) : null}
      {children}
    </div>
  );

  if (mode === 'submit') {
    return (
      <form
        onSubmit={(event) => {
          event.preventDefault();
          onSubmit?.();
        }}
      >
        {field}
      </form>
    );
  }

  return field;
}
