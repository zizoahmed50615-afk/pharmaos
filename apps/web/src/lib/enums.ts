/**
 * One place that turns an enum into a word.
 *
 * WHY THIS FILE EXISTS. Three screens independently rendered a database value into the Arabic DOM -
 * an invoice status badge that read `completed`, a payment table headed `cash`/`card`, a tender line
 * that read `cash: 90.00` - and each one was fixed by hand on its own page. A page that remembers is a
 * page; a shared reader is the product. Every enum the API sends to a screen is named here once, with
 * its wording in the i18n dictionary (this file holds the mapping, not the words), and a value with no
 * word falls back to itself so a new enum is visible rather than blank.
 *
 * `tools/design-rules/check-enum-in-dom.mjs` is the gate: it fails when a JSX expression renders one of
 * these fields straight from a row.
 */

import { t } from '@/lib/i18n';

const KEY_BY_DOMAIN: Record<string, Record<string, string>> = {
  payment_method: {
    cash: 'enum.payment_method.cash',
    card: 'enum.payment_method.card',
    credit: 'enum.payment_method.credit',
    store_credit: 'enum.payment_method.store_credit',
  },
  invoice_status: {
    completed: 'enum.invoice_status.completed',
    voided: 'enum.invoice_status.voided',
    returned: 'enum.invoice_status.returned',
    open: 'enum.invoice_status.open',
    paid: 'enum.invoice_status.paid',
  },
  ledger_entry_type: {
    sale: 'enum.ledger_entry_type.sale',
    return: 'enum.ledger_entry_type.return',
    payment: 'enum.ledger_entry_type.payment',
  },
};

/** The word for an enum value, or the value itself when this build has no word for it yet. */
export function enumLabel(domain: keyof typeof KEY_BY_DOMAIN | string, value: string | null | undefined): string {
  if (!value) return '—';
  const key = KEY_BY_DOMAIN[domain]?.[value];
  if (!key) return value;
  // t(key) HERE IS THE ONE CALL THIS FILE CANNOT MAKE VERIFIABLE, and it is left visible rather than
  // whitelisted. The key comes from KEY_BY_DOMAIN above, whose values are literals, so every enum key
  // is reachable and none of them reads as dead; what the gate cannot follow is the call itself. The
  // fix is a switch over domain and value with one literal t() per entry - about thirty lines that
  // duplicate the map above - and it belongs in the commit that also retires the map, not in this one.
  const word = t(key);
  return word === key ? value : word;
}

/**
 * A count of operations, with the Arabic number agreement the reader expects.
 *
 * WHY NOT ONE WORD. "3 صفحة" was wrong twice: صفحة is singular, and the thing counted is a row, not a
 * page. Arabic agrees with the number - 1 عملية, 2 عمليتان, 3-10 عمليات, 11+ عملية - so the count and
 * the noun are chosen together, here, rather than by whoever writes the next sentence.
 */
// THE FOUR FORMS, NAMED ONE BY ONE. This was `t(`analytics.operations.${form}`)`, and a key built by a
// template from a variable is a key nothing can check: check-i18n reported the t() call as
// unverifiable AND the four keys it builds as dead, which is the same defect counted twice. A map
// makes both ends visible - the gate sees four literals here and four keys in the dictionary, and the
// day one of them is renamed the gate says so instead of the screen rendering a raw key.
export function operationCount(n: number): string {
  const form = n === 1 ? 'one' : n === 2 ? 'two' : n >= 3 && n <= 10 ? 'few' : 'many';
  // A SWITCH OF LITERALS, not a map lookup. `t(MAP[form])` is still a call the gate cannot follow, and
  // declaring the pattern instead would be a whitelist: the four keys would be reachable by permission
  // rather than by proof. Written out, each form has its own literal call site and its own key, and a
  // renamed key is a gate failure here instead of a raw key on a screen.
  switch (form) {
    case 'one':
      return `${n} ${t('analytics.operations.one')}`;
    case 'two':
      return `${n} ${t('analytics.operations.two')}`;
    case 'few':
      return `${n} ${t('analytics.operations.few')}`;
    default:
      return `${n} ${t('analytics.operations.many')}`;
  }
}
