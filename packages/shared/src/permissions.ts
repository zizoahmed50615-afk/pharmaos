/**
 * PharmaOS RBAC — THE single source of truth for the permission matrix
 * (CLAUDE.md v1.1: "مصفوفة الصلاحيات تُعرَّف في الكود").
 *
 * - roles/permissions tables in the DB are SEEDED from this file on every
 *   migration run (packages/db/scripts/generate-rbac-seed.ts).
 * - Manual edits to built-in role permissions in the DB are overwritten —
 *   code always wins.
 * - Custom roles are created in the DB ON TOP of the permission codes defined
 *   here (is_system = FALSE; the seeder never touches them).
 *
 * Note: implemented with erasable-only TypeScript syntax (const objects, not
 * TS enums) so the seeder runs directly under Node type-stripping with zero
 * build step. Codes and members match CLAUDE.md exactly.
 */

export const SystemRole = {
  SUPER_ADMIN: 'super_admin', // مالك النظام — كل الصلاحيات
  BRANCH_MANAGER: 'branch_manager', // مدير الفرع
  PHARMACIST: 'pharmacist', // صيدلاني
  CASHIER: 'cashier', // كاشير
  DATA_ENTRY: 'data_entry', // مدخل بيانات
  VIEWER: 'viewer', // مشاهدة فقط
} as const;

export type SystemRoleCode = (typeof SystemRole)[keyof typeof SystemRole];

/** Arabic display names for the built-in roles (from CLAUDE.md). */
export const SYSTEM_ROLE_NAMES_AR: Record<SystemRoleCode, string> = {
  super_admin: 'مالك النظام',
  branch_manager: 'مدير الفرع',
  pharmacist: 'صيدلاني',
  cashier: 'كاشير',
  data_entry: 'مدخل بيانات',
  viewer: 'مشاهدة فقط',
};

export const ALL_ROLES: readonly SystemRoleCode[] = [
  SystemRole.SUPER_ADMIN,
  SystemRole.BRANCH_MANAGER,
  SystemRole.PHARMACIST,
  SystemRole.CASHIER,
  SystemRole.DATA_ENTRY,
  SystemRole.VIEWER,
];

/**
 * The one permission that means "may see margin, cost and other money data"
 * (decision D15ب). Declared once here so no client and no screen retypes the
 * string: web/desktop call `canSeeFinancial`, the API imports the same code in
 * services/financial_redaction.py, and the seed is generated from this file.
 */
export const FINANCIAL_PERMISSION = 'reports.financial';

/** The detailed permission matrix — transcribed exactly from CLAUDE.md. */
export const PERMISSIONS: Record<string, readonly SystemRoleCode[]> = {
  // =================== المخزون ===================
  'inventory.view': ALL_ROLES,
  'inventory.add': ['super_admin', 'branch_manager', 'pharmacist', 'data_entry'],
  'inventory.edit': ['super_admin', 'branch_manager', 'pharmacist'],
  'inventory.delete': ['super_admin', 'branch_manager'],
  'inventory.adjust': ['super_admin', 'branch_manager', 'pharmacist'],
  // نقل بين الفروع: حركة مخزون من فرع إلى آخر بمستند. نفس من يعدّل المخزون — لا يُمنح
  // للكاشير لأن المستند يخرج بضاعة من رف لا يراه (20261222140000).
  'inventory.transfer': ['super_admin', 'branch_manager', 'pharmacist'],
  // Approving the figures a pharmacy brings with it at cutover is not an
  // adjustment: the person who typed the claim should not be the only gate it
  // passes, and a pharmacist holding the till has no business signing the owner's
  // opening debt. Approval is its own permission for that reason (20261218000200).
  'inventory.opening_approve': ['super_admin', 'branch_manager'],
  'inventory.purchase': ['super_admin', 'branch_manager'],
  // الجرد: العد (بدون اعتماد) — الكاشير يعد الأصناف العادية فقط؛ أسطر
  // المخدرات يرفضها الخدم على الكاشير (فحص الدور داخل الخدمة).
  'inventory.count': ['super_admin', 'branch_manager', 'pharmacist', 'cashier'],
  // اعتماد جلسة الجرد: مدير فقط — فروقات الجرد تتحرك بها الكمية فعليًا.
  'inventory.stocktake_approve': ['super_admin', 'branch_manager'],

  // =================== الكاتلوج — استيراد/تصدير (مالك النظام فقط) ===================
  // Bulk catalog import/export with batch quantities: an occasional, sensitive
  // admin action (writes medications + batches + stock movements in bulk).
  'catalog.import': ['super_admin'],
  'catalog.export': ['super_admin'],
  // Approving a catalog batch releases imported facts into the live catalog.
  // It is separate from catalog.import on purpose: staging and approving are
  // different acts, and the batch records who did each one.
  'catalog.approve': ['super_admin'],

  // =================== المبيعات ===================
  'sales.view': ALL_ROLES,
  'sales.create': ['super_admin', 'branch_manager', 'pharmacist', 'cashier'],
  // EXTENDING CREDIT IS ITS OWN GRANT, AND IT IS NOT sales.create.
  // A sale on account hands goods over for a promise: the pharmacy is the one lending, and the
  // money rule that stops it going too far is the customer's credit limit (enforced in the
  // service). WHO may open that debt is a policy the pharmacy sets, so it is a permission and
  // not a side effect of being able to sell - a counter can employ someone to take cash and
  // card without trusting them to decide who owes money.
  //
  // The default matrix keeps today's behaviour: every role that can sell today can also sell on
  // account, so shipping this grants nothing new and removes nothing. It exists so a pharmacy
  // can withhold it - from a custom role, or from the cashier tier once roles are edited - and
  // the till's on-account control disappears with it, while the server refuses the tender.
  'sales.credit': ['super_admin', 'branch_manager', 'pharmacist', 'cashier'],
  'sales.cancel': ['super_admin', 'branch_manager'],
  'sales.discount': ['super_admin', 'branch_manager', 'pharmacist'],
  'sales.return': ['super_admin', 'branch_manager', 'pharmacist'],
  'sales.override_price': ['super_admin', 'branch_manager'],
  'ddi.acknowledge': ['super_admin', 'branch_manager', 'pharmacist'],

  // =================== العملاء ===================
  'customers.view': ALL_ROLES,
  'customers.create': ['super_admin', 'branch_manager', 'pharmacist', 'cashier'],
  'customers.edit': ['super_admin', 'branch_manager', 'pharmacist'],
  'customers.delete': ['super_admin'],
  // THE IDENTIFIERS ARE THEIR OWN DECISION. A customer record is device-wide (a patient walks
  // into whichever branch is open), but the national ID and the insurance number are the two
  // fields that turn a name into a person, and a cashier serving a queue has no reason to hold
  // them. Without this permission the profile response omits both fields entirely rather than
  // blanking them, and every reveal is audited (who, which customer, when, from which device).
  // WHO: the owner and the pharmacist, and no one else. Opening a customer page is not a reveal,
  // and a branch manager is not a revealer - decided 2026-12-22 and recorded in the customer lane.
  'customers.identifiers.view': ['super_admin', 'pharmacist'],

  // A MEDICINE PURCHASE HISTORY IS HEALTH DATA, and section 5.6 of the transformation spec says
  // so in as many words: what a person bought from a pharmacy reveals what they are being
  // treated for. `customers.view` is every role, because finding somebody at the counter is the
  // job. Reading the ARCHIVE of what they bought - the per-medicine history, the timeline, the
  // analytics - is a separate grant, because a cashier serving a queue does not need it and a
  // data-entry clerk has no reason to hold it. The owner, the branch manager and the pharmacist
  // do: they are the people a patient asks, and the people who check a substitution.
  'customers.history.view': ['super_admin', 'branch_manager', 'pharmacist'],
  // MERGING TWO ACCOUNTS IS NOT EDITING ONE. It moves a balance, a debt, a loyalty balance and
  // a medicine history from one record onto another and marks the first one dead, and the two
  // records are frequently two people who share a phone number. That is a manager's decision
  // with a written reason, not a counter action, so it is its own grant and it is not in
  // customers.edit.
  'customers.merge': ['super_admin', 'branch_manager'],

  // =================== الخصوصية وحقوق أصحاب البيانات (PDPL) ===================
  // What we hold, why, and for how long. view is the read every pharmacist may make, because
  // a patient asks the person behind the counter. erase is a manager's act: it destroys the
  // identifiers on purpose and cannot be undone. retention is the owner's: the sweep deletes
  // rows, and the periods it uses are the owner's policy.
  'privacy.view': ['super_admin', 'branch_manager', 'pharmacist'],
  'privacy.erase': ['super_admin', 'branch_manager'],
  'privacy.consent': ['super_admin', 'branch_manager', 'pharmacist', 'cashier'],
  'privacy.retention': ['super_admin'],

  // =================== الآجل والمدينون (WAVE 2 / D-03) ===================
  'receivables.view': ['super_admin', 'branch_manager', 'pharmacist', 'cashier'],
  'receivables.collect': ['super_admin', 'branch_manager', 'cashier'],
  'receivables.set_limit': ['super_admin', 'branch_manager'],

  // =================== التقارير ===================
  'reports.sales': ['super_admin', 'branch_manager'],
  'reports.inventory': ['super_admin', 'branch_manager', 'pharmacist'],
  [FINANCIAL_PERMISSION]: ['super_admin', 'branch_manager'],
  // The owner's decision of 19 Dec 2026: the person accountable for a branch reads
  // that branch's trail. The permission is one name for one thing; the SCOPE is what
  // narrows it (services/audit_query_service), and a manager asking for another branch
  // is refused rather than filtered - a filter a caller can remove is not a scope.
  'reports.audit': ['super_admin', 'branch_manager'],
  'reports.export': ['super_admin', 'branch_manager'],

  // =================== التنبيهات (P3-M6 — append-only per CLAUDE.md) ===================
  // View = the operational audience of the inventory/compliance alert families
  // (mirrors the reports.inventory tier). Manage (acknowledge/resolve) is the
  // same operational set — acknowledging an expiry alert is day-to-day work.
  'alerts.view': ['super_admin', 'branch_manager', 'pharmacist'],
  'alerts.manage': ['super_admin', 'branch_manager', 'pharmacist'],

  // =================== الإشعارات (P3-M7 — append-only per CLAUDE.md) ===================
  // Same operational audience as alerts.* (cash-discrepancy and compliance
  // notifications are manager/pharmacist material — cashiers are deliberately
  // outside this tier).
  'notifications.view': ['super_admin', 'branch_manager', 'pharmacist'],
  // =================== الموبايل (R1) ===================
  // بوابة الموبايل: صلاحية دخول مستقلة لأن inventory.view ممنوحة لكل الأدوار
  // (ومنها cashier/data_entry) — إخفاء الشاشة في التطبيق ليس حماية.
  'mobile.access': ['super_admin', 'branch_manager', 'pharmacist'],
  'notifications.manage': ['super_admin', 'branch_manager', 'pharmacist'],

  // =================== الإعدادات ===================
  'settings.view': ['super_admin', 'branch_manager'],
  'settings.edit': ['super_admin'],
  'settings.users': ['super_admin'],
  // F-05: shaping the permission matrix is its own trust, separate from handing
  // out accounts. A role may hold one without the other, and neither can widen
  // itself.
  'settings.roles': ['super_admin'],
  'settings.backup': ['super_admin'],

  // =================== الكاشير ===================
  'cashier.open_session': ['super_admin', 'branch_manager', 'cashier'],
  'cashier.close_session': ['super_admin', 'branch_manager'],
  'cashier.view_cash': ['super_admin', 'branch_manager'],
  // WAVE 2 / B-16: pay cash into / out of the drawer (always audited, reason required).
  'cashier.cash_movement': ['super_admin', 'branch_manager', 'cashier'],

  // =================== المشتريات ===================
  'purchases.view': ['super_admin', 'branch_manager', 'pharmacist'],
  // Reversing a supplier payment is its own permission: it moves a distributor's balance and can
  // put cash back in a drawer, and a role that may take a payment must not be able to unmake one
  // (20261230006000).
  'purchases.reverse_payment': ['super_admin', 'branch_manager'],
  'purchases.create': ['super_admin', 'branch_manager'],
  'purchases.approve': ['super_admin', 'branch_manager'],
  'purchases.receive': ['super_admin', 'branch_manager', 'pharmacist'],

  // =================== المالية ===================
  'finance.expenses': ['super_admin', 'branch_manager'],
  // SIGNING A MONTH IS NOT RECORDING AN EXPENSE. The bookkeeper records; a manager closes or reopens
  // the month. 5.3 split the two acts, and the seed is generated from this line.
  'finance.periods': ['super_admin', 'branch_manager'],
  'finance.reports': ['super_admin'],

  // =================== الامتثال (v1.1) ===================
  'compliance.ereceipt': ['super_admin', 'branch_manager'],
  'compliance.tt_report': ['super_admin', 'branch_manager', 'pharmacist'],
  // THE REVIEW QUEUE IS ITS OWN JOB. tt_report is whether this pharmacy reports to EPTTS at all -
  // a configuration and licensing question. Clearing a queue of dispenses that failed to report, or
  // returns whose dispense could not be reversed, is a pharmacist acting on stock. Seeded to the
  // same three roles so nobody's reach changes today, so that handing the queue over later is a role
  // edit rather than a code change.
  'compliance.dispense_review': ['super_admin', 'branch_manager', 'pharmacist'],

  // =================== الوصفات الطبية (v1.1) ===================
  'prescriptions.view': ['super_admin', 'branch_manager', 'pharmacist'],
  'prescriptions.create': ['super_admin', 'branch_manager', 'pharmacist'],
  'prescriptions.edit': ['super_admin', 'branch_manager', 'pharmacist'],
  // THE TILL'S OWN GRANT, AND THE REASON IT EXISTS. A prescription-only line disables Pay until a
  // prescription item is linked, and linking needed prescriptions.view — which a cashier does not
  // hold, and should not: view is the register, the patient's other papers, the notes. So the
  // cashier could not complete the sale at all. This permission is exactly two acts: resolve a
  // prescription from the reference printed on it, and attach the line for the medication being
  // sold. No listing, no search, no record body beyond the patient's name for confirmation and the
  // remaining-lines count the till already shows. Cashier only: everyone above holds
  // prescriptions.view, which the lookup accepts too.
  'prescriptions.dispense': ['cashier'],

  // =================== سجل المواد الخاضعة للرقابة (v1.1) ===================
  // Written automatically by the sale flow — no manual create/edit permission.
  'controlled_substances.view': ['super_admin', 'branch_manager', 'pharmacist'],
};

/**
 * THE SERVER IS AUTHORITATIVE, AND THE CLIENT NO LONGER COMPUTES PERMISSIONS.
 *
 * This used to be a lookup into PERMISSIONS by the role's CODE STRING. The API gates on
 * user_has_permission, which reads role_permissions rows by user.role_id from the database. For the six
 * seeded roles the two agreed. For a CUSTOM role they did not: roles.is_system = FALSE is a shipped
 * feature, the settings page creates one with a free-text code, and the seeder never touches it. A pharmacy
 * that created a role called «owner» with every permission got users whose API calls succeeded and whose
 * screens hid everything gated - tabs, the money tier, buttons - silently, in both directions.
 *
 * So the set comes from the server: /auth/login and /auth/me return the current user's effective permission
 * codes, resolved by the same query the API gates on, and this function is a membership test on that set.
 * PERMISSIONS keeps exactly two jobs - seeding the six system roles and validating a code at creation time -
 * and it is no longer a runtime gate. Use systemRoleHasPermission for those two jobs.
 *
 * FAIL CLOSED, AND SAY SO: before the set has loaded, hasPermission answers false. That is the same rule as
 * the blank expiry panel and the refunds card - absence must never render as "you may do nothing" without
 * saying it - which is why permissionsLoaded() exists for the shell's banner.
 */
let effectivePermissions: ReadonlySet<string> | null = null;

/** Install the server's effective permission codes. Null means "no session, or the load failed". */
export function setEffectivePermissions(codes: readonly string[] | null | undefined): void {
  effectivePermissions = codes ? new Set(codes) : null;
}

/**
 * Has the server told us what this user may do? False means every hasPermission() answer is a refusal
 * because the set is missing, not because the user lacks the grant - and the UI must say which.
 */
export function permissionsLoaded(): boolean {
  return effectivePermissions !== null;
}

/** The effective set, for a screen that needs to reason over it. Null until the server supplies it. */
export function effectivePermissionCodes(): readonly string[] | null {
  return effectivePermissions === null ? null : [...effectivePermissions];
}

/**
 * May the current user do this? UX only - the API checks are authoritative.
 *
 * The `roleCode` argument is kept so the ~20 existing call sites do not have to change at once, and it is
 * deliberately IGNORED: a code string cannot answer this question for a custom role, which is the whole
 * defect. Read it as a parameter that is on its way out, not as an input.
 */
export function hasPermission(roleCode: string | null | undefined, permission: string): boolean {
  void roleCode;
  if (effectivePermissions === null) return false;
  return effectivePermissions.has(permission);
}

/**
 * The static matrix, for the two jobs that still belong to it: seeding the six system roles and validating a
 * permission code at creation time. NEVER gate a screen on this - that is the defect hasPermission() above
 * was rewritten to remove.
 */
export function systemRoleHasPermission(
  roleCode: string | null | undefined,
  permission: string,
): boolean {
  if (!roleCode) return false;
  const allowed = PERMISSIONS[permission];
  return allowed !== undefined && (allowed as readonly string[]).includes(roleCode);
}

/**
 * May this role see margin, cost and other money numbers? The single client-side
 * entry point for that rule (UX only — the API redacts authoritatively in
 * services/financial_redaction.py).
 */
export function canSeeFinancial(roleCode: string | null | undefined): boolean {
  return hasPermission(roleCode, FINANCIAL_PERMISSION);
}
