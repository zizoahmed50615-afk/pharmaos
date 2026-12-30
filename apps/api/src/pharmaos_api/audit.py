"""Audited-operations registry (CLAUDE.md AUDITED_OPERATIONS).

Append-only in the DATA sense — a code that has ever been written to audit_logs
is never renamed or reused. A code with no call site and no row behind it is
not history: `batch.expired_dispensed` was defined from the spec but could
never fire (expired batches use status 'expired' and FEFO excludes them, so no
dispense-from-expired path exists). It was removed in B30 after confirming
nothing emitted it. CLAUDE.md AUDITED_OPERATIONS still lists it; the spec line
is the last trace and is deliberately left as written (spec vs code drift noted
in docs/progress-and-roadmap.md).
"""


class AuditAction:
    # Sales
    INVOICE_CREATED = "invoice.created"
    INVOICE_CANCELLED = "invoice.cancelled"
    INVOICE_DISCOUNT_APPLIED = "invoice.discount_applied"
    INVOICE_PRICE_OVERRIDDEN = "invoice.price_overridden"
    RETURN_CREATED = "return.created"
    # Purchasing
    PURCHASE_ORDER_CREATED = "purchase_order.created"
    PURCHASE_ORDER_SUBMITTED = "purchase_order.submitted"
    PURCHASE_ORDER_APPROVED = "purchase_order.approved"
    PURCHASE_ORDER_RECEIVED = "purchase_order.received"
    # The delivery document itself (20261226000100): a number, a delivery note, what was accepted
    # and what the driver refused. Separate from PURCHASE_ORDER_RECEIVED because the order's status
    # and the delivery are two facts, and the trail is read to answer "which delivery was this".
    PURCHASE_RECEIPT_RECORDED = "purchase_receipt.recorded"
    PURCHASE_ORDER_CANCELLED = "purchase_order.cancelled"
    # The buying plan: a run of the rule was recorded, and a person decided one of its lines.
    # Two actions rather than one because they have different authors - a rule wrote the first,
    # a person wrote the second - and the trail is read to answer "who decided this".
    PURCHASE_PLAN_RECORDED = "purchase_plan.recorded"
    PURCHASE_PLAN_DECIDED = "purchase_plan.decided"
    # Receivables (WAVE 2 / D-03)
    CREDIT_SALE_BOOKED = "receivable.credit_sale"
    RECEIVABLE_COLLECTED = "receivable.collected"
    STORE_CREDIT_ISSUED = "store_credit.issued"
    STORE_CREDIT_SPENT = "store_credit.spent"
    DISCOUNT_APPROVAL_ISSUED = "discount.approval_issued"
    CASH_MOVEMENT_RECORDED = "cash_session.movement"
    CUSTOMER_CREDIT_LIMIT_CHANGED = "customer.credit_limit_changed"
    # The clinical record (allergies, chronic conditions) is a health fact about a person:
    # adding or removing one is auditable for the same reason a dispensing is, and it is the
    # only place the record's history survives, because the flag row itself is deleted.
    CUSTOMER_CREATED = "customer.created"
    # A person was created over a duplicate warning. The row names the candidates that were shown
    # and the key that matched; the creation row says the account exists, this one says somebody
    # was told it probably already did.
    CUSTOMER_DUPLICATE_OVERRIDDEN = "customer.duplicate_overridden"
    # The reveal that did NOT happen. A limiter that refuses in silence looks like a client bug;
    # twenty reveals in a minute from one actor is a finding, so the refusal is on the record too.
    CUSTOMER_IDENTIFIERS_REVEAL_REFUSED = "customer.identifiers_reveal_refused"
    CUSTOMER_UPDATED = "customer.updated"
    CUSTOMER_DELETED = "customer.deleted"
    # The national ID and the insurance number were decrypted for a person. The row names who,
    # which customer, when and from which address - never the number.
    CUSTOMER_IDENTIFIERS_REVEALED = "customer.identifiers_revealed"
    # TWO ACCOUNTS BECAME ONE. The row names the survivor, the record that was absorbed, the
    # written reason and what moved - a merge is the one customer action that cannot be undone
    # by looking at either record afterwards.
    CUSTOMER_MERGED = "customer.merged"
    CUSTOMER_CLINICAL_FLAG_ADDED = "customer.clinical_flag_added"
    CUSTOMER_CLINICAL_FLAG_REMOVED = "customer.clinical_flag_removed"
    # Licensing: a person cleared a tamper flag, with their password and their reason
    LICENSE_TAMPER_CLEARED = "license.tamper_cleared"
    # A permission granted to one person, or taken away again. Both carry the reason.
    USER_PERMISSION_GRANTED = "user.permission_granted"
    USER_PERMISSION_REVOKED = "user.permission_revoked"
    # The ledger's own reads that leave the building. An export of the trail is a copy of
    # the record in somebody's hands, and a log that does not say a copy was taken answers
    # the first question a compliance officer asks with silence.
    AUDIT_EXPORTED = "audit.exported"
    LICENSE_DAMAGED_HISTORY_ACCEPTED = "license.damaged_history_accepted"
    LICENSE_RESTORED_HISTORY_ACCEPTED = "license.restored_history_accepted"
    # A restore detected from the high-water mirror, accepted by the pharmacy without a
    # new licence file: the mirror's mark and the database's mark are both on the record.
    LICENSE_RESTORED_MIRROR_ACCEPTED = "license.restored_mirror_accepted"
    # Inventory
    STOCK_ADJUSTED = "stock.adjusted"
    MEDICATION_DELETED = "medication.deleted"
    CATALOG_IMPORTED = "catalog.imported"
    CATALOG_EXPORTED = "catalog.exported"
    # WAVE 3 / slice 1 — the definition/packaging/price split and the batch pipeline
    CATALOG_IDENTITY_UPDATED = "catalog.identity_updated"
    CATALOG_PRICE_RECORDED = "catalog.price_recorded"
    CATALOG_PRICE_BELOW_COST = "catalog.price_below_cost"
    CATALOG_BATCH_STAGED = "catalog.batch_staged"
    CATALOG_BATCH_REVIEWED = "catalog.batch_reviewed"
    CATALOG_BATCH_APPROVED = "catalog.batch_approved"
    CATALOG_BATCH_RELEASED = "catalog.batch_released"
    CATALOG_BATCH_ROLLED_BACK = "catalog.batch_rolled_back"
    CATALOG_WORKBOOK_IMPORTED = "catalog.workbook_imported"
    # Branch transfers (20261222140000): the four things that can happen to the document, each
    # recorded with the branch whose shelf changed.
    BRANCH_TRANSFER_DRAFTED = "branch_transfer.drafted"
    BRANCH_TRANSFER_SENT = "branch_transfer.sent"
    BRANCH_TRANSFER_RECEIVED = "branch_transfer.received"
    BRANCH_TRANSFER_CANCELLED = "branch_transfer.cancelled"
    CATALOG_DEMO_STOCK_PURGED = "catalog.demo_stock_purged"
    # WAVE 3 / slice 3 — quarantine review: the decision and who made it.
    CATALOG_QUARANTINE_ACCEPTED = "catalog.quarantine_accepted"
    CATALOG_QUARANTINE_LINKED = "catalog.quarantine_linked"
    CATALOG_QUARANTINE_REJECTED = "catalog.quarantine_rejected"
    BATCH_QUARANTINED = "batch.quarantined"
    CONTROLLED_SUBSTANCE_DISPENSED = "controlled_substance.dispensed"
    # A prescription reference was resolved at the till (plan 4.9, 30 Dec 2026). The answer names
    # the patient for one medicine, so the resolution is the disclosure: who, which paper, which
    # drug, which branch. Refused lookups are counted by the limiter rather than written.
    PRESCRIPTION_REFERENCE_RESOLVED = "prescription.reference_resolved"
    # An unencrypted device was allowed to sell under a documented exception (plan 4.11/4.12).
    # Written at boot, with the reason from the device's environment: the plan's "if this is wrong"
    # column promises a documented exception, and a setting nobody can find afterwards is not one.
    DEVICE_UNENCRYPTED_EXCEPTION = "device.unencrypted_exception"
    # Stocktake (الجرد)
    STOCKTAKE_CREATED = "stocktake.created"
    STOCKTAKE_COUNT_RECORDED = "stocktake.count_recorded"
    STOCKTAKE_SUBMITTED = "stocktake.submitted"
    STOCKTAKE_APPROVED = "stocktake.approved"
    STOCKTAKE_CANCELLED = "stocktake.cancelled"
    # Shortages (النواقص)
    SHORTAGE_CREATED = "shortage.created"
    SHORTAGE_UPDATED = "shortage.updated"
    # Compliance (Egypt)
    ERECEIPT_SUBMITTED = "ereceipt.submitted"
    ERECEIPT_FAILED = "ereceipt.failed"
    TT_EVENT_REPORTED = "tt_event.reported"
    # Settings / users
    USER_CREATED = "user.created"
    USER_ROLE_CHANGED = "user.role_changed"
    USER_DEACTIVATED = "user.deactivated"
    BRANCH_CREATED = "branch.created"
    USER_BRANCHES_CHANGED = "user.branches_changed"
    USER_PASSWORD_RESET = "user.password_reset"  # noqa: S105  audit action name, not a secret
    # The user changed their own password (not an admin reset).
    USER_PASSWORD_CHANGED = "user.password_changed"  # noqa: S105  audit action name, not a secret
    USER_PROFILE_CHANGED = "user.profile_changed"
    # The employment record (20261223000400): the job, not the account. Three codes because they
    # are three different acts - somebody was hired, somebody's status changed, somebody corrected
    # the record - and a page that shows "employment updated" for all of them tells a manager
    # nothing about whether a person left.
    EMPLOYEE_HIRED = "employee.hired"
    EMPLOYEE_STATUS_CHANGED = "employee.status_changed"
    EMPLOYMENT_UPDATED = "employee.employment_updated"
    # Finance AN EXPENSE IS MONEY OUT, SO BOOKING ONE AND CORRECTING ONE ARE BOTH AUDITED. Until
    # 2026-12-25 only the deletion was: the row appeared in the ledger and in no audit trail, and a
    # correction - which reverses the original and books a new row - left the reversal as the only
    # record that anything had moved. `expense.corrected` carries the amounts on BOTH sides, because
    # "corrected" without before and after is a sentence a manager cannot check.
    PERIOD_CLOSED = "period.closed"
    PERIOD_REOPENED = "period.reopened"
    EXPENSE_CREATED = "expense.created"
    EXPENSE_CORRECTED = "expense.corrected"
    EXPENSE_DELETED = "expense.deleted"
    CUSTOMER_BRANCHES_CHANGED = "customer.branches_changed"
    SETTINGS_CHANGED = "settings.changed"
    BACKUP_CREATED = "backup.created"
    BACKUP_RESTORED = "backup.restored"
    # F-06: an alert's lifecycle is a human decision about a machine finding,
    # so it belongs in the same ledger as the finding it closes.
    ALERT_ACKNOWLEDGED = "alert.acknowledged"
    ALERT_RESOLVED = "alert.resolved"
    # Cashier
    CASH_SESSION_OPENED = "cash_session.opened"
    CASH_SESSION_CLOSED = "cash_session.closed"
    CASH_SESSION_DISCREPANCY = "cash_session.discrepancy"
    # WAVE 2 / B20 — drawer pay-in / pay-out
    CASH_DRAWER_PAY_IN = "cash_drawer.pay_in"
    CASH_DRAWER_PAY_OUT = "cash_drawer.pay_out"
    # WAVE 2 / B19 — exchange (return + replacement in one movement)
    EXCHANGE_CREATED = "exchange.created"
    # WAVE 2 / B18 — parked / held sale
    PARKED_SALE_CREATED = "parked_sale.parked"
    PARKED_SALE_RESUMED = "parked_sale.resumed"
    # The cart became the invoice it was held for: a second, distinct act on the same row.
    # It used to be written as a second `parked_sale.resumed`, so one "resume and link"
    # left two rows that differed only by a `linked: true` flag, and the trail read as if
    # the cart had been taken twice. Two things happened, so two codes.
    PARKED_SALE_LINKED = "parked_sale.linked"
    PARKED_SALE_CANCELLED = "parked_sale.cancelled"
    PARKED_SALE_REQUEUED = "parked_sale.requeued"
    # POS draft invoice (the cart a till was building). Only the three ways a draft
    # dies are audited: the sale completing, an explicit discard, and its TTL. A save
    # is the cashier typing, and it happens on every change - the row is the record.
    POS_DRAFT_DISCARDED = "pos_draft.discarded"
    POS_DRAFT_CLEARED_BY_SALE = "pos_draft.cleared_by_sale"
    POS_DRAFT_EXPIRED = "pos_draft.expired"
    # First-run setup (installer onboarding: the counter, its printer, the catalog)
    TILL_CREATED = "till.created"
    # v2 plan A1 (temporary): the runtime is still connecting as the database
    # owner because role provisioning has not run on this device yet. Recorded
    # once per run so the fallback is visible in the ledger, not just a log line.
    RUNTIME_OWNER_ROLE_FALLBACK = "runtime.owner_role_fallback"
    TILL_UPDATED = "till.updated"
    # The gateway's allowlist was rewritten from the registry and reloaded: who
    # was admitted at that moment, and whether the edge took it.
    TILL_GATEWAY_APPLIED = "till.gateway_applied"
    # LAN access for the whole device was turned on or off (the only supported
    # way to serve nobody: every till address stops being admitted at the edge).
    TILL_LAN_ACCESS_CHANGED = "till.lan_access_changed"
    PRINTER_TEST_PRINTED = "printer.test_printed"
    PRINTER_TEST_CONFIRMED = "printer.test_confirmed"
    CATALOG_IMPORT_JOB_STARTED = "catalog.import_job_started"
    # An import whose stock went back out, with the reason and the person. Its own action rather
    # than a status on CATALOG_IMPORTED, because the audit reader asks "what was undone and by
    # whom", and a re-used action would answer "an import happened" a second time.
    CATALOG_IMPORT_REVERSED = "catalog.import_reversed"
    SETUP_COMPLETED = "setup.completed"
    # Authentication and authorization (ASVS 7.1.3 / 7.2.1 / 7.2.2) — who tried,
    # from where, and what came of it. Written with record_independent: a refusal
    # rolls the request's transaction back, and the record has to survive that.
    AUTH_LOGIN_FAILED = "auth.login_failed"
    AUTH_LOGIN_LOCKED = "auth.login_locked"
    AUTH_TOTP_FAILED = "auth.totp_failed"
    AUTH_RECOVERY_CODE_USED = "auth.recovery_code_used"
    AUTHZ_DENIED = "authz.denied"
    # A delegated administrator tried to hand out authority it does not hold, or to manage an
    # account more privileged than its own (a password reset on that account is a takeover).
    # Written in its own transaction by services/iam/iam_guard before the refusal is raised, so
    # the attempt survives the request's rollback. Read back by GET /audit/access-events.
    PRIVILEGE_ESCALATION_DENIED = "privilege_escalation.denied"
    # F-13: who shaped the permission matrix, and how.
    ROLE_CREATED = "role.created"
    ROLE_PERMISSIONS_CHANGED = "role.permissions_changed"
    ROLE_RENAMED = "role.renamed"
    ROLE_DELETED = "role.deleted"
    # Subject rights (PDPL, 20261220000400). An erasure is the one act in the product that
    # destroys data on purpose, so it is audited with the same weight as a licence event:
    # who, when, on what request, and what was kept.
    SUBJECT_ERASED = "subject.erased"
    SUBJECT_DATA_EXPORTED = "subject.data_exported"
    SUBJECT_CONSENT_RECORDED = "subject.consent_recorded"
    SUBJECT_CONSENT_WITHDRAWN = "subject.consent_withdrawn"
    RETENTION_PURGED = "privacy.retention_purged"
    # Sync
    SYNC_CONFLICT_RESOLVED = "sync.conflict_resolved"
    SYNC_FAILED = "sync.failed"


# The authoritative set (used to validate action codes before writing).
AUDITED_OPERATIONS: frozenset[str] = frozenset(
    value
    for name, value in vars(AuditAction).items()
    if not name.startswith("_") and isinstance(value, str)
)
