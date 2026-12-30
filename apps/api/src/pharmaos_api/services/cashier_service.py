"""Cash sessions (P1-M10): open/close, drawer math, and the Z-report.

Rules:
- ONE open session per cashier per branch (service check + partial unique
  index backstop for races — same pattern as invoice numbering).
- Drawer math (P2-M7 update): expected_cash = opening_float + Σ(payments.amount
  WHERE method='cash' AND cash_session_id=session). payments is the SIGNED
  money ledger (+amount for a sale receipt, -amount for a refund — see
  payment_service/return_service), so this single sum is NET of any cash
  refunds issued during the session — a return's cash outflow reduces the
  drawer exactly like a sale's cash inflow increases it. Sale/refund payment
  rows are distinguished by their FK (invoice_id vs return_id), not by the
  sign of amount, so a future zero-amount sale is still counted correctly.
  Tendered/change cancel out (tendered in, change back out — a cash sale nets
  +total), so they stay invoice-sourced (customer receipt math) and do NOT
  enter the expected-cash formula.
- Close FREEZES expected/counted/discrepancy on the row — a shift's Z numbers
  never drift when later data changes. cash_session.closed is audited in the
  SAME transaction, and so is a nonzero discrepancy: if the close rolls back
  there was no close, so the discrepancy record belongs to that close and rolls
  back with it.
- WAVE 2 / B-16: cash paid in/out of the drawer outside a sale lives in
  cash_movements (signed, append-only) and enters expected_cash:
  expected = opening_float + cash payments - cash expenses + Σ(movements).
  Recording a movement and closing the drawer both lock the session row, so a
  movement can never slip in between close's summary and its frozen numbers.
- ONE drawer choke point for money leaving the drawer (B-16 follow-up):
  lock_open_session/lock_session take the cash_sessions row lock and
  require_drawer_covers re-reads the live balance under it. A movement, a cash
  refund and a cash expense ALL go through that pair, so no outflow can commit
  between another outflow's balance read and its own write. Without it a
  pay-out and a cash refund fired together both passed their own check and the
  drawer read -30.00 (the refund booked a payment row and never touched
  cash_sessions, so the movement's in-transaction summary never saw it).
- Day filtering uses the DATABASE's date cast of created_at/opened_at — the
  device runs in the pharmacy's local timezone, matching the local-day
  invoice-numbering convention (INV-YYYYMMDD-…).
"""

import datetime as dt
import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import cast as t_cast

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, CashMovement, CashSession, Till, User
from pharmaos_api.services import (
    anchor_log_service,
    audit_service,
    idempotency,
    numbering,
    tax_service,
)
from pharmaos_api.timeutil import pharmacy_today

_ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


async def get_open_session(
    session: AsyncSession, *, branch_id: uuid.UUID, cashier_id: uuid.UUID
) -> CashSession | None:
    """The cashier's open drawer in this branch (used by the sale flow — no commit)."""
    return (
        await session.execute(
            select(CashSession).where(
                CashSession.branch_id == branch_id,
                CashSession.cashier_id == cashier_id,
                CashSession.status == "open",
                CashSession.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()


async def lock_open_session(
    session: AsyncSession, *, branch_id: uuid.UUID, cashier_id: uuid.UUID
) -> CashSession | None:
    """The cashier's open drawer in this branch, ROW-LOCKED (SELECT … FOR UPDATE).

    Half of the single serialisation point for cash leaving a drawer; the other
    half is require_drawer_covers, which must be called with the row this
    returns. Every outflow path (movement, cash refund, cash expense) locks the
    same row before it reads the balance, so two outflows can never both decide
    they fit.
    """
    return (
        await session.execute(
            select(CashSession)
            .where(
                CashSession.branch_id == branch_id,
                CashSession.cashier_id == cashier_id,
                CashSession.status == "open",
                CashSession.is_deleted.is_(False),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()


async def lock_session(session: AsyncSession, session_id: uuid.UUID) -> CashSession | None:
    """One cash session by id, ROW-LOCKED — the same lock lock_open_session takes.

    Used by paths that already hold the session id (a refund carries the id on
    its credit note) instead of the cashier, so they serialise against the
    drawer exactly like a movement does.
    """
    return (
        await session.execute(
            select(CashSession)
            .where(CashSession.id == session_id, CashSession.is_deleted.is_(False))
            .with_for_update()
        )
    ).scalar_one_or_none()


async def resolve_sale_drawer(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    cashier_id: uuid.UUID,
    till_id: uuid.UUID | None = None,
) -> CashSession:
    """The drawer a sale lands in, or a refusal the till can clear.

    THE RULE (decided 17 Dec): a sale belongs to a drawer and to a person, and
    the drawer belongs to the BRANCH, not to whoever opened it — in a real
    pharmacy the till is handed over mid-shift and the same drawer rings sales
    for three cashiers. So the sale must not require the seller to own the open
    session; it must carry its own cashier and land in the right drawer.

    The order is TILL BEFORE PERSON, because the money goes where the till is:
      1. the open session on the till this client is standing at, whoever opened
         it — the handover case, and the cash physically goes into that drawer;
      2. else the seller's own open session;
      3. else the branch's single open session, when there is exactly one;
      4. else refuse: E-CSH-005 when no drawer is open at all, E-CSH-006 when
         several are open and none can be placed on this client.
    Putting the seller first (the obvious reading) would put the cash in the
    seller's drawer while the physical notes went into someone else's — the
    exact reconciliation error this gate exists to prevent.

    Case 4 is never resolved by picking the most recently opened drawer: a wrong
    guess is not visible until the count is short, while a refusal at the counter
    costs ten seconds. It is reachable because nothing binds a device to a till —
    a till is found by network address at open time — so its real fix is at
    enrolment, not here.

    Every candidate is taken FOR UPDATE for the same reason the outflow paths
    take it: a close racing a sale would otherwise freeze a drawer summary that
    never saw this sale's cash.
    """
    if till_id is not None:
        on_till = (
            await session.execute(
                select(CashSession)
                .where(
                    CashSession.branch_id == branch_id,
                    CashSession.till_id == till_id,
                    CashSession.status == "open",
                    CashSession.is_deleted.is_(False),
                )
                .order_by(CashSession.opened_at.desc(), CashSession.id.desc())
                .limit(1)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if on_till is not None:
            return on_till

    own = await lock_open_session(session, branch_id=branch_id, cashier_id=cashier_id)
    if own is not None:
        return own

    branch_open = list(
        (
            await session.execute(
                select(CashSession)
                .where(
                    CashSession.branch_id == branch_id,
                    CashSession.status == "open",
                    CashSession.is_deleted.is_(False),
                )
                .order_by(CashSession.opened_at.desc(), CashSession.id.desc())
                .limit(2)
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    if len(branch_open) == 1:
        return branch_open[0]
    if branch_open:
        raise ApiError(ErrorCode.SESSION_AMBIGUOUS_FOR_SALE, 409)
    raise ApiError(ErrorCode.SESSION_REQUIRED_FOR_SALE, 409)


async def require_drawer_covers(
    session: AsyncSession, *, drawer: CashSession, amount: Decimal, outflow: str
) -> None:
    """Refuse a cash outflow larger than the LOCKED drawer holds (one rule).

    `drawer` MUST already be row-locked by the caller (lock_open_session /
    lock_session) and still open; the balance is read inside that lock, which is
    what makes the check race-free against every other outflow. `outflow` names
    the caller (movement | refund | expense | collection reversal) so the refusal
    says which path was stopped.
    """
    summary = await session_summary(session, drawer)
    available = Decimal(str(summary["expected_cash"]))
    if _q2(amount) > available:
        raise ApiError(
            ErrorCode.CASH_MOVEMENT_EXCEEDS_DRAWER,
            409,
            details=[{"drawer_cash": str(available), "outflow": outflow}],
        )


async def _open_clash(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    cashier_id: uuid.UUID,
    till_id: uuid.UUID | None,
) -> dict[str, str | None] | None:
    """The open session that refused this one, named - own drawer first, then the till's."""
    own = await get_open_session(session, branch_id=branch_id, cashier_id=cashier_id)
    row = own
    if row is None and till_id is not None:
        row = (
            (
                await session.execute(
                    select(CashSession).where(
                        CashSession.branch_id == branch_id,
                        CashSession.till_id == till_id,
                        CashSession.status == "open",
                        CashSession.is_deleted.is_(False),
                    )
                )
            )
            .scalars()
            .first()
        )
    if row is None:
        return None
    return {
        "open_session_id": str(row.id),
        "opened_by": str(row.cashier_id),
        "till_id": str(row.till_id) if row.till_id else None,
        "reason": "own" if own is not None else "till",
    }


async def get_session(session: AsyncSession, session_id: uuid.UUID) -> CashSession:
    row = (
        await session.execute(
            select(CashSession).where(
                CashSession.id == session_id, CashSession.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Cash session not found.")
    return row


async def open_session(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    opening_float: Decimal,
    till_id: uuid.UUID | None = None,
) -> CashSession:
    if opening_float < 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Negative opening float.")
    branch = await session.get(Branch, branch_id)
    if branch is None or branch.is_deleted or not branch.is_active:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown branch.")
    if till_id is not None:
        # A till belongs to one branch; a session opened on it in another branch is
        # a client/gateway mistake, not a drawer to merge into a report later.
        till = await session.get(Till, till_id)
        if till is None or till.is_deleted or till.branch_id != branch_id:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, 422, message="Unknown till for this branch."
            )

    # THE PRE-CHECK IS THE COURTESY; THE CONSTRAINTS ARE THE AUTHORITY. Ask first, so the
    # ordinary refusal names the drawer in the way without a failed insert - and ask about the
    # TILL as well as about the cashier, because `uq_cash_sessions_open_per_till` is what makes a
    # drawer a drawer. The check is deliberately not trusted to win: the insert below runs inside
    # a SAVEPOINT so that when another cashier takes the till first, the violation costs the
    # savepoint and not the transaction - the refusal can still be read out of the database.
    clash = await _open_clash(session, branch_id=branch_id, cashier_id=actor.id, till_id=till_id)
    if clash is not None:
        raise ApiError(ErrorCode.SESSION_ALREADY_OPEN, 409, details=[clash])

    row = CashSession(
        branch_id=branch_id,
        cashier_id=actor.id,
        till_id=till_id,
        opening_float=_q2(opening_float),
        # The day the drawer belongs to is recorded when it opens: a drawer open across
        # midnight holds two calendar days' sales, and its Z is about the session.
        business_day=pharmacy_today(),
        created_by=actor.id,
    )
    session.add(row)
    try:
        # The savepoint is the whole point: `session.rollback()` here would throw away the
        # caller's transaction (and, in the test harness, the fixtures' seeded rows), and a
        # connection left mid-abort cannot answer the question "which drawer is open".
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as exc:  # partial-unique backstop (open race)
        # WHICH DRAWER IS ALREADY OPEN IS THE ANSWER THE CASHIER NEEDS. The refusal used to
        # be a bare 409, so a cashier standing at a drawer another cashier opened could not
        # tell "my own shift is still open" from "this till is someone else's today".
        session.expunge(row)
        clash = await _open_clash(
            session, branch_id=branch_id, cashier_id=actor.id, till_id=till_id
        )
        raise ApiError(
            ErrorCode.SESSION_ALREADY_OPEN,
            409,
            details=[clash] if clash is not None else None,
        ) from exc
    await audit_service.record(
        session,
        AuditAction.CASH_SESSION_OPENED,
        actor=actor,
        branch_id=branch_id,
        entity_type="cash_session",
        entity_id=row.id,
        metadata={
            "opening_float": str(_q2(opening_float)),
            "till_id": str(till_id) if till_id else None,
        },
    )
    await session.flush()
    await session.refresh(row)
    return row


async def closed_by_display(
    session: AsyncSession, ids: set[uuid.UUID | None]
) -> dict[uuid.UUID, str]:
    """The name for each `closed_by` id, in ONE query.

    A read payload that carries `closed_at` has to carry who closed it, and a screen that has to
    make a second request to learn a name will one day print the id. One query for the set, so a
    hundred-row list costs one lookup rather than a hundred - and the fallback is the username,
    because a full name is optional on a user row and an empty string beside "closed by" reads as
    "nobody".
    """
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    rows = (
        await session.execute(
            select(User.id, User.full_name, User.username).where(User.id.in_(wanted))
        )
    ).all()
    return {r[0]: (r[1] or r[2]) for r in rows}


def reported_expected(
    cash_session: CashSession, summary: dict[str, str | int]
) -> tuple[Decimal, Decimal]:
    """(expected to report, cash that moved after the close) for one drawer.

    A closed drawer's expected_cash is a RECORD - it was computed when the count was made and it is
    the base the discrepancy beside it was measured against - so recomputing it later and printing
    it beside that frozen discrepancy produces three figures that do not add up the moment a cash
    refund lands on the closed drawer. An open drawer's expected IS live: that is what "should be in
    the drawer now" means. The difference is returned rather than discarded, so a caller can name
    the movement instead of hiding it.
    """
    live = Decimal(str(summary["expected_cash"]))
    if cash_session.status == "closed" and cash_session.expected_cash is not None:
        frozen = Decimal(str(cash_session.expected_cash))
        return frozen, live - frozen
    return live, _ZERO


async def session_summary(session: AsyncSession, cash_session: CashSession) -> dict[str, str | int]:
    """Live drawer summary for one session.

    cash_total/card_total are NET money movement for the session — sourced from
    the payments ledger (P2-M7), so a cash refund issued mid-shift correctly
    reduces expected_cash instead of being invisible to the drawer math (the
    pre-P2-M7 invoice-only sum ignored refunds entirely). tendered/change stay
    invoice-sourced (customer receipt math only).
    """
    pay_rows = (await session.execute(text("""
                SELECT method, COALESCE(SUM(amount), 0) AS net,
                       COUNT(*) FILTER (WHERE invoice_id IS NOT NULL) AS sale_n,
                       COUNT(*) FILTER (WHERE return_id IS NOT NULL) AS refund_n,
                       COALESCE(-SUM(amount) FILTER (WHERE return_id IS NOT NULL), 0) AS refunded,
                       COALESCE(SUM(amount) FILTER (WHERE ledger_entry_id IS NOT NULL), 0) AS coll
                FROM payments
                WHERE cash_session_id = :s AND NOT is_deleted
                GROUP BY method
                """).bindparams(s=cash_session.id))).all()
    pay = {r[0]: r for r in pay_rows}
    cash_pay = pay.get("cash")
    card_pay = pay.get("card")
    credit_pay = pay.get("store_credit")

    cash_total = Decimal(cash_pay[1]) if cash_pay else _ZERO

    # C5 — cash expenses paid out of THIS drawer reduce expected cash (a cash
    # expense not accounted for would surface as a phantom overage at close).
    exp_row = (await session.execute(text("""
                SELECT COUNT(*), COALESCE(SUM(amount), 0)
                FROM expenses
                WHERE cash_session_id = :s AND NOT is_deleted AND payment_method = 'cash'
                """).bindparams(s=cash_session.id))).one()
    cash_expense_count = int(exp_row[0])
    cash_expenses = Decimal(exp_row[1])
    mv_row = (await session.execute(text("""
                SELECT COUNT(*) FILTER (WHERE amount > 0),
                       COALESCE(SUM(amount) FILTER (WHERE amount > 0), 0),
                       COUNT(*) FILTER (WHERE amount < 0),
                       COALESCE(-SUM(amount) FILTER (WHERE amount < 0), 0),
                       COUNT(*) FILTER (WHERE reason_code = 'supplier_payment'),
                       COALESCE(-SUM(amount) FILTER (WHERE reason_code = 'supplier_payment'), 0)
                FROM cash_movements
                WHERE cash_session_id = :s AND NOT is_deleted
                """).bindparams(s=cash_session.id))).one()
    movements_in = Decimal(mv_row[1])
    movements_out = Decimal(mv_row[3])
    # CASH OUT TO SUPPLIERS IS ALREADY INSIDE cash_out_total AND INSIDE expected_cash - it is one
    # of the outflows the drawer equation subtracts. It is returned separately because the shift's
    # close has to be able to say "of which 4,000.00 went to distributors": a generic "cash out"
    # line answers what left the till, not where the money went, and the owner reads the sheet for
    # the second question. Subtracting it from cash_out_total instead would break the printed
    # equation (float + cash - expenses + in - out = expected), which is checked on paper.
    supplier_payment_count = int(mv_row[4])
    supplier_payments = Decimal(mv_row[5])
    expected = _q2(
        cash_session.opening_float + cash_total - cash_expenses + movements_in - movements_out
    )

    tc_row = (await session.execute(text("""
                SELECT COALESCE(SUM(tendered_amount), 0), COALESCE(SUM(change_amount), 0)
                FROM invoices
                WHERE cash_session_id = :s AND NOT is_deleted AND status = 'completed'
                  AND tendered_amount IS NOT NULL
                """).bindparams(s=cash_session.id))).one()

    # THE COUNT IS THE SUM OF THE CARD'S OWN BADGES: payments + cash expenses + deposits +
    # withdrawals. Cash expenses are in it because cash leaving the drawer for an expense is a
    # movement by any reading, and the card prints two of them on the same row as the sentence that
    # used to ignore them. THE REFUND IS NOT IN IT, and the fixture is why it left on 22 Dec: 100.00
    # was refunded and only 60 of that in cash, so a refund is not necessarily a drawer movement at
    # all - counting it counted money the drawer never saw, in the direction that overstates. The
    # refund stays where the card already carries it, in money: the sales tile's net figure and the
    # footer's refunds total, beside cash_refund_count.
    cash_payment_count = int(cash_pay[2]) if cash_pay else 0
    cash_refund_count = int(cash_pay[3]) if cash_pay else 0
    return {
        "cash_payment_count": cash_payment_count,
        "cash_count": cash_payment_count + cash_expense_count + int(mv_row[0]) + int(mv_row[2]),
        "cash_total": str(_q2(cash_total)),
        "cash_refund_count": cash_refund_count,
        "cash_refunded": str(_q2(Decimal(cash_pay[4]))) if cash_pay else str(_ZERO),
        "card_count": int(card_pay[2]) if card_pay else 0,
        "card_total": str(_q2(Decimal(card_pay[1]))) if card_pay else str(_ZERO),
        "card_refund_count": int(card_pay[3]) if card_pay else 0,
        "card_refunded": str(_q2(Decimal(card_pay[4]))) if card_pay else str(_ZERO),
        # Debt collected from customers this shift (already inside cash_total /
        # card_total — shown separately so the drawer math is explainable).
        "cash_collections": str(_q2(Decimal(cash_pay[5]))) if cash_pay else str(_ZERO),
        "card_collections": str(_q2(Decimal(card_pay[5]))) if card_pay else str(_ZERO),
        "store_credit_refunded": str(_q2(Decimal(credit_pay[4]))) if credit_pay else str(_ZERO),
        "cash_expense_count": cash_expense_count,
        "cash_expenses": str(_q2(cash_expenses)),
        "cash_in_count": int(mv_row[0]),
        "cash_in_total": str(_q2(movements_in)),
        "cash_out_count": int(mv_row[2]),
        "cash_out_total": str(_q2(movements_out)),
        # The part of cash_out_total that settled a distributor's invoice (20261225000400).
        "supplier_payment_count": supplier_payment_count,
        "supplier_payments": str(_q2(supplier_payments)),
        "tendered_total": str(_q2(Decimal(tc_row[0]))),
        "change_total": str(_q2(Decimal(tc_row[1]))),
        "expected_cash": str(expected),
    }


MOVEMENT_REASONS: dict[str, tuple[str, ...]] = {
    "in": ("float_topup", "owner_deposit", "other_in"),
    "out": ("safe_drop", "change_purchase", "other_out"),
}

#: THE REASON A SUPPLIER PAYMENT CARRIES OUT OF THE DRAWER (20261225000400).
#:
#: It is in the drawer's closed set - the database constraint lists it beside the four above - but
#: it is deliberately NOT in MOVEMENT_REASONS, because it is not a reason a bare drawer movement may
#: choose. A movement with this reason settles a supplier_ledger_entries row, and the migration
#: makes that link compulsory in both directions: a supplier_payment without a ledger row is
#: refused, and a movement that names a ledger row must be a supplier_payment. The only writer is
#: supplier_service.pay_supplier, which writes the ledger row and the movement in one transaction.
#:
#: A cashier who needs to record "I handed 4,000 to the distributor's rep" must therefore do it as a
#: supplier payment, not as an outflow with a note: the note would never reach the supplier's
#: balance, and the balance is the other half of the same fact.
#: THE REASON A SUPPLIER PAYMENT REVERSAL CARRIES BACK INTO THE DRAWER (20261230006000).
#:
#: The mirror of the constant below, and it is in the drawer's closed set beside it: money IN
#: against a `supplier_payment_reversal` ledger row. Like `supplier_payment` it is deliberately NOT
#: in MOVEMENT_REASONS - it is not a reason a bare drawer movement may choose - and the pairing
#: check refuses it in either direction without the row it names.
SUPPLIER_REVERSAL_REASON = "supplier_payment_reversal"
SUPPLIER_PAYMENT_REASON = "supplier_payment"


async def drawer_for_supplier_payment(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    cashier_id: uuid.UUID,
    till_id: uuid.UUID | None = None,
) -> CashSession:
    """The locked drawer a cash supplier payment leaves, or a refusal that says what to do.

    The drawer is resolved by the SALE resolver (till before person, then the seller's own, then the
    branch's single open one) rather than by "the caller's session": the money comes out of the
    till the person is standing at, which is the same reason a sale lands there. A supplier payment
    recorded by a manager with no session of their own at a counter that has one must reduce THAT
    counter's drawer, or the two drawers are each out by half the payment in opposite directions.

    Its two refusals are translated rather than passed through: E-CSH-005/006 tell the reader to
    open a shift "so the sale can be recorded", and this is not a sale. The detail keeps which case
    it was, because "no drawer is open" and "three are open and I cannot tell which is yours" are
    two different jobs for the person at the counter.
    """
    try:
        return await resolve_sale_drawer(
            session, branch_id=branch_id, cashier_id=cashier_id, till_id=till_id
        )
    except ApiError as exc:
        if exc.code == ErrorCode.SESSION_REQUIRED_FOR_SALE:
            raise ApiError(
                ErrorCode.SUPPLIER_PAYMENT_NEEDS_A_DRAWER, 409, details=[{"reason": "none_open"}]
            ) from exc
        if exc.code == ErrorCode.SESSION_AMBIGUOUS_FOR_SALE:
            raise ApiError(
                ErrorCode.SUPPLIER_PAYMENT_NEEDS_A_DRAWER,
                409,
                details=[{"reason": "several_open"}],
            ) from exc
        raise


async def record_movement(
    session: AsyncSession,
    *,
    actor: User,
    cash_session: CashSession,
    direction: str,
    amount: Decimal,
    reason_code: str,
    note: str | None,
    idempotency_key: str | None = None,
    supplier_ledger_entry_id: uuid.UUID | None = None,
) -> CashMovement:
    """Pay cash into / out of an OPEN drawer (B-16).

    A pay-out can never exceed what the drawer should hold (expected cash): the
    count would otherwise go negative and the shortage would be hidden. The
    session row lock and the in-transaction summary come from the shared drawer
    choke point (lock_session + require_drawer_covers), which a cash refund and a
    cash expense take too, so the check is race-free against every outflow — not
    only against another movement.

    `supplier_ledger_entry_id` is the only way to post a `supplier_payment`, and it is required
    for that reason (20261225000400): the movement and the supplier's ledger row are one payment,
    so a bare outflow cannot claim to be one and a supplier payment cannot be written without it.
    """
    allowed = MOVEMENT_REASONS.get(direction, ())
    if supplier_ledger_entry_id is not None:
        # A supplier movement names the ledger row it settles, and WHICH row depends on the
        # direction: money out settles a payment, money back in undoes one (20261230006000).
        allowed = (
            (*allowed, SUPPLIER_PAYMENT_REASON)
            if direction == "out"
            else (*allowed, SUPPLIER_REVERSAL_REASON)
        )
    if direction not in MOVEMENT_REASONS or reason_code not in allowed:
        raise ApiError(ErrorCode.CASH_MOVEMENT_REASON_INVALID, 422)
    if reason_code in (SUPPLIER_PAYMENT_REASON, SUPPLIER_REVERSAL_REASON) and (
        supplier_ledger_entry_id is None
    ):
        # Reachable only if a caller finds the constant and passes it without a ledger row. The
        # database refuses it too (chk_cash_movement_supplier_link); this is the sentence.
        raise ApiError(ErrorCode.CASH_MOVEMENT_REASON_INVALID, 422)
    value = _q2(amount)
    if value <= 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Amount must be positive.")
    clean_note = note.strip() if note and note.strip() else None
    if reason_code.startswith("other") and clean_note is None:
        raise ApiError(ErrorCode.CASH_MOVEMENT_REASON_INVALID, 422)

    # F-05: a pay-out retried after a timeout must not leave the drawer twice.
    idem_fingerprint: str | None = None
    if idempotency_key is not None:
        idem_fingerprint = idempotency.fingerprint(
            {
                "cash_session_id": str(cash_session.id),
                "direction": direction,
                "amount": str(value),
                "reason_code": reason_code,
                "note": clean_note,
            }
        )
        await idempotency.lock(
            session,
            branch_id=cash_session.branch_id,
            actor_id=actor.id,
            key=idempotency_key,
        )
        existing = await idempotency.replay(
            session,
            CashMovement,
            branch_id=cash_session.branch_id,
            actor_id=actor.id,
            key=idempotency_key,
            fingerprint_value=idem_fingerprint,
            conflict_message="Idempotency key was already used for a different movement.",
        )
        if existing is not None:
            return t_cast(CashMovement, existing)

    locked = await lock_session(session, cash_session.id)
    if locked is None or locked.status != "open":
        raise ApiError(ErrorCode.SESSION_NOT_OPEN, 409)
    cash_session = locked
    if direction == "out":
        await require_drawer_covers(session, drawer=locked, amount=value, outflow="movement")
    # A DOCUMENT NUMBER, FROM THE ONE RULE (20261229000900). A movement had only a day, an amount
    # and a note, so "which movement?" when the count and the report disagreed had nothing to quote.
    row = await numbering.insert_numbered(
        session,
        branch_id=cash_session.branch_id,
        doc_type=numbering.CASH_MOVEMENT,
        constraint="uq_cash_movements_number",
        allocate=lambda: numbering.next_number(
            session, branch_id=cash_session.branch_id, doc_type=numbering.CASH_MOVEMENT
        ),
        build=lambda number: CashMovement(
            branch_id=cash_session.branch_id,
            movement_number=number,
            cash_session_id=cash_session.id,
            direction=direction,
            amount=value if direction == "in" else -value,
            reason_code=reason_code,
            note=clean_note,
            supplier_ledger_entry_id=supplier_ledger_entry_id,
            created_by=actor.id,
            updated_by=actor.id,
            idempotency_key=idempotency_key,
            idempotency_fingerprint=idem_fingerprint,
        ),
        conflict_message="Movement number collision — retry the movement.",
    )
    await session.flush()
    await audit_service.record(
        session,
        AuditAction.CASH_MOVEMENT_RECORDED,
        actor=actor,
        branch_id=cash_session.branch_id,
        entity_type="cash_session",
        entity_id=cash_session.id,
        metadata={
            "movement_id": str(row.id),
            "direction": direction,
            "amount": str(value),
            "reason_code": reason_code,
            "note": clean_note,
            "supplier_ledger_entry_id": (
                str(supplier_ledger_entry_id) if supplier_ledger_entry_id else None
            ),
        },
    )
    await session.flush()
    await session.refresh(row)
    # insert_numbered hands back whatever `build` produced, typed as the model it was built from;
    # the cast is the same one this module already uses for the idempotency replay above.
    return t_cast(CashMovement, row)


async def list_movements(session: AsyncSession, cash_session: CashSession) -> list[CashMovement]:
    return list(
        (
            await session.execute(
                select(CashMovement)
                .where(CashMovement.cash_session_id == cash_session.id)
                .where(CashMovement.is_deleted.is_(False))
                .order_by(CashMovement.created_at, CashMovement.id)
            )
        ).scalars()
    )


async def post_close_refunds(
    session: AsyncSession,
    cash_session: CashSession,
    closed_by_name: str | None = None,
) -> dict[str, object]:
    """Cash that left THIS drawer after it was counted and closed.

    The frozen figures are never recomputed - a close is a record. What the Z can do honestly is
    say what moved afterwards, and WHEN it was asked: a report that prints a different
    "moved after" figure today than it printed at 23:04 is a document that changed, and a document
    that changes is not a record. So this carries its own `as_of`.

    The state this creates, named rather than left implicit: a pharmacy that closes for a week has
    one closed session whose post-close section keeps growing with nobody reading it. That is not
    an error - the refunds are real and belong to that drawer - but nothing chases them, so the
    figure is only ever seen by whoever reprints the Z.
    """
    if cash_session.closed_at is None:
        return {
            "count": 0,
            "cash_total": "0.00",
            "as_of": None,
            "applies": False,
            "closed_at": None,
            "closed_by": None,
            "closed_by_name": None,
        }
    row = (
        await session.execute(
            text("""
                SELECT COUNT(*), COALESCE(SUM(-amount), 0)
                FROM payments
                WHERE cash_session_id = :s AND NOT is_deleted AND method = 'cash'
                  AND return_id IS NOT NULL AND created_at > :closed_at
                """),
            {"s": cash_session.id, "closed_at": cash_session.closed_at},
        )
    ).one()
    return {
        "count": int(row[0]),
        "cash_total": str(_q2(Decimal(row[1]))),
        "as_of": dt.datetime.now(dt.UTC).isoformat(),
        "closed_at": cash_session.closed_at.isoformat(),
        "closed_by": str(cash_session.closed_by) if cash_session.closed_by else None,
        "closed_by_name": closed_by_name,
        "applies": True,
    }


async def close_session(
    session: AsyncSession,
    *,
    actor: User,
    cash_session: CashSession,
    counted_cash: Decimal,
    notes: str | None = None,
    idempotency_key: str | None = None,
) -> CashSession:
    """Close the drawer: freeze expected/counted/discrepancy + audit.

    cashier.close_session belongs to super_admin/branch_manager (the matrix) —
    the router enforces it; the service accepts any actor so the CLI/tests can
    exercise the flow directly.
    """
    # Serialise with record_movement: a movement committed after the summary
    # below would otherwise be missing from the frozen expected cash.
    await session.refresh(cash_session, with_for_update=True)

    # A CLOSE RETRIED AFTER A LOST RESPONSE IS NOT AN ERROR. It used to answer 409
    # SESSION_NOT_OPEN, which is the same answer a manager closing the drawer underneath you
    # gets - so the screen showed an error for its own success and the cashier could not tell
    # the two apart. A retry that carries this close's key, or one that repeats the same count
    # by the person who closed it, is answered with the frozen figures.
    idem_fingerprint: str | None = None
    if idempotency_key is not None:
        idem_fingerprint = idempotency.fingerprint(
            {
                "cash_session_id": str(cash_session.id),
                "counted_cash": str(_q2(counted_cash)),
                "notes": (notes or "").strip() or None,
            }
        )
        await idempotency.lock(
            session,
            branch_id=cash_session.branch_id,
            actor_id=actor.id,
            key=idempotency_key,
        )

    if cash_session.status != "open":
        if idempotency_key is not None and idem_fingerprint is not None:
            existing = await idempotency.replay(
                session,
                CashSession,
                branch_id=cash_session.branch_id,
                actor_id=actor.id,
                owner_id=cash_session.created_by,
                key=idempotency_key,
                fingerprint_value=idem_fingerprint,
                conflict_message="Idempotency key was already used for a different close.",
            )
            if existing is not None:
                return t_cast(CashSession, existing)
        if (
            cash_session.closed_by == actor.id
            and cash_session.counted_cash is not None
            and _q2(counted_cash) == cash_session.counted_cash
        ):
            return cash_session
        raise ApiError(ErrorCode.SESSION_NOT_OPEN, 409)
    if counted_cash < 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Negative counted cash.")

    summary = await session_summary(session, cash_session)
    expected = Decimal(str(summary["expected_cash"]))
    counted = _q2(counted_cash)
    discrepancy = _q2(counted - expected)
    # THE SHEET IS STORED HERE, AS IT WAS COMPUTED, THE MOMENT THE DRAWER CLOSES (20261229001400).
    # session_summary is live by design - it is the drawer's running truth - so a Z printed a month
    # later used to be a recomputation of the same shift with whatever had landed on it since. The
    # frozen expected_cash and the post-close figure already told half of that story; this stores
    # the whole document, so the paper and the row cannot disagree.
    cash_session.z_document = dict(summary)

    # The owner's rule (accepted 2026-12-14 23:50): "shift close (cash
    # reconciliation, written reason for any difference)". A difference of any size
    # closes only with an explanation, and the refusal lands BEFORE anything is
    # frozen: the session stays open and the count the cashier typed is still theirs
    # to explain. Refusing after the freeze would punish the honest shortfall.
    clean_notes = notes.strip() if notes and notes.strip() else None
    if discrepancy != 0 and clean_notes is None:
        direction = "short" if discrepancy < 0 else "over"
        raise ApiError(
            ErrorCode.CLOSE_DISCREPANCY_REASON_REQUIRED,
            422,
            message=(
                f"The drawer is {direction} {abs(discrepancy)} and a written reason is "
                "required to close it."
            ),
            details={"direction": direction, "amount": str(abs(discrepancy))},
        )

    cash_session.status = "closed"
    cash_session.closed_at = dt.datetime.now(dt.UTC)
    cash_session.closed_by = actor.id
    cash_session.expected_cash = expected
    cash_session.counted_cash = counted
    cash_session.discrepancy = discrepancy
    cash_session.closing_notes = clean_notes
    cash_session.updated_by = actor.id
    if idempotency_key is not None:
        cash_session.idempotency_key = idempotency_key
        cash_session.idempotency_fingerprint = idem_fingerprint

    # WHOSE DRAWER, COUNTED BY WHOM. The audit named the actor and the session id, so "which
    # cashier's drawer did this manager close" could only be answered by joining a table that
    # can change. The question a pharmacist asks when the money is short is answered here.
    metadata = {
        "expected_cash": str(expected),
        "counted_cash": str(counted),
        "discrepancy": str(discrepancy),
        "cash_total": str(summary["cash_total"]),
        "card_total": str(summary["card_total"]),
        "cash_in_total": str(summary["cash_in_total"]),
        "cash_out_total": str(summary["cash_out_total"]),
        "drawer_owner_id": str(cash_session.cashier_id),
        "till_id": str(cash_session.till_id) if cash_session.till_id else None,
        "opened_at": cash_session.opened_at.isoformat(),
        "closed_by": str(actor.id),
        "self_closed": actor.id == cash_session.cashier_id,
    }
    await audit_service.record(
        session,
        AuditAction.CASH_SESSION_CLOSED,
        actor=actor,
        branch_id=cash_session.branch_id,
        entity_type="cash_session",
        entity_id=cash_session.id,
        metadata=metadata,
    )
    # F-03: seal the audit chain head in the SAME transaction as the close. The
    # Z report prints the position and hash, so the seal exists on paper as well
    # as here — which is what makes deleting the last ledger row detectable at all
    # (a shorter chain verifies clean on its own).
    seal = (
        await session.execute(
            text(
                "SELECT chain_seq, row_hash FROM audit_chain_anchor("
                " :b, :s, 'session_close', :a)"
            ).bindparams(b=cash_session.branch_id, s=cash_session.id, a=actor.id)
        )
    ).first()
    await session.flush()
    await session.refresh(cash_session)
    if seal is not None:
        # F-03c: the same seal goes to the file outside the database, so a tail
        # deleted by someone with the database password is contradicted by it.
        anchor_log_service.append(chain_seq=int(str(seal[0])), row_hash=str(seal[1]))

    if discrepancy != 0:
        # IN THE REQUEST'S TRANSACTION, with the close it describes. This used to be
        # record_independent "so it persists regardless", which was the wrong test:
        # if this close rolls back there was no close, and a discrepancy recorded
        # against a close that did not happen is a false record, not a durable one.
        # One event, one commit - and, incidentally, no second connection competing
        # for the cash_sessions row this transaction is holding.
        await audit_service.record(
            session,
            AuditAction.CASH_SESSION_DISCREPANCY,
            actor=actor,
            branch_id=cash_session.branch_id,
            entity_type="cash_session",
            entity_id=cash_session.id,
            metadata=metadata,
        )
        await session.flush()
    return cash_session


async def document_day_is_closed(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    day: dt.date,
    cash_session_id: uuid.UUID | None = None,
) -> bool:
    """Was this day already counted and closed — i.e. was its total announced?

    The question a later correction has to ask before it touches a number somebody has
    already read. Two shapes, one answer:

    * the document knows its drawer — the drawer's own status decides, open or closed;
    * it does not (a sale rung up outside any session) — the day is closed when the branch
      had drawers that day and every one of them is closed. A day with no drawer at all was
      never announced by a count, so nothing is being rewritten.

    Used by cancellation_service to decide whether a cancellation is a settlement (plan
    ٣.٤/٣.٥) and by expense_service for the period lock on an expense (plan ٣.٧).
    """
    if cash_session_id is not None:
        status = (
            await session.execute(
                select(CashSession.status).where(CashSession.id == cash_session_id)
            )
        ).scalar_one_or_none()
        if status is not None:
            return bool(status == "closed")
    counts = (
        await session.execute(
            text("""
                SELECT COUNT(*) FILTER (WHERE status = 'open'), COUNT(*)
                FROM cash_sessions
                WHERE branch_id = :b AND business_day = :d AND NOT is_deleted
                """),
            {"b": branch_id, "d": day},
        )
    ).one()
    open_count, total = int(counts[0]), int(counts[1])
    return total > 0 and open_count == 0


async def list_sessions(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    day: dt.date | None = None,
    status: str | None = None,
) -> list[dict[str, object]]:
    """Sessions for the manager view (cashier name joined), newest first."""
    where = ["cs.branch_id = :b", "NOT cs.is_deleted"]
    params: dict[str, object] = {"b": branch_id}
    if day is not None:
        where.append("cs.business_day = :d")
        params["d"] = day
    if status is not None:
        where.append("cs.status = :st")
        params["st"] = status
    rows = (
        await session.execute(text(f"""
                SELECT cs.id, cs.status, cs.opening_float, cs.opened_at, cs.closed_at,
                       cs.expected_cash, cs.counted_cash, cs.discrepancy, cs.closing_notes,
                       u.username, u.full_name, cs.closed_by, cu.full_name, cu.username
                FROM cash_sessions cs JOIN users u ON u.id = cs.cashier_id
                LEFT JOIN users cu ON cu.id = cs.closed_by
                WHERE {" AND ".join(where)}
                ORDER BY cs.opened_at DESC, cs.id DESC
                LIMIT 100
                """).bindparams(**params))  # noqa: S608 (fragments are constant; values are bound)
    ).all()
    return [
        {
            "id": str(r[0]),
            "status": r[1],
            "opening_float": str(r[2]),
            "opened_at": r[3].isoformat(),
            "closed_at": r[4].isoformat() if r[4] else None,
            "expected_cash": str(r[5]) if r[5] is not None else None,
            "counted_cash": str(r[6]) if r[6] is not None else None,
            "discrepancy": str(r[7]) if r[7] is not None else None,
            "closing_notes": r[8],
            "cashier_username": r[9],
            "cashier_full_name": r[10],
            "closed_by": str(r[11]) if r[11] else None,
            "closed_by_name": (r[12] or r[13]) if r[11] else None,
        }
        for r in rows
    ]


async def day_report(
    session: AsyncSession, *, branch_id: uuid.UUID, day: dt.date
) -> dict[str, object]:
    """End-of-day Z-report: the branch's local-day GROSS sales by payment
    method, split between in-session sales and sales made outside any drawer
    session (e.g. a pharmacist selling without cashier.open_session) — this
    part is unchanged (still invoice-sourced; existing fields keep their exact
    meaning). P2-M7 adds a refunds breakdown (from the returns ledger, by
    refund_method) and net_total_sales = total_sales - total_refunds, so the
    day view stays consistent with the now refund-aware per-session math
    without changing what the pre-existing fields mean."""
    # Single-method invoices are bucketed from the invoice (unchanged); a split
    # ("mixed") invoice is bucketed from its payment lines so each drawer/card
    # total stays exact. For mixed, `n` counts payment lines, not invoices.
    rows = (await session.execute(text("""
                SELECT payment_method AS method,
                       (cash_session_id IS NOT NULL) AS in_session,
                       COUNT(*) AS n, COALESCE(SUM(total), 0) AS amount
                FROM invoices
                WHERE branch_id = :b AND NOT is_deleted AND status = 'completed'
                  AND payment_method <> 'mixed'
                  AND business_day = :d
                GROUP BY payment_method, (cash_session_id IS NOT NULL)
                UNION ALL
                SELECT p.method, (p.cash_session_id IS NOT NULL) AS in_session,
                       COUNT(*) AS n, COALESCE(SUM(p.amount), 0) AS amount
                FROM payments p
                JOIN invoices i ON i.id = p.invoice_id
                WHERE i.branch_id = :b AND NOT i.is_deleted AND i.status = 'completed'
                  AND i.payment_method = 'mixed' AND NOT p.is_deleted AND p.amount > 0
                  AND i.business_day = :d
                GROUP BY p.method, (p.cash_session_id IS NOT NULL)
                """).bindparams(b=branch_id, d=day))).all()

    def _bucket(method: str, in_session: bool) -> tuple[int, Decimal]:
        count = 0
        amount = _ZERO
        for r in rows:
            if r[0] == method and bool(r[1]) == in_session:
                count += int(r[2])
                amount += Decimal(r[3])
        return count, _q2(amount)

    cash_in_n, cash_in = _bucket("cash", True)
    card_in_n, card_in = _bucket("card", True)
    cash_out_n, cash_out = _bucket("cash", False)
    card_out_n, card_out = _bucket("card", False)
    # 20261222000300: an e-wallet (InstaPay, a telco wallet) and a bank transfer are
    # money the pharmacy RECEIVED, so they are sales like cash and card - but they are
    # not in the drawer, so they get their own lines rather than being folded into
    # either. A Z-report that called a wallet payment "cash" would overstate the
    # drawer by exactly the wallet takings.
    wallet_in_n, wallet_in = _bucket("wallet", True)
    wallet_out_n, wallet_out = _bucket("wallet", False)
    bank_in_n, bank_in = _bucket("bank_transfer", True)
    bank_out_n, bank_out = _bucket("bank_transfer", False)
    wallet_sales_n = wallet_in_n + wallet_out_n
    wallet_sales = _q2(wallet_in + wallet_out)
    bank_sales_n = bank_in_n + bank_out_n
    bank_sales = _q2(bank_in + bank_out)
    # WAVE 2 / D-03: the part of sales left on a customer's account (آجل). It is
    # gross sales but NOT money in the drawer/card terminal, so it has its own line.
    credit_in_n, credit_in = _bucket("credit", True)
    credit_out_n, credit_out = _bucket("credit", False)
    credit_n = credit_in_n + credit_out_n
    credit_sales = _q2(credit_in + credit_out)
    # WAVE 2 / D-04: sales paid with the customer's store credit — gross sales,
    # but no drawer/terminal money (the refund that issued it already left sales).
    sc_in_n, sc_in = _bucket("store_credit", True)
    sc_out_n, sc_out = _bucket("store_credit", False)
    store_credit_sales_n = sc_in_n + sc_out_n
    store_credit_sales = _q2(sc_in + sc_out)
    # WAVE 2 / B19: the trade-in value of an exchange, tendered on the replacement
    # invoice. It is gross sales (the customer bought the replacement at its full
    # price) and it moves no cash — the matching refund line on the credit note
    # carries the other half, so the day nets to the difference the customer paid.
    ex_in_n, ex_in = _bucket("exchange", True)
    ex_out_n, ex_out = _bucket("exchange", False)
    exchange_sales_n = ex_in_n + ex_out_n
    exchange_sales = _q2(ex_in + ex_out)
    total_sales = _q2(
        cash_in
        + card_in
        + cash_out
        + card_out
        + wallet_sales
        + bank_sales
        + credit_sales
        + store_credit_sales
        + exchange_sales
    )

    # Debt collected today (money IN from debtors) and debt cancelled by returns.
    # COLLECTIONS AND THEIR REVERSALS ARE TWO LINES, NOT ONE NETTED FIGURE. They used to be summed
    # together, so a 60.00 collection and its 60.00 reversal read as count 2, total 0.00 - the day
    # report said nothing happened twice. The arithmetic was right and the report was unreadable: a
    # netted figure that hides both halves of a movement is the same defect as a count without its
    # population. Collections are negative rows (money in), reversals positive (money back out), so
    # each total is reported as the positive amount it represents.
    collection_rows = (await session.execute(text("""
                SELECT method, entry_type, COUNT(*) AS n, SUM(amount) AS amount
                FROM customer_ledger_entries
                WHERE branch_id = :b AND NOT is_deleted
                  AND entry_type IN ('collection', 'collection_reversal')
                  AND business_day = :d
                GROUP BY method, entry_type
                """).bindparams(b=branch_id, d=day))).all()

    def _collection_bucket(method: str, entry_type: str) -> tuple[int, Decimal]:
        for r in collection_rows:
            if r[0] == method and r[1] == entry_type:
                # A collection's amount is negative; the money that came in is its magnitude. A
                # reversal's is positive; the money that went back out is the same magnitude.
                return int(r[2]), _q2(abs(Decimal(r[3])))
        return 0, _ZERO

    coll_cash_n, coll_cash = _collection_bucket("cash", "collection")
    coll_card_n, coll_card = _collection_bucket("card", "collection")
    coll_wallet_n, coll_wallet = _collection_bucket("wallet", "collection")
    coll_bank_n, coll_bank = _collection_bucket("bank_transfer", "collection")
    rev_cash_n, rev_cash = _collection_bucket("cash", "collection_reversal")
    rev_card_n, rev_card = _collection_bucket("card", "collection_reversal")
    rev_wallet_n, rev_wallet = _collection_bucket("wallet", "collection_reversal")
    rev_bank_n, rev_bank = _collection_bucket("bank_transfer", "collection_reversal")

    # A return of a credit sale may be paid partly by cancelling debt (a negative
    # `credit` payment line); only the remainder leaves the drawer/card terminal.
    refund_rows = (await session.execute(text("""
                SELECT r.refund_method,
                       COUNT(*) FILTER (WHERE r.total - COALESCE(rel.amt, 0) > 0) AS n,
                       COALESCE(SUM(r.total - COALESCE(rel.amt, 0)), 0) AS amount
                FROM returns r
                LEFT JOIN (
                    SELECT return_id, -SUM(amount) AS amt
                    FROM payments
                    WHERE method IN ('credit', 'exchange') AND return_id IS NOT NULL
                      AND NOT is_deleted
                    GROUP BY return_id
                ) rel ON rel.return_id = r.id
                WHERE r.branch_id = :b AND NOT r.is_deleted AND r.business_day = :d
                GROUP BY r.refund_method
                """).bindparams(b=branch_id, d=day))).all()
    relief_row = (await session.execute(text("""
                SELECT COUNT(*), COALESCE(-SUM(p.amount), 0)
                FROM payments p
                JOIN returns r ON r.id = p.return_id
                WHERE r.branch_id = :b AND NOT r.is_deleted AND NOT p.is_deleted
                  AND p.method = 'credit' AND r.business_day = :d
                """).bindparams(b=branch_id, d=day))).one()
    relief_n, relief_total = int(relief_row[0]), _q2(Decimal(relief_row[1]))

    def _refund_bucket(method: str) -> tuple[int, Decimal]:
        for r in refund_rows:
            if r[0] == method:
                return int(r[1]), _q2(Decimal(r[2]))
        return 0, _ZERO

    cash_refund_n, cash_refund = _refund_bucket("cash")
    card_refund_n, card_refund = _refund_bucket("card")
    credit_refund_n, credit_refund = _refund_bucket("store_credit")
    wallet_refund_n, wallet_refund = _refund_bucket("wallet")
    bank_refund_n, bank_refund = _refund_bucket("bank_transfer")

    # WAVE 2 / B19 — the part of a credit note applied to a replacement sale. It
    # is not money out of the drawer, but it IS a refund: the customer gave goods
    # back and the day's net sales only balance when both halves are counted.
    exchange_refund_row = (await session.execute(text("""
                SELECT COUNT(*), COALESCE(-SUM(p.amount), 0)
                FROM payments p
                JOIN returns r ON r.id = p.return_id
                WHERE r.branch_id = :b AND NOT r.is_deleted AND NOT p.is_deleted
                  AND p.method = 'exchange' AND r.business_day = :d
                """).bindparams(b=branch_id, d=day))).one()
    exchange_refund_n, exchange_refund = int(exchange_refund_row[0]), _q2(
        Decimal(exchange_refund_row[1])
    )
    total_refunds = _q2(
        cash_refund
        + card_refund
        + wallet_refund
        + bank_refund
        + credit_refund
        + relief_total
        + exchange_refund
    )

    # C5 — the day's expenses (by payment method, on their own expense_date).
    expense_rows = (await session.execute(text("""
                SELECT payment_method, COUNT(*) AS n, COALESCE(SUM(amount), 0) AS amount
                FROM expenses
                WHERE branch_id = :b AND NOT is_deleted AND expense_date = :d
                GROUP BY payment_method
                """).bindparams(b=branch_id, d=day))).all()

    def _expense_bucket(method: str) -> tuple[int, Decimal]:
        for r in expense_rows:
            if r[0] == method:
                return int(r[1]), _q2(Decimal(r[2]))
        return 0, _ZERO

    mv = (await session.execute(text("""
                SELECT COUNT(*) FILTER (WHERE amount > 0),
                       COALESCE(SUM(amount) FILTER (WHERE amount > 0), 0),
                       COUNT(*) FILTER (WHERE amount < 0),
                       COALESCE(-SUM(amount) FILTER (WHERE amount < 0), 0)
                FROM cash_movements m
                JOIN cash_sessions cs ON cs.id = m.cash_session_id
                WHERE m.branch_id = :b AND NOT m.is_deleted AND cs.business_day = :d
                """).bindparams(b=branch_id, d=day))).one()

    # CASH PAID TO DISTRIBUTORS OUT OF THE DAY'S DRAWERS (20261225000400), named on its own line.
    # It is already inside drawer_cash_out below; this is the split the owner reads for.
    supplier_row = (await session.execute(text("""
                SELECT COUNT(*), COALESCE(-SUM(m.amount), 0)
                FROM cash_movements m
                JOIN cash_sessions cs ON cs.id = m.cash_session_id
                WHERE m.branch_id = :b AND NOT m.is_deleted AND cs.business_day = :d
                  AND m.reason_code = 'supplier_payment'
                """).bindparams(b=branch_id, d=day))).one()

    # AN EXPENSE REVERSED AFTER THE DAY CLOSED IS NAMED, not folded into the day's total
    # (plan ٣.٧). The reversal keeps the day it corrects - the ledger's pairing rule forces that,
    # and it is what makes the branch total net to zero - so the day's expense figure moves. What
    # must not happen is that it moves with nothing to read: this counts the reversals written
    # after the last drawer of that day was counted, which is exactly the set that changed an
    # announced number.
    late_reversal_row = (
        await session.execute(
            text("""
                SELECT COUNT(*), COALESCE(SUM(e.amount), 0)
                FROM expenses e
                WHERE e.branch_id = :b AND NOT e.is_deleted
                  AND e.expense_date = :d AND e.amount < 0
                  AND e.created_at > COALESCE((
                        SELECT MAX(cs.closed_at) FROM cash_sessions cs
                        WHERE cs.branch_id = :b AND cs.business_day = :d
                          AND NOT cs.is_deleted AND cs.status = 'closed'
                      ), 'infinity'::timestamptz)
                """),
            {"b": branch_id, "d": day},
        )
    ).one()
    late_reversal_count = int(late_reversal_row[0])
    late_reversal_total = _q2(Decimal(late_reversal_row[1]))

    cash_exp_n, cash_exp = _expense_bucket("cash")
    card_exp_n, card_exp = _expense_bucket("card")
    bank_exp_n, bank_exp = _expense_bucket("bank_transfer")
    total_expenses = _q2(cash_exp + card_exp + bank_exp)

    # THE DAY'S VAT, FROM THE ONE TAX FUNCTION (plan ٣.١). It used to be summed here,
    # summed again in the inspection bundle with a different scope, and printed a third
    # time by the receipt. `vat_totals` reads the per-line snapshot, keeps returns as
    # their own component (plan ٣.٣) and carries the rate breakdown (plan ٣.٩), so the Z,
    # the bundle and the paper cannot answer the same question three ways.
    vat = await tax_service.vat_totals(session, branch_id=branch_id, date_from=day, date_to=day)
    vat_sales = _q2(vat.sales_vat)
    vat_returns = _q2(vat.returns_vat)
    # THE DAY CHANGED AFTER IT WAS ANNOUNCED (plan ٣.٤/٣.٥). An invoice cancelled after its
    # drawer closed leaves this day's sales, and its cancellation is a numbered settlement
    # document on this day naming exactly that difference. The day therefore reports three
    # figures: what is true now, the settlements that moved it, and what was announced at
    # the close - a number that changed silently is a number nobody can trust again.
    settlement_row = (
        await session.execute(
            text("""
                SELECT COUNT(*), COALESCE(-SUM(total), 0)
                FROM invoice_cancellations
                WHERE branch_id = :b AND NOT is_deleted AND business_day = :d
                  AND settlement_number IS NOT NULL
                """),
            {"b": branch_id, "d": day},
        )
    ).one()
    settlement_count = int(settlement_row[0])
    # NEGATIVE: the cancellation takes the invoice out of the day, so the document that names the
    # change names a reduction. `invoice_cancellations.total` stays what it always was - the amount
    # that was undone - and the sign is the report's, not the record's.
    settlements_total = _q2(Decimal(settlement_row[1]))

    # E-RECEIPT STATE OF THE DAY, in the header where the branch and the date already
    # are. One vocabulary with the sale screen (receipt_service's states), and one
    # count: how many of the day's invoices the authority has NOT accepted. A flag
    # tells the owner there is a problem; the count tells them how much work
    # registering will create, which is the number they need for their accountant.
    from pharmaos_api.services import config_service as _config
    from pharmaos_api.services import receipt_service

    _branch = await _config.get_branch(session, branch_id)
    _settings = await _config.get_settings(session, branch_id)
    _enrolled = _settings is not None and _settings.eta_enrolled
    if not _enrolled:
        _has_tax = bool(getattr(_branch, "tax_registration_no", None))
        ereceipt_state = (
            receipt_service.ERECEIPT_STATE_NOT_ENROLLED
            if _has_tax
            else receipt_service.ERECEIPT_STATE_NOT_ENROLLED_NO_TAX
        )
    elif _config.eta_submission_gaps(
        _settings, country_code=_branch.country_code, branch_name=_branch.name
    ):
        ereceipt_state = receipt_service.ERECEIPT_STATE_PROFILE
    else:
        ereceipt_state = "active"
    # `validated` is the only status that means the authority accepted the document
    # (see models/compliance.py); anything else - pending, accepted, failed, absent -
    # is an invoice issued without one.
    ereceipt_unsigned_count = int((await session.execute(text("""
                    SELECT COUNT(*)
                    FROM invoices i
                    LEFT JOIN ereceipt_queue q
                      ON q.invoice_id = i.id
                     AND q.document_type = 'receipt'
                     AND q.status = 'validated'
                     AND NOT q.is_deleted
                    WHERE i.branch_id = :b AND NOT i.is_deleted AND i.status = 'completed'
                      AND i.business_day = :d
                      AND q.id IS NULL
                """).bindparams(b=branch_id, d=day))).scalar_one())
    return {
        "date": day.isoformat(),
        "ereceipt_state": ereceipt_state,
        "ereceipt_unsigned_count": ereceipt_unsigned_count,
        "sessions": await list_sessions(session, branch_id=branch_id, day=day),
        "refunds_cash": {"count": cash_refund_n, "total": str(cash_refund)},
        "refunds_card": {"count": card_refund_n, "total": str(card_refund)},
        "refunds_store_credit": {"count": credit_refund_n, "total": str(credit_refund)},
        "refunds_debt_relief": {"count": relief_n, "total": str(relief_total)},
        "refunds_exchange": {"count": exchange_refund_n, "total": str(exchange_refund)},
        "total_refunds": str(total_refunds),
        "credit_sales": {"count": credit_n, "total": str(credit_sales)},
        "store_credit_sales": {"count": store_credit_sales_n, "total": str(store_credit_sales)},
        "exchange_sales": {"count": exchange_sales_n, "total": str(exchange_sales)},
        "collections_cash": {"count": coll_cash_n, "total": str(coll_cash)},
        "collections_card": {"count": coll_card_n, "total": str(coll_card)},
        # What came BACK OUT, beside what came in, rather than netted into it.
        "collection_reversals_cash": {"count": rev_cash_n, "total": str(rev_cash)},
        "collection_reversals_card": {"count": rev_card_n, "total": str(rev_card)},
        "collection_reversals_wallet": {"count": rev_wallet_n, "total": str(rev_wallet)},
        "collection_reversals_bank_transfer": {"count": rev_bank_n, "total": str(rev_bank)},
        "net_total_sales": str(_q2(total_sales - total_refunds)),
        "expenses_cash": {"count": cash_exp_n, "total": str(cash_exp)},
        "expenses_card": {"count": card_exp_n, "total": str(card_exp)},
        "expenses_bank_transfer": {"count": bank_exp_n, "total": str(bank_exp)},
        "total_expenses": str(total_expenses),
        # Of which reversed after this day was closed: the part that moved an announced figure.
        "expenses_reversed_after_close": {
            "count": late_reversal_count,
            "total": str(late_reversal_total),
        },
        "drawer_cash_in": {"count": int(mv[0]), "total": str(_q2(Decimal(mv[1])))},
        "drawer_cash_out": {"count": int(mv[2]), "total": str(_q2(Decimal(mv[3])))},
        # Part of drawer_cash_out, printed beside it so the Z answers "where did the cash go".
        "supplier_payments": {
            "count": int(supplier_row[0]),
            "total": str(_q2(Decimal(supplier_row[1]))),
        },
        "cash_in_session": {"count": cash_in_n, "total": str(cash_in)},
        "card_in_session": {"count": card_in_n, "total": str(card_in)},
        "cash_outside_sessions": {"count": cash_out_n, "total": str(cash_out)},
        "card_outside_sessions": {"count": card_out_n, "total": str(card_out)},
        "wallet_in_session": {"count": wallet_in_n, "total": str(wallet_in)},
        "wallet_outside_sessions": {"count": wallet_out_n, "total": str(wallet_out)},
        "bank_transfer_in_session": {"count": bank_in_n, "total": str(bank_in)},
        "bank_transfer_outside_sessions": {"count": bank_out_n, "total": str(bank_out)},
        "collections_wallet": {"count": coll_wallet_n, "total": str(coll_wallet)},
        "collections_bank_transfer": {"count": coll_bank_n, "total": str(coll_bank)},
        "refunds_wallet": {"count": wallet_refund_n, "total": str(wallet_refund)},
        "refunds_bank_transfer": {"count": bank_refund_n, "total": str(bank_refund)},
        "invoice_count": cash_in_n
        + card_in_n
        + cash_out_n
        + card_out_n
        + wallet_sales_n
        + bank_sales_n
        + credit_n
        + store_credit_sales_n
        + exchange_sales_n,
        # VAT FOR THE DAY. Every pharmacy in Egypt files through the Tax
        # Authority, so the day's VAT is not an accounting nicety - it is the
        # number that goes on a return. It was on the invoices and on the credit
        # notes and nowhere on the report the pharmacist actually reads.
        "vat_on_sales": str(_q2(vat_sales)),
        "vat_on_returns": str(_q2(vat_returns)),
        "vat_net": str(_q2(vat_sales - vat_returns)),
        # THE RATES, SEPARATED (plan ٣.٩): a total per rate, each labelled from the branch's
        # own tax profile, so a pharmacist filing two rates can read each one instead of a
        # single number that adds a 14% line to an exempt one.
        "vat_by_rate": [
            {
                # A rate is a number on the wire (2026-12-30); the model says `float` and this is
                # where the string was built. The amounts beside it stay strings.
                "rate": float(bucket.rate),
                "rate_class": vat.rate_class(bucket.rate),
                "sales_net": str(_q2(bucket.sales_net)),
                "sales_vat": str(_q2(bucket.sales_vat)),
                "returns_net": str(_q2(bucket.returns_net)),
                "returns_vat": str(_q2(bucket.returns_vat)),
                "net_vat": str(_q2(bucket.net_vat)),
            }
            for bucket in vat.by_rate
        ],
        "standard_vat_rate": (
            float(vat.standard_rate) if vat.standard_rate is not None else None
        ),
        "medicine_vat_rate": (
            float(vat.medicine_rate) if vat.medicine_rate is not None else None
        ),
        # What moved this day after it closed, and what it said when it closed.
        "settlements": {"count": settlement_count, "total": str(settlements_total)},
        "total_sales_as_announced": str(_q2(total_sales - settlements_total)),
        "total_sales": str(total_sales),
    }


async def till_day_report(
    session: AsyncSession, *, branch_id: uuid.UUID, till_id: uuid.UUID | None, day: dt.date
) -> dict[str, object]:
    """F-06 — the Z report for ONE counter.

    Built from that till's own sessions, not by filtering the branch-wide report:
    each session already carries the exact drawer numbers it froze (or the live
    ones while open), so two counters running at the same time cannot bleed into
    each other's totals by construction — there is no shared row to add up.

    `unattributed` is the honest remainder: sessions on this branch and day that
    are not tied to a till at all (opened before the till registry, or by a client
    the gateway could not place). They are never folded into a counter's report.
    """
    # A TILL IS OPTIONAL, AND ITS ABSENCE IS A STATE RATHER THAN AN ERROR. The route passes one only
    # when the caller asked for a counter; without it this reports the branch's day in the same
    # shape, which is what the drawer the gateway could not place needs - a pharmacy whose counter
    # is not registered still closes a day, and the report of that day must name who closed it.
    till: Till | None = None
    if till_id is not None:
        till = await session.get(Till, till_id)
        if till is None or till.is_deleted or till.branch_id != branch_id:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, 422, message="Unknown till for this branch."
            )

    session_filter = [
        CashSession.branch_id == branch_id,
        CashSession.is_deleted.is_(False),
        func.date(CashSession.opened_at) == day,
    ]
    if till_id is not None:
        session_filter.append(CashSession.till_id == till_id)
    sessions = list(
        (
            await session.execute(
                select(CashSession)
                .where(*session_filter)
                .order_by(CashSession.opened_at, CashSession.id)
            )
        )
        .scalars()
        .all()
    )

    cash_total = _ZERO
    card_total = _ZERO
    cash_in_total = _ZERO
    cash_out_total = _ZERO
    opening_float_total = _ZERO
    cash_expenses_total = _ZERO
    expected_total = _ZERO
    post_close_total = _ZERO
    counted_total = _ZERO
    supplier_total = _ZERO
    supplier_count = 0
    rows: list[dict[str, object]] = []
    closer_names = await closed_by_display(session, {s.closed_by for s in sessions})
    for cash_session in sessions:
        summary = await session_summary(session, cash_session)
        opening_float_total += Decimal(str(cash_session.opening_float or 0))
        cash_expenses_total += Decimal(str(summary["cash_expenses"]))
        cash_total += Decimal(str(summary["cash_total"]))
        card_total += Decimal(str(summary["card_total"]))
        cash_in_total += Decimal(str(summary["cash_in_total"]))
        cash_out_total += Decimal(str(summary["cash_out_total"]))
        # THE FROZEN FIGURE, OR THE RUNNING ONE - NEVER HALF OF EACH. See reported_expected().
        expected, post_close = reported_expected(cash_session, summary)
        expected_total += expected
        post_close_total += post_close
        counted_total += Decimal(str(cash_session.counted_cash or 0))
        # CASH OUT TO DISTRIBUTORS, per shift. Inside cash_out_total and inside this session's
        # expected_cash already; carried on the row because "which shift paid the distributor" is a
        # question about one row, and the day total cannot answer it.
        session_supplier = Decimal(str(summary["supplier_payments"]))
        supplier_total += session_supplier
        supplier_count += int(summary["supplier_payment_count"])
        rows.append(
            {
                "session_id": str(cash_session.id),
                "cashier_id": str(cash_session.cashier_id),
                "status": cash_session.status,
                "opened_at": cash_session.opened_at.isoformat(),
                "closed_at": cash_session.closed_at.isoformat() if cash_session.closed_at else None,
                "closed_by": str(cash_session.closed_by) if cash_session.closed_by else None,
                "closed_by_name": closer_names.get(cash_session.closed_by),
                "cash_total": str(summary["cash_total"]),
                "card_total": str(summary["card_total"]),
                "cash_out_total": str(summary["cash_out_total"]),
                "supplier_payments": str(_q2(session_supplier)),
                "supplier_payment_count": int(summary["supplier_payment_count"]),
                "expected_cash": str(expected),
                "post_close_cash": str(_q2(post_close)),
                "counted_cash": (
                    str(cash_session.counted_cash)
                    if cash_session.counted_cash is not None
                    else None
                ),
                "discrepancy": (
                    str(cash_session.discrepancy) if cash_session.discrepancy is not None else None
                ),
            }
        )

    unattributed = int(
        (
            await session.execute(
                select(func.count())
                .select_from(CashSession)
                .where(
                    CashSession.branch_id == branch_id,
                    CashSession.till_id.is_(None),
                    CashSession.is_deleted.is_(False),
                    func.date(CashSession.opened_at) == day,
                )
            )
        ).scalar_one()
    )

    # WHO THE CASH WENT TO, not only how much. The Z's supplier line answers "4,000.00 out to
    # distributors"; the owner's next question is which ones, and a total that cannot be broken
    # down is a number they have to go and reconcile elsewhere. One query for the day (or the
    # counter's day), grouped by supplier.
    supplier_where = [
        "m.branch_id = :b",
        "NOT m.is_deleted",
        "m.reason_code = 'supplier_payment'",
        "cs.branch_id = :b",
        "NOT cs.is_deleted",
        "date(cs.opened_at) = :d",
    ]
    supplier_params: dict[str, object] = {"b": branch_id, "d": day}
    if till_id is not None:
        supplier_where.append("cs.till_id = :t")
        supplier_params["t"] = till_id
    supplier_rows = (await session.execute(text(f"""
                SELECT s.id, s.name, COUNT(*), COALESCE(-SUM(m.amount), 0)
                FROM cash_movements m
                JOIN cash_sessions cs ON cs.id = m.cash_session_id
                JOIN supplier_ledger_entries e ON e.id = m.supplier_ledger_entry_id
                JOIN suppliers s ON s.id = e.supplier_id
                WHERE {" AND ".join(supplier_where)}
                GROUP BY s.id, s.name
                ORDER BY 4 DESC, s.name
                """).bindparams(**supplier_params))).all()  # noqa: S608 (fragments are constant)

    return {
        "till": (
            {"id": str(till.id), "code": till.code, "label": till.label}
            if till is not None
            else None
        ),
        "day": day.isoformat(),
        "sessions": rows,
        "session_count": len(rows),
        "cash_total": str(_q2(cash_total)),
        "card_total": str(_q2(card_total)),
        "cash_in_total": str(_q2(cash_in_total)),
        "cash_out_total": str(_q2(cash_out_total)),
        # The part of cash_out_total that settled distributor invoices, named. A shift's close
        # prints it as its own line because a generic outflow does not say where the money went.
        "supplier_payments": {
            "count": supplier_count,
            "total": str(_q2(supplier_total)),
            "suppliers": [
                {
                    "supplier_id": str(r[0]),
                    "name": r[1],
                    "count": int(r[2]),
                    "total": str(_q2(Decimal(r[3]))),
                }
                for r in supplier_rows
            ],
        },
        # The drawer equation's own terms, so the printed block can be added up on
        # paper and land on expected_cash: float + cash - expenses + in - out. A
        # paper that omits the opening float reads as if the till were over by
        # exactly the float, and the cashier has no way to tell that from a real
        # overage. Every term is already 2dp (amounts are quantised when they are
        # booked), so the printed lines close on the printed total exactly.
        "opening_float_total": str(_q2(opening_float_total)),
        "cash_expenses_total": str(_q2(cash_expenses_total)),
        "expected_cash": str(_q2(expected_total)),
        # The terms above are live and expected_cash is frozen, so without this line the printed
        # equation misses by exactly the money that moved after the count.
        "post_close_cash": str(_q2(post_close_total)),
        "counted_cash": str(_q2(counted_total)),
        "unattributed_sessions": unattributed,
    }
