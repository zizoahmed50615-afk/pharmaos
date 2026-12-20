/**
 * Where a delivered notification's own screen is.
 *
 * A notification is the signpost; the screen that holds the thing the sentence is
 * about is the destination. The first version of this lived inside the page as a
 * chain of `bodyKey.includes(...)` tests with `/alerts` at the end, which had two
 * faults that both showed on a captured frame:
 *
 * - the chain was PARTIAL. `backup_failed` matched none of the prefixes, so a
 *   failed backup sent the reader to the alert list - while `backup_overdue`, the
 *   same subsystem one state over, sent them to /settings. Two backup conditions,
 *   two destinations, and neither is the screen that shows the last backup job.
 * - the fallback was SILENT. A rule added after the chain was written fell through
 *   to /alerts and nothing said so, so "no destination" and "the alert list" were
 *   the same answer and only one of them was ever meant.
 *
 * So the table is total by construction and the test beside it fails when the
 * catalogue grows a rule this table does not name. `null` is a DECISION - there is
 * no screen for this condition, and the alert list is where it lives - not an
 * omission, and the difference is why it is written down rather than left out.
 */
export const NOTIFICATION_DESTINATIONS: Readonly<Record<string, string | null>> = {
  // Inventory conditions: the stock table holds the medicine, the quantity and
  // the slot, and it is the screen that can act on any of them.
  low_stock: '/inventory',
  out_of_stock: '/inventory',
  expiry_critical: '/inventory',
  expiry_warning: '/inventory',
  expired: '/inventory',
  inventory_drift: '/inventory',
  missing_location: '/inventory',
  // The count sheet itself, where an overdue count is started.
  stocktake_overdue: '/stocktake',
  // Money: the discount report and the drawer that has to balance.
  high_discount: '/reports',
  cash_discrepancy: '/cashier',
  // ETA/EDA documents: the queue that shows what was rejected and why.
  ereceipt_backlog: '/compliance',
  ereceipt_rejected: '/compliance',
  tt_report_failed: '/compliance',
  // Device health: the screen that shows the last backup job, its age and its
  // checksum, the disk, and the services behind sync.
  backup_failed: '/system-health',
  backup_overdue: '/system-health',
  backup_restored: '/system-health',
  disk_space_low: '/system-health',
  sync_failed: '/system-health',
  // The licence card, where the days left and the integrity state are shown.
  licence_tampered: '/settings',
  // People and permissions.
  role_permissions_changed: '/roles',
  auth_role_changed: '/users',
  // NO SCREEN: sign-in and authorisation events are recorded and shown as alerts;
  // nothing in the product lists "failed logins" as a page of its own, and the
  // audit ledger has no reader screen either. The alert list carries the detail.
  auth_login_failed_account: null,
  auth_login_failed_ip: null,
  authz_denied_burst: null,
  auth_recovery_code_used: null,
  auth_totp_failed_burst: null,
  audit_chain_broken: null,
};

/** The alert list: the one screen that always exists and always holds the alert
 * behind a notification, so a rule with no screen of its own still lands somewhere
 * that names the condition and its detail. */
export const NOTIFICATION_FALLBACK = '/alerts';

/** The rule a row came from. create_from_alert builds title_key from the message
 * key, so the rule key is the body key minus its prefix. */
export function ruleKeyOfBodyKey(bodyKey: string): string {
  return bodyKey.startsWith('alerts.msg.') ? bodyKey.slice('alerts.msg.'.length) : bodyKey;
}

export function notificationDestination(bodyKey: string): string {
  return NOTIFICATION_DESTINATIONS[ruleKeyOfBodyKey(bodyKey)] ?? NOTIFICATION_FALLBACK;
}
