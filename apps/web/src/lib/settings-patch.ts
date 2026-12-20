import type { BranchSettings } from '@/lib/api';

/**
 * What the settings form holds, and what a save is allowed to say.
 *
 * The form is seeded from the GET and posted back to the same row. Since 42f744a3 the API
 * reads an explicit `null` as "clear this field" and an absent key as "leave it alone", so
 * the screen has to distinguish three intentions that used to collapse into one string:
 *
 *   - untouched  - the person did not go near the field: send nothing;
 *   - cleared    - the person emptied a field that had a value: send null;
 *   - set        - the person typed something: send it.
 *
 * The defect this exists for: the form was seeded from BLANK and posted in full, so every
 * field the GET did not hand back went to the server as an empty value. Before the null
 * semantics that was cosmetic (the service skipped None); after them it is data loss - a
 * person changes one field, presses save, and wipes the rest.
 *
 * The form's own shape: every field the row carries, as the input holds it. The discount
 * rate arrives as a number and is edited in a text input, so the form keeps it as text and
 * converts on the way out - one field, two representations, one conversion.
 */
export type SettingsForm = Omit<BranchSettings, 'id' | 'branch_id' | 'max_discount_percent'> & {
  max_discount_percent: string;
};

/** A PATCH body: only the keys this save is actually about. */
export type SettingsPatch = Record<string, string | number | boolean | null>;

/**
 * Columns that cannot hold NULL. An emptied one is never sent as a clear: the API answers a
 * null on these with a 422 naming the field, and the browser's own `required` stops the
 * empty case before the request is made. Listing them here keeps a future nullable column
 * from being guessed at.
 */
const NOT_NULLABLE = new Set<keyof SettingsForm>([
  'pharmacy_name',
  'eta_enrolled',
  'paper_size',
  'show_pharmacist_signature',
  'show_qr_code',
  'max_discount_percent',
]);

/** '' and null are the same intention - "nothing here" - so a field cannot be "changed"
 *  by clearing what was already empty. */
const intent = (value: string | boolean | null): string | boolean | null =>
  value === '' ? null : value;

/**
 * The discount rate: text in the input, a decimal on the row. An emptied field is 0, not a
 * clear - the column is NOT NULL and 0 is this product's "no self-service discount".
 * Compared as numbers so 10 and 10.0 are not a change.
 */
function rateChanged(form: string, baseline: string): boolean {
  const parse = (text: string) => {
    const trimmed = text.trim();
    return trimmed === '' ? 0 : Number(trimmed);
  };
  const a = parse(form);
  const b = parse(baseline);
  if (Number.isFinite(a) && Number.isFinite(b)) return a !== b;
  return form.trim() !== baseline.trim();
}

/**
 * The body a save may send: the fields whose value the person actually changed, and nothing
 * else. An empty object means there is nothing to save, and the screen says so rather than
 * sending a request that cannot change anything.
 */
export function settingsPatch(form: SettingsForm, baseline: SettingsForm): SettingsPatch {
  const patch: SettingsPatch = {};
  for (const key of Object.keys(form) as (keyof SettingsForm)[]) {
    if (key === 'max_discount_percent') {
      if (!rateChanged(form.max_discount_percent, baseline.max_discount_percent)) continue;
      const trimmed = form.max_discount_percent.trim();
      patch[key] = trimmed === '' ? 0 : trimmed;
      continue;
    }
    const value = form[key];
    const before = baseline[key];
    if (intent(value) === intent(before)) continue;
    // A field the person emptied means "clear", which the API spells as an explicit null.
    patch[key] = NOT_NULLABLE.has(key) ? value : intent(value);
  }
  return patch;
}

/** Whether a save has anything to send. The Save control's enabled state reads this, so a
 *  button that cannot act says so by being disabled rather than by doing nothing. */
export function hasChanges(form: SettingsForm, baseline: SettingsForm): boolean {
  return Object.keys(settingsPatch(form, baseline)).length > 0;
}
