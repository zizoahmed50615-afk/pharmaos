"""Error-code registry (mirror of packages/shared/errors.ts) + unified API errors.

CLAUDE.md rules:
- The API returns a STABLE error code; the UI translates it per user language.
- No hardcoded Arabic strings in the API layer (bilingual system).
- `message` is a fallback in the request language; `details` is structured context.
  Only safe fields should reach a code-specific localized UI; details must never
  carry secrets or stack traces.
"""

from typing import Any


class ErrorCode:
    """Append-only registry — codes are never modified (CLAUDE.md)."""

    STOCK_INSUFFICIENT = "E-STK-001"
    BATCH_EXPIRED = "E-STK-002"
    STOCKTAKE_INVALID_STATE = "E-STK-003"
    STOCKTAKE_APPROVAL_RACE = "E-STK-004"
    STOCKTAKE_RECOUNT_REQUIRED = "E-STK-005"
    # A retry of an approval that already landed. It is not an invalid state: the state is exactly
    # what the caller wanted, and a 422 "cannot approve from approved" told a client whose response
    # was lost that its approval had failed.
    STOCKTAKE_ALREADY_APPROVED = "E-STK-010"
    # A stock ceiling below the number that triggers an order is a pair that can never clear:
    # the suggestion is capped under the trigger, so the row stays low and orders one unit at a
    # time forever. Refused at the write path, with which field it is below.
    STOCK_CEILING_BELOW_TRIGGER = "E-STK-006"
    # A reorder point BELOW the safety stock fires the trigger after the buffer is already gone:
    # the shelf drops under the safety stock before anyone is told to order. Equal is legal - the
    # trigger is the safety stock, which is also what an empty reorder point means (the shortage
    # query falls back to it), so refusing equal would punish writing down the default.
    STOCK_REORDER_BELOW_SAFETY = "E-STK-007"
    # THE SCREEN AND THE TILL DISAGREED ABOUT THE SAME SHELF. Every list screen reads
    # branch_inventory.cached_quantity; the sell gate reads the batch rows it dispenses from.
    # The cache is derived from those rows, so the two should never differ - but a support fix
    # in SQL, a partial restore or a hand-run script can write one without the other, and then
    # the inventory screen says 100 while the counter cannot sell one unit. Answering E-STK-001
    # ("Insufficient stock") sends the pharmacist to buy stock they already have, and names a
    # shortfall when the answer is that the two records need to be reconciled.
    STOCK_RECORDS_DISAGREE = "E-STK-008"
    # THE SHELF WAS NEVER STOCKED, WHICH IS NOT THE SAME AS EMPTY. A product the pharmacy added
    # to its catalogue and has never received has no batch rows and no cache row: nothing can
    # come off a shelf because nothing ever went on one. E-STK-001 ("Insufficient stock") is a
    # false statement there - it sends the pharmacist to buy more of a product they are holding
    # the delivery note for - so the state gets its own code and a sentence naming the remedy.
    STOCK_NOT_RECEIVED = "E-STK-009"
    # A PACK'S WORTH CANNOT COST MORE THAN THE PACK. The database has enforced this since
    # 20261223001400 and its trigger message has always begun "E-PACK-003: ...", but the code was in
    # no registry, so the refusal reached the screen as 500 E-SYS-001 "Unexpected error." with an
    # incident id (measured 28 Dec 2026 through PUT /medications/{id}/packaging: 24 tablets at 1.10
    # against a 24.00 pack). The owner correcting a price is the one person who can fix it, and they
    # were shown a crash. Promoted so the database and the API name one rule with one code; the
    # trigger keeps its message and stays the backstop for a write that never passes through here.
    PACK_UNIT_PRICE_ABOVE_CAP = "E-PACK-003"
    SHORTAGE_DUPLICATE = "E-SRT-001"
    SHORTAGE_INVALID_STATE = "E-SRT-002"
    # A REFUND LEAVES THE WAY THE MONEY CAME IN. A card sale refunded in cash takes cash out
    # of a drawer that sale never filled, and leaves a pharmacist explaining a short drawer
    # they did not cause. The default is to refuse; a manager may override, and the override
    # records who, what the sale took, what the refund asks for, the amount and why.
    RETURN_TENDER_MISMATCH = "E-RET-001"
    VALIDATION_FAILED = "E-VAL-001"
    UNAUTHORIZED = "E-AUTH-001"
    PERMISSION_DENIED = "E-AUTH-002"
    ACCOUNT_LOCKED = "E-AUTH-003"
    CSRF_FAILED = "E-AUTH-004"
    RATE_LIMITED = "E-AUTH-005"
    # A USER WITH NO BRANCH IS NOT A FORBIDDEN USER. Every branch-scoped endpoint answered
    # E-AUTH-002 when a signed-in account had no membership yet, which is the state a user
    # created five minutes ago is in on their first morning: the screen said "you may not" when
    # the truth was "nobody has assigned you a branch". One code for two problems sends whoever
    # reads it to the wrong place, so this one names the missing assignment and the remedy.
    NO_BRANCH_ASSIGNED = "E-AUTH-006"
    # A TEMPORARY PASSWORD IS NOT A SESSION. The account holds a password somebody else chose
    # (an administrator's reset, or a first-run account); until the person replaces it the API
    # refuses everything except reading who they are, changing it, and signing out. Its own code
    # because the screen's answer is a different screen, not "you may not": the client sends them
    # to the password form instead of showing a refusal.
    PASSWORD_CHANGE_REQUIRED = "E-AUTH-007"  # noqa: S105
    # Subject rights (PDPL). Each one is a state a pharmacist can hit at the counter, so each
    # one says which state it is rather than falling back to "invalid data".
    SUBJECT_NOT_FOUND = "E-PRV-001"
    SUBJECT_ALREADY_ERASED = "E-PRV-002"
    CONSENT_ALREADY_RECORDED = "E-PRV-003"
    CONSENT_NOT_FOUND = "E-PRV-004"
    NOTICE_VERSION_UNKNOWN = "E-PRV-005"
    # Selling stopped because the disk is not encrypted (plan 4.11/4.12, decided 30 Dec 2026).
    # Its own code because the screen has to say "turn on BitLocker and restart", which is a
    # different instruction from every other refusal a till can answer with, and because reading,
    # exporting and backup keep working - the client must not treat this as "the device is dead".
    DEVICE_DISK_UNENCRYPTED = "E-PRV-006"
    # Erasing a person who belongs to more than one branch (decided 30 Dec 2026). Irreversible, and
    # it removes the other branch's record of somebody it still serves - so it needs an authority
    # that spans the branches, and the refusal has to name that rather than say "not allowed".
    ERASURE_NEEDS_CROSS_BRANCH_AUTHORITY = "E-PRV-007"
    USERNAME_TAKEN = "E-USR-001"
    BARCODE_TAKEN = "E-CAT-001"
    TRADE_NAME_TAKEN = "E-CAT-002"
    # WAVE 3 / slice 1 — identity, packaging and commercial separation + pipeline
    GTIN_INVALID = "E-CAT-003"
    CATALOG_BATCH_STAGE = "E-CAT-004"
    CATALOG_IDENTITY_MISMATCH = "E-CAT-005"
    CATALOG_PRICE_MANAGED = "E-CAT-006"
    CATALOG_BATCH_TRANSITION = "E-CAT-007"
    CATALOG_BATCH_DUPLICATE_SOURCE = "E-CAT-008"
    CATALOG_FACT_NOT_REVIEWABLE = "E-CAT-009"
    CATALOG_BATCH_ROLLBACK_CONFLICT = "E-CAT-010"
    # WAVE 3 / slice 3 — the quarantine review path
    CATALOG_QUARANTINE_DECIDED = "E-CAT-011"
    CATALOG_QUARANTINE_STILL_HELD = "E-CAT-012"
    CATALOG_QUARANTINE_ALREADY_IN_CATALOG = "E-CAT-013"
    CATALOG_QUARANTINE_NO_MATCH = "E-CAT-014"
    DISCOUNT_LIMIT_EXCEEDED = "E-POS-001"
    # 20261222120000: a line priced below the cost the stock carried. The first is the warning the
    # till clears by acknowledging the named lines; the second is the owner's policy refusing it
    # outright, which no acknowledgement can clear. Two codes rather than one because the screen
    # does something different with each: offer the override, or tell the cashier to fetch a
    # manager / fix the price.
    SALE_BELOW_COST_ACK_REQUIRED = "E-POS-002"
    SALE_BELOW_COST_REFUSED = "E-POS-003"
    ERECEIPT_REJECTED = "E-ETA-001"
    ERECEIPT_REFERENCE_MISSING = "E-ETA-002"
    ERECEIPT_NOT_REISSUABLE = "E-ETA-003"
    ERECEIPT_REAUTH_FAILED = "E-ETA-004"
    ERECEIPT_REAUTH_THROTTLED = "E-ETA-005"
    ERECEIPT_PERMISSION_DENIED = "E-ETA-006"
    TT_REPORT_FAILED = "E-TT-001"
    # Branch transfers (20261222140000). Its own family rather than another E-POS: a transfer is not
    # a till operation, it is a document two branches sign, and the code is what the screen switches
    # on. E-TRF-001 is the only member.
    TRANSFER_INVALID_STATE = "E-TRF-001"
    PACK_SERIAL_DUPLICATE = "E-TT-002"
    PACK_SERIAL_MISMATCH = "E-TT-003"
    SYNC_CONFLICT = "E-SYN-001"
    # A SALE'S TOTAL MOVED BETWEEN THE QUOTE AND THE PAY PRESS. Its own code rather than
    # E-SYN-001, because the till answers E-SYN-001 with "invoice number conflict - retry the
    # sale", and retrying a sale whose total changed is the one thing that must not happen: the
    # cashier already told the customer a figure. This code means "re-price, show the difference,
    # and ask before charging the new total".
    PRICE_CHANGED = "E-PRC-001"
    # PRICES ARE AS OF NOW, AND A FUTURE DATE IS NOT A SCHEDULE. record_price accepts an
    # effective_date, and the version a future date creates becomes the CURRENT price the moment
    # it is written: current_price reads the open row and never looks at the date. So a date typed
    # as a plan
    # silently changes the price today - the one outcome nobody typing that date could have wanted.
    # They either meant to schedule it (v1 has no scheduled prices) or made a mistake, and both are
    # better served by a refusal than by a price change.
    PRICE_EFFECTIVE_IN_FUTURE = "E-PRC-002"
    PRINTER_NOT_CONFIGURED = "E-PRN-001"
    PRINTER_UNREACHABLE = "E-PRN-002"
    PAPER_NOT_THERMAL = "E-PRN-003"
    SESSION_ALREADY_OPEN = "E-CSH-001"
    SESSION_NOT_OPEN = "E-CSH-002"
    CASH_MOVEMENT_EXCEEDS_DRAWER = "E-CSH-003"
    CASH_MOVEMENT_REASON_INVALID = "E-CSH-004"
    # A sale needs a drawer to belong to: the till can clear this itself, in one
    # step, by opening the session (POST /cashier/sessions/open). It is not a
    # dead end like a missing tax credential, which is why refusing is right
    # here and wrong there.
    SESSION_REQUIRED_FOR_SALE = "E-CSH-005"
    # More than one drawer is open in the branch and this client is tied to none
    # of them, so the sale cannot be attributed to a drawer without a guess. A
    # guess does not fail loudly: it makes two Z reports wrong in opposite
    # directions, which is why this refuses instead of picking the newest.
    SESSION_AMBIGUOUS_FOR_SALE = "E-CSH-006"
    # The owner's rule (accepted 2026-12-14 23:50): a shift close needs a written
    # reason for any cash difference. Refused before anything is frozen, so the
    # cashier keeps an open session and the count they typed, and can explain it.
    CLOSE_DISCREPANCY_REASON_REQUIRED = "E-CSH-007"
    # A CASH PAYMENT TO A DISTRIBUTOR LEAVES THE DRAWER, SO IT NEEDS ONE. Its own code rather than
    # E-CSH-005: that message tells the cashier to open a shift "so the sale can be recorded", and
    # the person reading this one is paying a supplier. The alternative it names is real - money
    # that did not come out of the till is a bank or cheque payment - which is why this refusal is
    # a question the operator can answer in one step rather than a dead end.
    SUPPLIER_PAYMENT_NEEDS_A_DRAWER = "E-CSH-008"
    # WAVE 2 / B19 — exchange (الاستبدال)
    EXCHANGE_NOT_ALLOWED = "E-EXC-001"
    EXCHANGE_EMPTY = "E-EXC-002"
    EXCHANGE_DIFFERENCE_UNSETTLED = "E-EXC-003"
    # WAVE 2 / B18 — parked / held sale (تعليق البيع)
    PARKED_SALE_NOT_OPEN = "E-PRK-001"
    PARKED_SALE_EMPTY = "E-PRK-002"
    # THE SAME PERSON, A SECOND ACCOUNT. Not a validation failure: both rows are valid and
    # the pharmacist is the only one who can tell whether this is a sibling on a shared
    # number or a duplicate that would split the loyalty balance. 409 with the candidates.
    CUSTOMER_DUPLICATE = "E-CUS-001"
    # The field-encryption key is missing, so a national ID cannot be stored or matched.
    # Distinct from a validation failure: nothing the pharmacist typed is wrong, and the
    # remedy is a restore, not a correction.
    CUSTOMER_KEY_UNAVAILABLE = "E-CUS-002"
    # Somebody else saved this customer while the form was open. A conflict, not a validation
    # failure: the request was well formed and the answer is "reload and re-apply".
    CUSTOMER_STALE = "E-CUS-003"
    # Somebody asked to see the identifiers of a person whose data was erased. 409, not 404: the
    # account exists and the refusal is the point - returning the numbers would undo a deletion
    # request, and the erasure is supposed to be irreversible.
    CUSTOMER_ERASED = "E-CUS-004"
    PRESCRIPTION_REQUIRED = "E-RX-001"
    PRESCRIPTION_EXCEEDED = "E-RX-002"
    PRESCRIPTION_INVALID = "E-RX-003"
    # A CONTROLLED SUBSTANCE IS NOT A CASHIER'S TO HAND OVER (plan 4.8, decided 30 Dec 2026). The
    # register that EDA and the Ministry read is written by whoever rang the sale, and a sale of a
    # controlled item by somebody who is not a pharmacist is a register entry with no pharmacist
    # behind it. Its own code, because the screen has to say which of the two facts it is - "this
    # needs a prescription" and "this needs a pharmacist" send the counter to different places.
    CONTROLLED_DISPENSE_REQUIRES_PHARMACIST = "E-RX-004"
    NOT_FOUND = "E-GEN-001"
    BACKUP_KEY_EXPORT_REQUIRED = "E-SET-001"
    BACKUP_FAILED = "E-BKP-001"
    BACKUP_BUSY = "E-BKP-002"
    BACKUP_INVALID = "E-BKP-003"
    BACKUP_RESTORE_REAUTH = "E-BKP-004"
    MAINTENANCE_ACTIVE = "E-BKP-005"
    BACKUP_RESTORE_FAILED = "E-BKP-006"
    # The restore ran and was rolled back on purpose: a post-restore migration exceeded its deadline
    # and the device was put back. Distinct from BACKUP_RESTORE_FAILED on purpose. The backup file
    # was valid and the device is intact, so the operator's next move is to retry, not to hunt for
    # another backup.
    BACKUP_RESTORE_ROLLED_BACK = "E-BKP-007"
    # P4-M1 (licensing) — statuses/HTTP mapping live in the gate (M2) and
    # docs/phase4-execution-plan-licensing.md §7. Same commit closes the E-SYS-001
    # precedent (used as a literal in main.py, defined in TS only until now).
    UNEXPECTED = "E-SYS-001"
    # Wave 1 §1: PostgreSQL died mid-operation. A stable code so the POS can
    # say "the sale was not recorded, retry" instead of a generic failure.
    DB_UNAVAILABLE = "E-SYS-002"
    #: Every pool connection is busy. Distinct from a licence refusal and from a dead
    #: database so a client can tell "try again in a moment" from "this device is not
    #: licensed" and from "the database is gone". Carries Retry-After.
    DEVICE_BUSY = "E-SYS-003"
    LICENSE_REQUIRED = "E-LIC-001"
    LICENSE_READ_ONLY = "E-LIC-002"
    LICENSE_INVALID_SIGNATURE = "E-LIC-003"
    LICENSE_DEVICE_MISMATCH = "E-LIC-004"
    LICENSE_EXPIRED = "E-LIC-005"
    LICENSE_TAMPER_DETECTED = "E-LIC-006"
    LICENSE_STATE_ERROR = "E-LIC-007"
    LICENSE_KEY_LOST = "E-LIC-008"
    LICENSE_KEYSTORE_UNAVAILABLE = "E-LIC-009"
    LICENSE_REVOKED = "E-LIC-010"
    LICENSE_HWID_UNAVAILABLE = "E-LIC-011"
    #: THE CLOCK WAS SET FORWARD ONCE AND THE CHAIN VERIFIES. Not a tamper: nobody rewrote the
    #: history, a wrong timezone or a CMOS battery did. Its own code because its cure is its own - a
    #: licence issued at or after this device's last activation (licensing/status_words.py:29).
    #: Before this, the status had no code at all and the shell fell back to E-LIC-001, telling a
    #: pharmacy to activate a licence it already had.
    LICENSE_CLOCK_AHEAD = "E-LIC-012"
    #: THE CLOCK AND THE LICENCE DISAGREE and the chain does not verify a clean history. Its own
    #: code so it stops borrowing E-LIC-006: an integrity failure is an accusation, and a clock that
    #: disagrees is not one.
    #: A STATUS WORD THIS BUILD DOES NOT KNOW. The gate's last branch answered E-LIC-001
    #: ("activation required") for any state it did not recognise, so a device carrying a status
    #: word written by a different build was told to activate a licence it already had - the same
    #: defect the clock words had, one layer down. Its own code, and the shell renders the same code
    #: rather than inventing one.
    LICENSE_STATE_UNKNOWN = "E-LIC-014"
    DDI_ACK_REQUIRED = "E-DDI-001"
    DDI_ACK_MISMATCH = "E-DDI-002"
    DDI_PERMISSION_DENIED = "E-DDI-003"
    DDI_CHECK_FAILED = "E-DDI-004"
    DDI_REAUTH_FAILED = "E-DDI-005"
    DDI_ACK_INVALID = "E-DDI-006"
    DDI_REAUTH_LOCKED = "E-DDI-007"
    CREDIT_CUSTOMER_REQUIRED = "E-CRD-001"
    CREDIT_NOT_ALLOWED = "E-CRD-002"
    CREDIT_LIMIT_EXCEEDED = "E-CRD-003"
    COLLECTION_EXCEEDS_BALANCE = "E-CRD-004"
    STORE_CREDIT_CUSTOMER_REQUIRED = "E-CRD-005"
    STORE_CREDIT_INSUFFICIENT = "E-CRD-006"
    DISCOUNT_APPROVAL_REQUIRED = "E-DSC-001"
    DISCOUNT_APPROVAL_INVALID = "E-DSC-002"
    DISCOUNT_APPROVER_NOT_AUTHORIZED = "E-DSC-003"
    # A buying-plan line already has a decision. Its own code rather than a validation failure:
    # the request was well formed and the answer is "this was decided, here is the record" - the
    # first decision is what the pharmacy acted on and a second one would replace evidence.
    PLAN_LINE_ALREADY_DECIDED = "E-PLN-001"

    # An expense is corrected by being reversed, and one expense is reversed once. The
    # second request is a question with an answer, not a validation failure: the
    # reversal is in the ledger, and a second one would net the expense twice.
    EXPENSE_ALREADY_REVERSED = "E-EXP-001"

    # First-run onboarding (installer): the catalog import job + the finish gate.
    CATALOG_IMPORT_BUSY = "E-CAT-015"
    CATALOG_IMPORT_RETRY_NOT_ALLOWED = "E-CAT-016"
    CATALOG_IMPORT_INTERRUPTED = "E-CAT-017"
    CATALOG_IMPORT_FAILED = "E-CAT-018"
    PRICE_BELOW_COST = "E-CAT-019"
    SETUP_NOT_READY = "E-SET-002"

    # Mobile (R1) — plan Rev 5.9 §5.6. Append-only: nothing above is redefined.
    MOB_TOKEN_EXPIRED = "E-MOB-001"  # noqa: S105 - error code, not a secret
    MOB_PROOF_REJECTED = "E-MOB-002"

    # Multi-till gateway: the registry change could not be made true at the edge
    # (gateway off, no secret, no active till, or the gateway did not reload).
    TILL_GATEWAY_FAILED = "E-TIL-001"
    TILL_ADDRESS_TAKEN = "E-TIL-002"
    MOB_DEVICE_NOT_APPROVED = "E-MOB-003"
    MOB_DEVICE_REVOKED = "E-MOB-004"
    MOB_NO_ACCESS = "E-MOB-005"
    MOB_BRANCH_REQUIRED = "E-MOB-006"
    MOB_APP_OUTDATED = "E-MOB-007"
    MOB_PAIRING_INVALID = "E-MOB-008"
    MOB_REAPPROVAL_REQUIRED = "E-MOB-009"
    MOB_REAPPROVAL_CODE_INVALID = "E-MOB-010"

    # A create call that posts money or stock must be safe to retry: the key is
    # what makes the retry land on the same row instead of a second one.
    IDEMPOTENCY_KEY_REQUIRED = "E-IDM-001"
    # Text that would reach a receipt carries a control character the printer
    # would read as a command (printing/sanitize.py strips it; this refuses it).
    UNPRINTABLE_TEXT = "E-VAL-002"
    TAX_REGISTRATION_INVALID = "E-VAL-003"
    ETA_QR_REQUIRED = "E-VAL-004"
    ETA_SUBMISSION_UNAVAILABLE = "E-VAL-005"
    ETA_SYSTEM_UNAVAILABLE = "E-VAL-006"


# Fallback messages in English (the neutral request-language fallback; the
# frontend translates codes via i18n — ar is the default locale there).
_FALLBACK_MESSAGES: dict[str, str] = {
    # THE TWO PRIVACY REFUSALS THE SCREENS RAISE (plan 4.9 and 4.12, 30 Dec 2026). The web had both
    # sentences in Arabic, so the screen read fine while every other client - the mobile build, a
    # release-prep script, an installer log, the person answering a support call - read "Unexpected
    # error." A refusal a pharmacist can meet from a screen belongs here, not on an allowlist.
    ErrorCode.DEVICE_DISK_UNENCRYPTED: (
        "This device's disk is not encrypted, so a sale cannot be recorded on it. Reading, "
        "exporting and backups still work; encrypt the disk, or use the owner's documented "
        "exception for this device."
    ),
    ErrorCode.ERASURE_NEEDS_CROSS_BRANCH_AUTHORITY: (
        "This person is a customer of more than one branch, so erasing them needs the owner's "
        "authority. Ask the owner to perform the erasure."
    ),
    # THREE CODES HAD NO SENTENCE ON THE WIRE, and the web hid it: the screen translates the CODE,
    # so these looked fine in Arabic and read "Unexpected error." in the mobile client, in a
    # release-prep script, in an installer log, and to whoever answers the support call. The role
    # code is the one a person meets (the roles screen raises it); the two stock ones are raised by
    # the settings form.
    ErrorCode.STOCK_CEILING_BELOW_TRIGGER: (
        "The stock cap is below the reorder trigger, so an order can never reach it. "
        "Raise the cap or lower the trigger."
    ),
    ErrorCode.STOCK_REORDER_BELOW_SAFETY: (
        "The order point is below the safety stock, so the order is raised after the buffer is "
        "spent. "
        "Raise the order point to the safety stock or more, or lower the safety stock."
    ),
    # THE FOUR THE CUSTOMERS LANE ADDED, each with the sentence a person reads. Without one the wire
    # says "Unexpected error." to every client that is not the web app, which is how a code with no
    # fallback stays invisible: the web translates the code and looks right.
    ErrorCode.CUSTOMER_DUPLICATE: (
        "This looks like a person who already has an account: same name or phone. Open the "
        "existing account, or confirm this is someone else before saving a second one."
    ),
    ErrorCode.CUSTOMER_KEY_UNAVAILABLE: (
        "The key that protects national IDs is not available on this device, so the ID cannot be "
        "stored or matched. Restore the key, then try again."
    ),
    ErrorCode.CUSTOMER_STALE: (
        "Someone else saved this customer while you were editing. Reload the page, check what "
        "changed, and apply your edit again."
    ),
    ErrorCode.CUSTOMER_ERASED: (
        "This person asked for their data to be erased, so their identifiers are gone and "
        "cannot be shown again. The account still exists; the numbers do not."
    ),
    # THE BUYING PLAN'S FIRST CODE, added by the decision-trail slice with no fallback: the web
    # translates the code and looked right, and every other client would have read "Unexpected
    # error." at the moment a buyer tried to change a decision the pharmacy had already acted on.
    ErrorCode.PLAN_LINE_ALREADY_DECIDED: (
        "This line has already been decided. The first decision is what the pharmacy acted on, and "
        "a second one would replace that record."
    ),
    ErrorCode.EXPENSE_ALREADY_REVERSED: (
        "This expense has already been reversed. The reversal is in the ledger; correct the "
        "corrected expense instead, or ask a manager to review the reversal."
    ),
    ErrorCode.NO_BRANCH_ASSIGNED: (
        "This account has no branch assigned yet. Ask an administrator to assign one, then try "
        "again."
    ),
    ErrorCode.PASSWORD_CHANGE_REQUIRED: (
        "This account is still using a password an administrator set. Change it before continuing."
    ),
    ErrorCode.STOCK_INSUFFICIENT: "Insufficient stock.",
    ErrorCode.STOCK_RECORDS_DISAGREE: (
        "The stock screens and the shelf records disagree for this product: the screen shows "
        "more than the till can dispense. Rebuild the stock cache (Inventory > rebuild) or "
        "recount the product, then try again."
    ),
    ErrorCode.BATCH_EXPIRED: "Batch is expired or quarantined.",
    # E-STK-010 shipped in the stocktake approval without a sentence here, and the guard in
    # tests/licensing/test_the_clock_words_name_their_cure.py found it: a client that is not this
    # web app read "Unexpected error." for a refusal that is entirely ordinary - the count was
    # approved already and the shelf did not move twice.
    ErrorCode.STOCKTAKE_ALREADY_APPROVED: (
        "This stocktake was approved already and the shelf was adjusted once. There is nothing "
        "to retry."
    ),
    ErrorCode.STOCK_NOT_RECEIVED: (
        "This product has not been received into this branch yet. Receive the delivery and it "
        "can be sold; there is no stock to sell before that."
    ),
    # THE RULE THE DATABASE ALREADY NAMED. A client that is not this web app used to read
    # "Unexpected error." for a refusal an owner can act on in one edit.
    ErrorCode.PACK_UNIT_PRICE_ABOVE_CAP: (
        "A pack's worth at this unit price costs more than the pack's own price. Lower the unit "
        "price, or raise the pack price, and save again."
    ),
    # A refusal the till can clear itself. The sentence travels with the code, so a
    # client that is not this web app (the mobile build, the release-prep scripts,
    # an installer log) reads a reason instead of "Unexpected error." - which
    # teaches support that a refusal with a reason is a crash.
    ErrorCode.SESSION_REQUIRED_FOR_SALE: (
        "No shift is open, so the sale cannot be recorded. Open a shift first, then try again."
    ),
    ErrorCode.SESSION_AMBIGUOUS_FOR_SALE: (
        "More than one shift is open in this branch and this sale cannot be placed on a "
        "drawer. Close the extra shifts, or open a shift of your own, then try again."
    ),
    # 21 Dec: six codes a person meets with no sentence on the wire. The web already
    # had both languages, so the Arabic screen read fine while the mobile client, the
    # release-prep scripts and the support engineer's log read "Unexpected error." The
    # server sentences say the same thing as the screen, so the two cannot contradict
    # each other when a client shows the wire text instead of translating the code.
    ErrorCode.RETURN_TENDER_MISMATCH: (
        "This refund leaves in a different way from how the sale was paid. It needs the "
        "branch manager's approval and a reason; write the reason and create it again."
    ),
    ErrorCode.SUBJECT_NOT_FOUND: (
        "There is no record for this person. It may have been deleted, or their identity "
        "erased already."
    ),
    ErrorCode.SUBJECT_ALREADY_ERASED: (
        "This person's identity is already erased, and it cannot be erased a second time."
    ),
    ErrorCode.CONSENT_ALREADY_RECORDED: (
        "A consent for this purpose is already on file. Withdraw it first, then record "
        "the new one."
    ),
    ErrorCode.CONSENT_NOT_FOUND: "There is no consent on file for this purpose to withdraw.",
    ErrorCode.NOTICE_VERSION_UNKNOWN: (
        "That privacy notice version is not known here. Update the app, then record the "
        "consent again."
    ),
    # 17 Dec (0006b): four codes a person meets, not an operator working a process.
    # E-SYS-002 is the one that matters most - it is what a dead database returns,
    # and "Unexpected error." during an outage is the worst sentence in the product.
    ErrorCode.DEVICE_BUSY: "The device is busy right now. Try again in a moment.",
    ErrorCode.DB_UNAVAILABLE: (
        "The pharmacy database is not responding and the operation was not saved. "
        "Try again in a moment."
    ),
    ErrorCode.TILL_GATEWAY_FAILED: (
        "The change could not be applied at the gateway, so nothing was saved. "
        "Check that the gateway service is running, then try again."
    ),
    ErrorCode.DISCOUNT_LIMIT_EXCEEDED: (
        "The discount is over your limit. Ask a manager to approve it."
    ),
    ErrorCode.SALE_BELOW_COST_ACK_REQUIRED: (
        "This sale sells at least one line below what it cost. Acknowledge the line to complete "
        "the sale, or correct the price first."
    ),
    ErrorCode.SALE_BELOW_COST_REFUSED: (
        "This branch does not sell below cost. Correct the price, or ask the owner to change the "
        "setting."
    ),
    ErrorCode.TRADE_NAME_TAKEN: (
        "That trade name is already used by another product. Make the name distinct or use "
        "the existing product."
    ),
    ErrorCode.VALIDATION_FAILED: "Validation failed.",
    ErrorCode.IDEMPOTENCY_KEY_REQUIRED: (
        "An Idempotency-Key header is required for this request so a retry cannot "
        "create a second record. Send a unique key (8-80 characters)."
    ),
    ErrorCode.UNPRINTABLE_TEXT: ("This text contains control characters that cannot be printed."),
    ErrorCode.TAX_REGISTRATION_INVALID: (
        "The tax registration number must be 9 digits, as shown on the tax card."
    ),
    ErrorCode.ETA_QR_REQUIRED: (
        "Turn on the receipt QR before enrolling this branch in ETA e-receipt."
    ),
    ErrorCode.ETA_SUBMISSION_UNAVAILABLE: (
        "ETA e-receipt cannot be enabled for this branch until its setup is complete. "
        "Complete the listed items, then retry."
    ),
    ErrorCode.ETA_SYSTEM_UNAVAILABLE: ("The country e-invoice system is not ETA e-receipt."),
    ErrorCode.ERECEIPT_REFERENCE_MISSING: (
        "The ETA receipt reference is missing; this receipt cannot be printed as an e-receipt."
    ),
    ErrorCode.TILL_ADDRESS_TAKEN: "A till is already using this address.",
    ErrorCode.UNAUTHORIZED: "Authentication required.",
    ErrorCode.PERMISSION_DENIED: "Permission denied.",
    ErrorCode.ACCOUNT_LOCKED: "Account temporarily locked after repeated failed attempts.",
    ErrorCode.CSRF_FAILED: "CSRF verification failed.",
    ErrorCode.RATE_LIMITED: "Too many requests. Try again later.",
    ErrorCode.USERNAME_TAKEN: "Username is already taken.",
    ErrorCode.BARCODE_TAKEN: "Barcode is already registered.",
    ErrorCode.GTIN_INVALID: "The GTIN fails its GS1 check digit.",
    ErrorCode.CATALOG_BATCH_STAGE: "The catalog batch is not in the stage this action needs.",
    ErrorCode.CATALOG_IDENTITY_MISMATCH: (
        "This product has an identity record; change the definition there."
    ),
    ErrorCode.CATALOG_PRICE_MANAGED: (
        "This pack's price is managed by price versions; record a new version."
    ),
    ErrorCode.CATALOG_BATCH_TRANSITION: "That catalog batch stage change is not allowed.",
    ErrorCode.CATALOG_BATCH_DUPLICATE_SOURCE: (
        "A catalog batch with this exact source content already exists."
    ),
    ErrorCode.CATALOG_FACT_NOT_REVIEWABLE: "This fact cannot be reviewed in its current state.",
    ErrorCode.CATALOG_BATCH_ROLLBACK_CONFLICT: (
        "A newer released batch changed the same records; roll that one back first."
    ),
    ErrorCode.CATALOG_QUARANTINE_DECIDED: (
        "This held row was already decided; a decision is not rewritten."
    ),
    ErrorCode.CATALOG_QUARANTINE_STILL_HELD: (
        "This row is still held: no licence holder can be named for it."
    ),
    ErrorCode.CATALOG_QUARANTINE_ALREADY_IN_CATALOG: (
        "This row names a product the catalog already holds; nothing was added or changed."
    ),
    ErrorCode.CATALOG_QUARANTINE_NO_MATCH: (
        "No product in the catalog carries this name, so there is nothing to recognize."
    ),
    ErrorCode.ERECEIPT_REJECTED: "E-receipt was rejected.",
    ErrorCode.ERECEIPT_REAUTH_FAILED: (
        "Re-issuing a receipt replaces a document the authority already holds, so it needs the "
        "password of the person doing it."
    ),
    ErrorCode.ERECEIPT_REAUTH_THROTTLED: (
        "Too many failed password attempts. Wait a few minutes before trying again."
    ),
    ErrorCode.ERECEIPT_NOT_REISSUABLE: (
        "This e-receipt cannot be re-issued. Only a receipt the authority marked Invalid is "
        "re-issued, because that is the repair the authority documents for it."
    ),
    ErrorCode.ERECEIPT_PERMISSION_DENIED: (
        "Issuing a replacement for an e-receipt needs the compliance permission "
        "(compliance.ereceipt). Ask a manager or the account owner to do it, or to give your "
        "role that permission."
    ),
    ErrorCode.TT_REPORT_FAILED: "Track & trace report failed.",
    ErrorCode.TRANSFER_INVALID_STATE: (
        "This transfer is not in the state that action needs. A draft is sent, a sent transfer "
        "is received, and only a draft can be cancelled."
    ),
    ErrorCode.PACK_SERIAL_DUPLICATE: "Duplicate pack serial (GTIN + serial).",
    ErrorCode.PACK_SERIAL_MISMATCH: "Scanned serial is not from a batch dispensed in this sale.",
    ErrorCode.SYNC_CONFLICT: "Synchronization conflict.",
    ErrorCode.PRICE_CHANGED: (
        "The total changed since the cart was priced - re-check it with the customer before "
        "taking the money."
    ),
    ErrorCode.PRICE_EFFECTIVE_IN_FUTURE: (
        "This price was recorded as of today, and scheduled prices are not supported: a future "
        "date would change the price now. Enter the price when it starts."
    ),
    ErrorCode.PRINTER_NOT_CONFIGURED: "No receipt printer is configured on this device.",
    ErrorCode.PRINTER_UNREACHABLE: "Could not reach the receipt printer.",
    ErrorCode.PAPER_NOT_THERMAL: "Branch paper size is not 80mm thermal.",
    ErrorCode.SESSION_ALREADY_OPEN: "A cash session is already open for this cashier.",
    ErrorCode.SESSION_NOT_OPEN: "The cash session is not open.",
    ErrorCode.CASH_MOVEMENT_EXCEEDS_DRAWER: "The drawer does not hold that much cash.",
    ErrorCode.CASH_MOVEMENT_REASON_INVALID: "The reason does not fit this cash movement.",
    ErrorCode.CLOSE_DISCREPANCY_REASON_REQUIRED: (
        "The drawer does not match its expected cash and a written reason is required."
    ),
    ErrorCode.SUPPLIER_PAYMENT_NEEDS_A_DRAWER: (
        "Cash paid to a distributor comes out of the drawer, so a shift has to be open to record "
        "it. Open the drawer first - or record the payment as a bank transfer or a cheque if the "
        "money did not come from the till."
    ),
    ErrorCode.EXCHANGE_NOT_ALLOWED: (
        "This invoice was not paid at the counter; use a return and a new sale."
    ),
    ErrorCode.EXCHANGE_EMPTY: "An exchange needs returned lines and replacement lines.",
    ErrorCode.EXCHANGE_DIFFERENCE_UNSETTLED: (
        "The difference between the replacement and the returned goods must be settled."
    ),
    ErrorCode.PARKED_SALE_NOT_OPEN: "This parked sale is no longer open.",
    ErrorCode.PARKED_SALE_EMPTY: "A parked sale needs at least one cart line.",
    ErrorCode.PRESCRIPTION_REQUIRED: "This medication requires a linked prescription.",
    ErrorCode.PRESCRIPTION_EXCEEDED: "Quantity exceeds what remains on the prescription.",
    ErrorCode.PRESCRIPTION_INVALID: "Prescription item does not match this medication.",
    ErrorCode.CONTROLLED_DISPENSE_REQUIRES_PHARMACIST: (
        "A controlled substance can only be dispensed by a pharmacist."
    ),
    ErrorCode.NOT_FOUND: "The requested resource was not found.",
    ErrorCode.BACKUP_KEY_EXPORT_REQUIRED: (
        "Export and store the offline backup key before finishing setup."
    ),
    ErrorCode.BACKUP_FAILED: "The backup operation failed.",
    ErrorCode.BACKUP_BUSY: "Another maintenance operation is already running.",
    ErrorCode.BACKUP_INVALID: "The selected backup file is invalid or incompatible.",
    ErrorCode.BACKUP_RESTORE_REAUTH: "Owner password verification failed.",
    ErrorCode.MAINTENANCE_ACTIVE: "The system is temporarily unavailable for maintenance.",
    ErrorCode.BACKUP_RESTORE_FAILED: "The backup restore operation failed.",
    ErrorCode.BACKUP_RESTORE_ROLLED_BACK: (
        "The restore was rolled back: a post-restore migration exceeded its deadline. "
        "The device is on its previous database and retrying is safe."
    ),
    ErrorCode.CREDIT_CUSTOMER_REQUIRED: "A credit sale needs a customer.",
    ErrorCode.CREDIT_NOT_ALLOWED: "Credit is not enabled for this customer.",
    ErrorCode.CREDIT_LIMIT_EXCEEDED: "The sale would exceed the customer's credit limit.",
    ErrorCode.COLLECTION_EXCEEDS_BALANCE: "The collection is larger than the customer's balance.",
    ErrorCode.STORE_CREDIT_CUSTOMER_REQUIRED: "Store credit needs a customer.",
    ErrorCode.STORE_CREDIT_INSUFFICIENT: "The customer's store credit is not enough.",
    ErrorCode.DISCOUNT_APPROVAL_REQUIRED: "This discount needs manager approval.",
    ErrorCode.DISCOUNT_APPROVAL_INVALID: (
        "The discount approval is invalid, expired or already used."
    ),
    ErrorCode.DISCOUNT_APPROVER_NOT_AUTHORIZED: "The approver cannot approve discounts.",
    ErrorCode.CATALOG_IMPORT_BUSY: "Another catalog import is already running on this device.",
    ErrorCode.CATALOG_IMPORT_RETRY_NOT_ALLOWED: "This import cannot be retried.",
    ErrorCode.CATALOG_IMPORT_INTERRUPTED: "The import stopped before it finished.",
    ErrorCode.CATALOG_IMPORT_FAILED: "The catalog import failed.",
    # THE PRICE-SETTING END'S OWN REFUSAL, and it has to carry a sentence on the wire: the shell's
    # gate refuses a code with no fallback, so a code added for a screen without one is a code that
    # answers an empty string to whoever is not reading the dictionary.
    ErrorCode.PRICE_BELOW_COST: (
        "This price is below what the item cost, so every sale at it loses money. "
        "Confirm the price to set it anyway."
    ),
    ErrorCode.SETUP_NOT_READY: "The install is not ready yet; finish the open steps first.",
    ErrorCode.UNEXPECTED: "Unexpected error.",
    ErrorCode.LICENSE_REQUIRED: "License activation required.",
    ErrorCode.LICENSE_READ_ONLY: "License expired — the system is in read-only mode.",
    ErrorCode.LICENSE_INVALID_SIGNATURE: "The license file is invalid.",
    ErrorCode.LICENSE_DEVICE_MISMATCH: "This license is bound to a different device.",
    ErrorCode.LICENSE_EXPIRED: "This license has expired.",
    ErrorCode.LICENSE_TAMPER_DETECTED: "License integrity check failed — contact support.",
    ErrorCode.LICENSE_STATE_ERROR: "License state is temporarily unavailable — retrying.",
    ErrorCode.LICENSE_KEY_LOST: (
        "License key is missing from this device — restore it or contact support."
    ),
    ErrorCode.LICENSE_KEYSTORE_UNAVAILABLE: (
        "Device security keys are unavailable — restore the device keys before activating."
    ),
    ErrorCode.LICENSE_CLOCK_AHEAD: (
        "This device's clock is ahead of its own licence record, so the licence cannot be checked. "
        "A licence issued on or after this device's last activation clears it — import that "
        "licence, "
        "or contact support."
    ),
    ErrorCode.LICENSE_STATE_UNKNOWN: (
        "This device is in a licence state this build does not recognise, so it cannot be checked. "
        "Contact support and quote the status shown in settings."
    ),
    ErrorCode.LICENSE_REVOKED: ("This licence was revoked — the system is in read-only mode."),
    ErrorCode.LICENSE_HWID_UNAVAILABLE: (
        "Windows PowerShell could not be found on this machine, so the licence cannot be "
        "checked here. Contact support."
    ),
    ErrorCode.DDI_ACK_REQUIRED: "Drug interaction acknowledgment is required before sale.",
    ErrorCode.DDI_ACK_MISMATCH: "Basket changed after acknowledgment — re-check interactions.",
    ErrorCode.DDI_PERMISSION_DENIED: "Permission denied to acknowledge drug interactions.",
    ErrorCode.DDI_CHECK_FAILED: "Drug interaction check could not be completed.",
    ErrorCode.DDI_REAUTH_FAILED: "Pharmacist re-authentication failed.",
    ErrorCode.DDI_ACK_INVALID: "Interaction acknowledgment token is invalid, expired, or used.",
    ErrorCode.DDI_REAUTH_LOCKED: "Too many failed re-authentication attempts.",
    ErrorCode.MOB_TOKEN_EXPIRED: "Session expired. Sign in again.",
    ErrorCode.MOB_PROOF_REJECTED: "Device proof was rejected.",
    ErrorCode.MOB_DEVICE_NOT_APPROVED: "This device is waiting for approval.",
    ErrorCode.MOB_DEVICE_REVOKED: "This device was revoked. Pair it again.",
    ErrorCode.MOB_NO_ACCESS: "This account is not allowed to use the mobile app.",
    ErrorCode.MOB_BRANCH_REQUIRED: "Choose a branch.",
    ErrorCode.MOB_APP_OUTDATED: "This app version is no longer supported. Update it.",
    ErrorCode.MOB_PAIRING_INVALID: "The pairing code is invalid or expired.",
    ErrorCode.MOB_REAPPROVAL_REQUIRED: "A backup was restored. Re-approve this device.",
    ErrorCode.MOB_REAPPROVAL_CODE_INVALID: "The re-approval code is invalid or expired.",
}


class ApiError(Exception):
    """Raised by services/routers; converted to the unified envelope by main.py."""

    def __init__(
        self,
        code: str,
        http_status: int,
        message: str | None = None,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.code = code
        self.http_status = http_status
        self.message = message or _FALLBACK_MESSAGES.get(code, "Unexpected error.")
        self.details = details
        #: Response headers this refusal must carry (Retry-After on a busy device).
        self.headers = headers
        super().__init__(self.message)


def error_envelope(code: str, message: str, details: Any = None) -> dict[str, Any]:
    """Unified ApiResponse error shape (CLAUDE.md)."""
    body: dict[str, Any] = {"success": False, "error": {"code": code, "message": message}}
    if details is not None:
        body["error"]["details"] = details
    return body


def success_envelope(data: Any, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    """Unified ApiResponse success shape (CLAUDE.md)."""
    body: dict[str, Any] = {"success": True, "data": data}
    if meta is not None:
        body["meta"] = meta
    return body
