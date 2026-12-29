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

/**
 * THE MAP IS GONE, THE SWITCH IS THE POINT (2026-12-23). This file used to hold `KEY_BY_DOMAIN` and
 * one `t(key)` whose argument came out of it. Every enum key was reachable and none read as dead, but
 * the call itself was a key nothing could follow: check-i18n reported `t(key)` here as unverifiable,
 * and the line was left visible rather than whitelisted. That kept the i18n row red, and a red row
 * cannot report anything else - including the eight API error codes that had no sentence at all.
 *
 * A declaration in i18n-dynamic-keys.ts would have turned the row green by admitting a blind spot, and
 * a green row that means "we do not look there" is worse than a red one that means "we know". Written
 * out, each entry names its own key at its own call site, so a renamed key is a gate failure here
 * instead of a raw key on a screen.
 *
 * The behaviour is unchanged: a value this build has no word for still falls back to the value itself,
 * and a missing value still renders an em dash. The old `word === key ? value : word` test is gone on
 * purpose - it existed because the key could be wrong in a way nobody could see, and a static key the
 * dictionary lacks is now a red gate rather than a screen. No entry was reached by a key built from a
 * variable: the twelve keys below are named nowhere else in the tree, and every enumLabel() call site
 * passes its domain as a literal.
 */
export function enumLabel(domain: string, value: string | null | undefined): string {
  if (!value) return '—';
  switch (domain) {
    case 'payment_method':
      switch (value) {
        case 'cash':
          return t('enum.payment_method.cash');
        case 'card':
          return t('enum.payment_method.card');
        case 'credit':
          return t('enum.payment_method.credit');
        case 'store_credit':
          return t('enum.payment_method.store_credit');
        default:
          return value;
      }
    case 'invoice_status':
      switch (value) {
        case 'completed':
          return t('enum.invoice_status.completed');
        case 'voided':
          return t('enum.invoice_status.voided');
        case 'returned':
          return t('enum.invoice_status.returned');
        case 'open':
          return t('enum.invoice_status.open');
        case 'paid':
          return t('enum.invoice_status.paid');
        // THE INVOICES TABLE'S CHECK ALLOWS TWO VALUES, completed AND cancelled. This switch had no
        // word for the second one, so a cancelled invoice's badge would have fallen back to the code
        // itself - which is what the customer record was doing through a template key.
        case 'cancelled':
          return t('enum.invoice_status.cancelled');
        default:
          return value;
      }
    case 'ledger_entry_type':
      switch (value) {
        case 'sale':
          return t('enum.ledger_entry_type.sale');
        case 'return':
          return t('enum.ledger_entry_type.return');
        case 'payment':
          return t('enum.ledger_entry_type.payment');
        default:
          return value;
      }
    // THE CUSTOMER RECORD'S OWN FOUR. Each of these used to be a key built at the call site - the
    // namespace, a dot and the row's status, glued into a template - which no author can see fail: the
    // dictionary answered the template itself and the badge printed the raw key in Latin inside an
    // Arabic sentence. Written out, each value names its own key here, so a value this build has no
    // word for is visible at the call site instead of hidden behind a template.
    //
    // The invoice status is NOT here: it is `invoice_status` above, the same reader the analytics
    // drill uses for the same column. The three `customers.invoice_status_*` keys it replaced named
    // `refunded` and `void`, which the invoices table's CHECK has never allowed, and had no word for
    // `cancelled`, which it does.
    case 'clinical_flag_severity':
      switch (value) {
        case 'mild':
          return t('customers.profile.severity_mild');
        case 'moderate':
          return t('customers.profile.severity_moderate');
        case 'severe':
          return t('customers.profile.severity_severe');
        default:
          return value;
      }
    case 'customer_rx_status':
      switch (value) {
        case 'pending':
          return t('customers.rx_status_pending');
        case 'partially_fulfilled':
          return t('customers.rx_status_partially_fulfilled');
        case 'fulfilled':
          return t('customers.rx_status_fulfilled');
        case 'expired':
          return t('customers.rx_status_expired');
        case 'cancelled':
          return t('customers.rx_status_cancelled');
        default:
          return value;
      }
    case 'customer_ledger_entry':
      switch (value) {
        case 'credit_sale':
          return t('customers.ledger_credit_sale');
        case 'collection':
          return t('customers.ledger_collection');
        case 'return_relief':
          return t('customers.ledger_return_relief');
        default:
          return value;
      }
    case 'customer_points_txn':
      switch (value) {
        case 'earn':
          return t('customers.txn_earn');
        case 'adjust':
          return t('customers.txn_adjust');
        case 'redeem':
          return t('customers.txn_redeem');
        case 'return_reversal':
          return t('customers.txn_return_reversal');
        default:
          return value;
      }
    default:
      return value;
  }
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
