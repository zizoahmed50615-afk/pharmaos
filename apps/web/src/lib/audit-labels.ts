/**
 * The audit trail's vocabulary: stored action codes, families and metadata keys
 * mapped to the dictionary keys that name them in Arabic.
 *
 * The codes are the product's own (`pharmaos_api/audit.py` AuditAction), and the
 * registry is append-only in the data sense — a code that has ever been written is
 * never renamed. So this file is the one place the screen learns what a code MEANS,
 * and a code it does not know is shown as itself rather than dropped: an auditor
 * reading «عملية غير معروفة» with the code beside it can still search for it, which
 * is the difference between a gap and a blank.
 *
 * Kept out of the page so the render test and the screen read the same map, and so
 * a new action code has one place to be added instead of two.
 */

import { currencySymbol, formatMoney } from './format';
import { t } from './i18n';

/** Every action code the API can write, to the dictionary key that names it. */
export const ACTION_LABEL_KEYS: Record<string, string> = {
  'audit.exported': 'audit.action.audit.exported',
  'invoice.created': 'audit.action.invoice.created',
  'invoice.cancelled': 'audit.action.invoice.cancelled',
  'invoice.discount_applied': 'audit.action.invoice.discount_applied',
  'invoice.price_overridden': 'audit.action.invoice.price_overridden',
  'return.created': 'audit.action.return.created',
  'purchase_plan.recorded': 'audit.action.purchase_plan.recorded',
  'purchase_plan.decided': 'audit.action.purchase_plan.decided',
  'exchange.created': 'audit.action.exchange.created',
  'parked_sale.parked': 'audit.action.parked_sale.parked',
  'parked_sale.resumed': 'audit.action.parked_sale.resumed',
  'parked_sale.linked': 'audit.action.parked_sale.linked',
  'parked_sale.cancelled': 'audit.action.parked_sale.cancelled',
  'parked_sale.requeued': 'audit.action.parked_sale.requeued',
  'pos_draft.discarded': 'audit.action.pos_draft.discarded',
  'pos_draft.cleared_by_sale': 'audit.action.pos_draft.cleared_by_sale',
  'pos_draft.expired': 'audit.action.pos_draft.expired',
  'receivable.credit_sale': 'audit.action.receivable.credit_sale',
  'receivable.collected': 'audit.action.receivable.collected',
  'store_credit.issued': 'audit.action.store_credit.issued',
  'store_credit.spent': 'audit.action.store_credit.spent',
  'discount.approval_issued': 'audit.action.discount.approval_issued',
  'customer.credit_limit_changed': 'audit.action.customer.credit_limit_changed',
  'customer.branches_changed': 'audit.action.customer.branches_changed',
  'cash_session.movement': 'audit.action.cash_session.movement',
  'cash_session.opened': 'audit.action.cash_session.opened',
  'cash_session.closed': 'audit.action.cash_session.closed',
  'cash_session.discrepancy': 'audit.action.cash_session.discrepancy',
  'cash_drawer.pay_in': 'audit.action.cash_drawer.pay_in',
  'cash_drawer.pay_out': 'audit.action.cash_drawer.pay_out',
  'expense.deleted': 'audit.action.expense.deleted',
  'stock.adjusted': 'audit.action.stock.adjusted',
  'medication.deleted': 'audit.action.medication.deleted',
  'catalog.imported': 'audit.action.catalog.imported',
  'catalog.exported': 'audit.action.catalog.exported',
  'catalog.identity_updated': 'audit.action.catalog.identity_updated',
  'catalog.price_recorded': 'audit.action.catalog.price_recorded',
  'catalog.batch_staged': 'audit.action.catalog.batch_staged',
  'catalog.batch_reviewed': 'audit.action.catalog.batch_reviewed',
  'catalog.batch_approved': 'audit.action.catalog.batch_approved',
  'catalog.batch_released': 'audit.action.catalog.batch_released',
  'catalog.batch_rolled_back': 'audit.action.catalog.batch_rolled_back',
  'catalog.workbook_imported': 'audit.action.catalog.workbook_imported',
  'catalog.demo_stock_purged': 'audit.action.catalog.demo_stock_purged',
  'catalog.quarantine_accepted': 'audit.action.catalog.quarantine_accepted',
  'catalog.quarantine_linked': 'audit.action.catalog.quarantine_linked',
  'catalog.quarantine_rejected': 'audit.action.catalog.quarantine_rejected',
  'catalog.import_job_started': 'audit.action.catalog.import_job_started',
  'catalog.import_reversed': 'audit.action.catalog.import_reversed',
  'batch.quarantined': 'audit.action.batch.quarantined',
  'controlled_substance.dispensed': 'audit.action.controlled_substance.dispensed',
  'stocktake.created': 'audit.action.stocktake.created',
  'stocktake.count_recorded': 'audit.action.stocktake.count_recorded',
  'stocktake.submitted': 'audit.action.stocktake.submitted',
  'stocktake.approved': 'audit.action.stocktake.approved',
  'stocktake.cancelled': 'audit.action.stocktake.cancelled',
  'shortage.created': 'audit.action.shortage.created',
  'shortage.updated': 'audit.action.shortage.updated',
  'purchase_order.created': 'audit.action.purchase_order.created',
  'purchase_order.submitted': 'audit.action.purchase_order.submitted',
  'purchase_order.approved': 'audit.action.purchase_order.approved',
  'purchase_order.received': 'audit.action.purchase_order.received',
  'purchase_order.cancelled': 'audit.action.purchase_order.cancelled',
  'ereceipt.submitted': 'audit.action.ereceipt.submitted',
  'ereceipt.failed': 'audit.action.ereceipt.failed',
  'tt_event.reported': 'audit.action.tt_event.reported',
  'user.created': 'audit.action.user.created',
  'user.role_changed': 'audit.action.user.role_changed',
  'user.deactivated': 'audit.action.user.deactivated',
  'user.password_reset': 'audit.action.user.password_reset',
  'user.password_changed': 'audit.action.user.password_changed',
  'user.profile_changed': 'audit.action.user.profile_changed',
  'user.branches_changed': 'audit.action.user.branches_changed',
  'role.created': 'audit.action.role.created',
  'role.permissions_changed': 'audit.action.role.permissions_changed',
  'role.renamed': 'audit.action.role.renamed',
  'role.deleted': 'audit.action.role.deleted',
  'settings.changed': 'audit.action.settings.changed',
  'branch.created': 'audit.action.branch.created',
  'backup.created': 'audit.action.backup.created',
  'backup.restored': 'audit.action.backup.restored',
  'till.created': 'audit.action.till.created',
  'till.updated': 'audit.action.till.updated',
  'till.gateway_applied': 'audit.action.till.gateway_applied',
  'till.lan_access_changed': 'audit.action.till.lan_access_changed',
  'printer.test_printed': 'audit.action.printer.test_printed',
  'printer.test_confirmed': 'audit.action.printer.test_confirmed',
  'setup.completed': 'audit.action.setup.completed',
  'runtime.owner_role_fallback': 'audit.action.runtime.owner_role_fallback',
  'license.tamper_cleared': 'audit.action.license.tamper_cleared',
  'license.damaged_history_accepted': 'audit.action.license.damaged_history_accepted',
  'license.restored_history_accepted': 'audit.action.license.restored_history_accepted',
  'alert.acknowledged': 'audit.action.alert.acknowledged',
  'alert.resolved': 'audit.action.alert.resolved',
  'auth.login_failed': 'audit.action.auth.login_failed',
  'auth.login_locked': 'audit.action.auth.login_locked',
  'auth.totp_failed': 'audit.action.auth.totp_failed',
  'auth.recovery_code_used': 'audit.action.auth.recovery_code_used',
  'authz.denied': 'audit.action.authz.denied',
  'sync.conflict_resolved': 'audit.action.sync.conflict_resolved',
  'sync.failed': 'audit.action.sync.failed',
};

/** The filter's families, in the order the select lists them. */
export const FAMILY_ORDER: readonly string[] = [
  'sales',
  'money',
  'inventory',
  'purchases',
  'compliance',
  'people',
  'settings',
  'security',
  'sync',
  'other',
];

/** Family keys to their dictionary keys. The select and each row's badge read this,
 *  so the filter's wording and the row's wording cannot drift apart. */
export const FAMILY_LABEL_KEYS: Record<string, string> = {
  sales: 'audit.family.sales',
  money: 'audit.family.money',
  inventory: 'audit.family.inventory',
  purchases: 'audit.family.purchases',
  compliance: 'audit.family.compliance',
  people: 'audit.family.people',
  settings: 'audit.family.settings',
  security: 'audit.family.security',
  sync: 'audit.family.sync',
  other: 'audit.family.other',
};

/** The dictionary key for a family, with a known fallback: a family the API adds
 *  later renders as «أخرى» rather than as a raw key. */
export function familyLabelKey(family: string): string {
  return FAMILY_LABEL_KEYS[family] ?? 'audit.family.other';
}

/** Metadata keys the details block names in Arabic; anything else prints as its key. */
export const META_LABEL_KEYS: Record<string, string> = {
  reason: 'audit.meta.reason',
  reason_code: 'audit.meta.reason_code',
  status: 'audit.meta.status',
  to_status: 'audit.meta.to_status',
  invoice_id: 'audit.meta.invoice_id',
  invoice_number: 'audit.meta.invoice_number',
  return_number: 'audit.meta.return_number',
  po_number: 'audit.meta.po_number',
  line_count: 'audit.meta.line_count',
  lines: 'audit.meta.lines',
  quantity: 'audit.meta.quantity',
  total: 'audit.meta.total',
  amount: 'audit.meta.amount',
  currency_code: 'audit.meta.currency_code',
  balance_after: 'audit.meta.balance_after',
  batch_code: 'audit.meta.batch_code',
  batch_id: 'audit.meta.batch_id',
  medication_id: 'audit.meta.medication_id',
  customer_id: 'audit.meta.customer_id',
  name: 'audit.meta.name',
  username: 'audit.meta.username',
  target_username: 'audit.meta.target_username',
  role: 'audit.meta.role',
  code: 'audit.meta.code',
  scope: 'audit.meta.scope',
  source: 'audit.meta.source',
  document_type: 'audit.meta.document_type',
  event: 'audit.meta.event',
  outcome: 'audit.meta.outcome',
  result: 'audit.meta.result',
  decision: 'audit.meta.decision',
  error: 'audit.meta.error',
  note: 'audit.meta.note',
  file_name: 'audit.meta.file_name',
  path: 'audit.meta.path',
  host: 'audit.meta.host',
  port: 'audit.meta.port',
  client_address: 'audit.meta.client_address',
  till_id: 'audit.meta.till_id',
  session_type: 'audit.meta.session_type',
  failed_attempts: 'audit.meta.failed_attempts',
  eta_uuid: 'audit.meta.eta_uuid',
  self_approved: 'audit.meta.self_approved',
  simulated: 'audit.meta.simulated',
  side: 'audit.meta.side',
  sha256: 'audit.meta.sha256',
  size_bytes: 'audit.meta.size_bytes',
  branch_id: 'audit.meta.branch_id',
  entity: 'audit.meta.entity',
  fields: 'audit.meta.fields',
  facts: 'audit.meta.facts',
  rows: 'audit.meta.rows',
  // THE MONEY KEYS, NAMED. Every key on MONEY_META_KEYS below has a name here, and the test
  // beside this file holds that: a money line is the one line where a raw key looks least like a
  // label and most like a field, and it is the line the row above is compared against.
  discount_amount: 'audit.meta.discount_amount',
  discount: 'audit.meta.discount',
  refund_total: 'audit.meta.refund_total',
  refund_amount: 'audit.meta.refund_amount',
  price: 'audit.meta.price',
  new_price: 'audit.meta.new_price',
  old_price: 'audit.meta.old_price',
  credit_limit: 'audit.meta.credit_limit',
  cash_amount: 'audit.meta.cash_amount',
  paid: 'audit.meta.paid',
  due: 'audit.meta.due',
};

/**
 * THE KEYS WHOSE VALUE IS MONEY, copied from the API's own list.
 *
 * `apps/api/src/pharmaos_api/services/audit_query_service.py` decides which metadata key
 * becomes a row's `amount`, and it decides with `MONEY_KEYS`. The row above the expansion
 * prints that figure through `formatMoney`, with its unit; the expansion printed the same
 * stored values as bare strings, so one entry said «37.50 ج.م» on its row and «37.50» two
 * lines under it. Two notations for one amount on one screen is how a reader stops trusting
 * both. The list lives here as well as there because the screen formats metadata, and the
 * two lists are held equal by `audit-labels.test.ts` reading the API's file - a copy that
 * drifts is the defect, and a test is cheaper than a reader noticing.
 */
export const MONEY_META_KEYS: readonly string[] = [
  'total',
  'amount',
  'refund_total',
  'refund_amount',
  'discount_amount',
  'discount',
  'price',
  'new_price',
  'old_price',
  'balance_after',
  'credit_limit',
  'cash_amount',
  'paid',
  'due',
];

/** Whether a metadata key holds money, and so is printed with its unit. */
export function isMoneyMetaKey(name: string): boolean {
  return MONEY_META_KEYS.includes(name);
}

/**
 * THE LABEL FOR A KEY NOBODY HAS NAMED.
 *
 * An unknown key used to print as itself in the label position - «discount_amount 37.50»
 * beside «العملة EGP» - so a database column sat where every other line had the product's
 * own words, and a reader who does not know the schema learned nothing from the one field
 * the writer had bothered to record. The fix is not to guess what the key means: a
 * confident wrong label on a ledger is worse than an honest vague one. It is to say what
 * the line is - an extra field - and keep the key as its value, where a raw identifier is
 * a fact and not a translation that failed.
 */
export const META_UNKNOWN_LABEL_KEY = 'audit.meta.unknown';

/** The dictionary key that names a metadata key, or null when the product has no name for it. */
export function metaLabelKey(name: string): string | null {
  return META_LABEL_KEYS[name] ?? null;
}

/** The metadata keys whose value is a currency code rather than a figure. */
export function isCurrencyMetaKey(name: string): boolean {
  return name === 'currency_code' || name === 'currency';
}

/**
 * A CURRENCY CODE IS A FACT THE PRODUCT ALREADY HAS A WORD FOR.
 *
 * The details block printed «العملة EGP» beside two amounts reading «37.50 ج.م»: the same
 * currency, twice, in two languages, one of them a stored code. That is the discriminator the
 * screen is held to - a token the product has a word for, printed instead of the word, is the
 * defect; a token that IS the data (an invoice number, an entity id) is not. A currency is not
 * an opaque identifier: «ج.م» is the same fact said in the reader's language, through the same
 * table the amounts are formatted with, so the block cannot disagree with them.
 *
 * A code the table has no entry for is not guessed at and not dropped: it prints as itself in a
 * literal island, which says "this is a stored code" rather than pretending to be a symbol. The
 * locale decides, because `currencySymbol` does: in English the ISO code IS the reader's word.
 */
export function currencyDisplay(code: string): { text: string; literal: boolean } {
  const symbol = currencySymbol(code);
  return symbol === code ? { text: code, literal: true } : { text: symbol, literal: false };
}

/**
 * WHAT THE EXPANSION PRINTS FOR ONE METADATA VALUE.
 *
 * A money key goes through the same `formatMoney` the row uses, with the currency the row
 * carries, so the panel and the row cannot disagree about the unit. When the writer recorded
 * money but no currency, the figure is not dressed up as an amount: it stays as written and
 * the line says the currency is missing, which is the fact. Anything else is printed as it
 * was stored, and an absent value is an em dash rather than an empty cell.
 */
export function metaValueText(name: string, value: unknown, currency: string | null): string {
  if (value === null || value === undefined) return '—';
  const text = typeof value === 'object' ? JSON.stringify(value) : String(value);
  if (!isMoneyMetaKey(name)) return text;
  if (currency) return formatMoney(text, currency);
  return `${text} (${t('audit.meta.currency_missing')})`;
}

/**
 * The verifier's own words, in Arabic.
 *
 * `audit_chain_verify()` returns a sentence per finding, in English, because it is a
 * database function reporting to a developer. A pharmacist reading «row_hash does not
 * match the row» learns nothing and trusts less. The screen matches the message it
 * knows and prints the Arabic sentence; a message this map has never seen prints as
 * itself inside an LTR island rather than being swallowed, so a new verifier message is
 * visible rather than silently absent.
 */
export const CHAIN_PROBLEM_LABELS: Array<{ match: RegExp; key: string }> = [
  {
    // Two spellings of one fact: the verifier's own ("row_hash does not match the row")
    // and the sentence the same check writes when it is composed in SQL.
    match: /hash mismatch|row content changed|row_hash does not match|does not match the row/i,
    key: 'audit.chain_problem_hash',
  },
  { match: /prev_hash|broken link|does not match the previous/i, key: 'audit.chain_problem_link' },
  { match: /gap|missing|not contiguous/i, key: 'audit.chain_problem_gap' },
  { match: /anchor|seal/i, key: 'audit.chain_problem_seal' },
];

/** The dictionary key for a verifier message, or null when the screen has never seen it. */
export function chainProblemKey(problem: string): string | null {
  for (const entry of CHAIN_PROBLEM_LABELS) {
    if (entry.match.test(problem)) return entry.key;
  }
  return null;
}

/**
 * WHAT KIND OF THING A ROW IS ABOUT, in Arabic.
 *
 * The reference column used to print the stored entity type when a row had no document
 * number, so a pharmacist met `license_state · a7b8c9d0`: a database key and half a UUID.
 * The same column carried nine shapes with nothing saying which was which - an invoice
 * number, a username, a role, a shift name and a parked-sale number all read as one
 * column of digits. The label fixes both: every reference says what kind of thing it
 * names, so the column is read by its words rather than by its shapes.
 *
 * An unknown type is named as a document rather than shown as itself: a raw key is never
 * a fact a pharmacist can use, and the expansion still carries the stored type.
 */
export const ENTITY_LABEL_KEYS: Record<string, string> = {
  invoice: 'audit.entity.invoice',
  ereceipt_queue: 'audit.entity.ereceipt',
  purchase_order: 'audit.entity.purchase_order',
  license_state: 'audit.entity.license_state',
  user: 'audit.entity.user',
  role: 'audit.entity.role',
  cash_session: 'audit.entity.cash_session',
  parked_sale: 'audit.entity.parked_sale',
  batch: 'audit.entity.batch',
  medication: 'audit.entity.medication',
  return: 'audit.entity.return',
  expense: 'audit.entity.expense',
  customer: 'audit.entity.customer',
  supplier: 'audit.entity.supplier',
};
