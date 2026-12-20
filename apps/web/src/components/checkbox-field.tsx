'use client';

/**
 * A labelled checkbox, moved out of the settings page so the app-settings card
 * can use the same control (plan item 6). Behaviour is unchanged: the page's
 * own copy was lifted here verbatim rather than rewritten, so the settings
 * screen looks and behaves exactly as it did.
 */
export function Checkbox({
  label,
  checked,
  onChange,
  disabled,
  hint,
  id,
}: {
  label: string;
  checked: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
  /** The input's id. The label wraps the box, so the association holds without one - but a screen
   *  that draws one row per permission code needs a name for the row, and so does a test. */
  id?: string;
  /** A second, smaller string on the row - the permission code on /roles, where the API's own
   *  vocabulary has to stay visible. Rendered LTR: a code is an identifier, not Arabic prose. */
  hint?: string;
}) {
  return (
    // THE ROW IS THE TARGET. The box is 16x16 and always will be - a checkbox is a checkbox - but a
    // 22px row is what a thumb has to hit, and this screen had three of them at both widths (measured
    // on the production build: the label boxes were 351x22 at 1440 and 292x22 at 390). The row now
    // takes the product's own 44px control floor, so the pressed area is the row and not the glyph.
    // The type size is unchanged: the criterion is the pressed area, not the label.
    <label
      htmlFor={id}
      className="flex min-h-11 items-center gap-2 text-sm text-[var(--text)]"
    >
      {/* THE ROW IS THE TARGET, AND IT IS THE ONLY TARGET. The box is 16x16 and always will be - a
          checkbox is a checkbox - so the thing a thumb hits is the label around it, which takes the
          product's own floor (min-h-11). Padding on the input was tried first and does not exist:
          measured, the rule applied, box-sizing went to content-box, and the control still reported
          16x16 because a native checkbox ignores padding. What is left is the truth the gate has to
          model: a checkbox inside its own label is ONE target, and the row is it. */}
      <input
        id={id}
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        className="size-4 shrink-0"
      />
      <span className="min-w-0">{label}</span>
      {hint ? (
        <code className="ms-auto shrink-0 text-2xs text-ink-muted" dir="ltr">
          {hint}
        </code>
      ) : null}
    </label>
  );
}
