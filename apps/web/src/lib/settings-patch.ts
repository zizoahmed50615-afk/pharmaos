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
/**
 * The field labels this screen prints in front of a value, in both languages.
 *
 * A value that begins with its own label is the label committed into the field, not a value:
 * the 13 December receipts print «اسم الصيدلية PharmaOS» above the branch name because the
 * pharmacy-name field was saved holding the word «اسم الصيدلية» and then the name. The receipt
 * path strips the same labels before printing (receipt_service.strip_field_label), so paper is
 * already safe; this stops the screen from storing the label again.
 */
const LABEL_SEPARATORS = ' :-\t—–';

const FIELD_LABELS: Partial<Record<keyof SettingsForm, string[]>> = {
  pharmacy_name: ['اسم الصيدلية', 'Pharmacy name'],
  address: ['العنوان', 'Address'],
  license_number: ['ترخيص', 'Licence', 'License'],
};

/** A stored value with a leading field label removed. A value that is only its label becomes
 *  empty; a name that merely starts with the same word («صيدلية العنوان») is left alone. */
export function stripFieldLabel(key: keyof SettingsForm, value: string): string {
  const labels = FIELD_LABELS[key];
  if (!labels) return value;
  const text = value.trim();
  for (const label of labels) {
    if (text === label) return '';
    // The label alone, or the label and a separator. A name that merely begins with the same
    // letters («اسم الصيدليةالحديثة») keeps every letter: this runs over names.
    if (text.startsWith(label) && LABEL_SEPARATORS.includes(text.charAt(label.length))) {
      return text
        .slice(label.length)
        .replace(/^[\s:\-—–]+/, '')
        .trim();
    }
  }
  return text;
}

/** Fields whose whole content is their own label. The save refuses while any exist, because
 *  the only alternatives are storing the label again or silently clearing a required field. */
export function labelOnlyFields(form: SettingsForm): (keyof SettingsForm)[] {
  return (Object.keys(FIELD_LABELS) as (keyof SettingsForm)[]).filter(
    (key) =>
      stripFieldLabel(key, String(form[key] ?? '')) === '' && String(form[key] ?? '').trim() !== '',
  );
}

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
    const raw = form[key];
    const value = typeof raw === 'string' ? stripFieldLabel(key, raw) : raw;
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
