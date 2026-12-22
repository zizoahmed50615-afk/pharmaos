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
export function operationCount(n: number): string {
  const form = n === 1 ? 'one' : n === 2 ? 'two' : n >= 3 && n <= 10 ? 'few' : 'many';
  return `${n} ${t(`analytics.operations.${form}`)}`;
}
