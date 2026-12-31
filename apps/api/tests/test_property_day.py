"""A generated pharmacy day, and five identities that must hold after every single operation.

WHY THIS EXISTS. Every defect this tree has found is a cross-path interaction: a refund after the
drawer closed, a retry that booked twice, a return that put a damaged strip back on the shelf, an
oversell that recorded a variance. The per-journey tests are structurally blind to those, because
each one holds the other paths still. This file holds nothing still: it generates a day from a
seed, applies the operations through the product's own services, and after EVERY operation checks
the same five identities. A drift that a later operation happens to correct is still a drift, and
checking only at the end would let it hide.

THE FIVE IDENTITIES
  1. cash      the drawer's expected cash equals float + the cash payments and cash movements of
               that session, summed independently in SQL;
  2. stock     the sellable cache equals the sum of active, unexpired, unheld batch quantities,
               and no batch quantity is negative;
  3. supplier  the supplier's balance equals its ledger's invoices minus its payments;
  4. loyalty   the customer's points balance equals its append-only ledger, AND equals what this
               day's own earn, burn and return reversals should have moved;
  5. invoice   every invoice's total equals the sum of the payments recorded against it.
A sixth check runs at the operation rather than at the end: a card refund must not move the
drawer, and that rule is only observable in the moment the refund is made.

REPLAYABLE AND SHRINKABLE. Every failure prints the seed and a one-line command that reproduces
that exact day. Before it reports, it halves the operation list until the failure stops, so what a
reader gets is the smallest prefix that still fails rather than a forty-operation transcript.


TWO RULES THIS FILE LEARNED THE HARD WAY, AND BOTH ARE ABOUT THE INSTRUMENT

1. A GREEN RUN IS A CLAIM ABOUT WHAT THE DAY CONTAINED. The first version of this file ran 200
   generated days green while its return operation never executed at all: it passed dicts where
   the service expects ReturnLine objects, the exception was caught, and the day carried on. The
   identities held on every one of those days and not one of them contained a return. That is why
   every operation the generator offers is in the exercised set below and a day that cannot
   produce one FAILS with its name - the guard is what turns "200 green days" into a claim a
   reader can check.

2. WHEN THE GENERATOR GROWS A DIMENSION, EVERY IDENTITY HAS TO BE RE-READ. Adding a second
   product meant the stock check had to sum the branch rather than one medication; leaving it
   per-product would have been the same silent hole one level down - an identity measuring less
   than it claims to measure. Ask of each identity, every time the day grows: does this still see
   the whole of what it says it sees?

3. THE PATTERN BEHIND THREE FALSE POSITIVES IN ONE NIGHT: THE TEST'S MODEL OF THE MONEY WAS
   ALWAYS SIMPLER THAN THE PRODUCT'S. The supplier ledger's rows were already signed; the stock
   cache excluded held units the check still counted; a redeeming sale also EARNS on its own
   total. Before believing a failed identity, write down what the product does with the money and
   check that the model does the same thing - not the simpler thing. The next person will meet a
   fourth instance of this, and it will look like a defect.

4. AN IDENTITY MUST COMPARE TWO INDEPENDENTLY-DERIVED FIGURES. If it can be satisfied by
   restating one of them, it is not an identity. The supplier check first negated the payment
   rows, which are already stored negative, and produced "ledger sums to 94.00 but the balance
   reads 50.00" - a disagreement that was the test's sign, not the product's. It now compares the
   ledger's plain sum with the balance the product computes for itself (supplier_service
   ._balance_of), so it disagrees when the product is wrong instead of when the test is.

TWO PRODUCT REFUSALS THIS DAY RESPECTS ON PURPOSE, and a reader should not "fix" them away:
  * a cash refund against a card sale is refused without a manager's override, so the day reserves
    a CASH invoice for its post-close refund instead of overriding the rule;
  * a cash expense or a supplier payment larger than the drawer holds is refused rather than
    driving the till negative, so the day sizes its payment to the float and treats the refusal as
    a legitimate outcome.

WHAT IT DOES NOT MODEL, on purpose: the card acquirer, the printer and the physical drawer. The
value is in the ledger and the stock, and a generator that reaches for hardware spends its time on
stubs. Credit sales are out too, for the same reason: their money lands later, and the invoice
identity above is about money that moved.

    pytest tests/test_property_day.py                                  # the default seeds
    PHARMAOS_PROPERTY_SEEDS=12345 pytest tests/test_property_day.py    # one day, by hand

WHAT THIS FILE COSTS TO RUN, AND WHY THE DEFAULT IS TWELVE DAYS. Two figures, taken under the two
conditions the file actually meets, because one number for both is how a claim outlives its
condition:

  * COLD, which is what the gate sees - fresh cluster, 262 migrations applied, this file the first
    pytest of that database: 12 days in 18.16s, about 1.5s a day.
  * WARM, which is what a hand-run sweep sees on a rig that is up: 30 days in 40s to 76s across the
    runs taken on this file (40.37s, 48.50s, 76.17s). The spread is not the machine's mood: it is
    how many generated days the shared database is already holding, because the per-lot sweep walks
    what is there. A COUNT is the claim - 30 days - and the seconds belong to the run, not the file.

Twelve days is therefore comfortably inside a gate chunk with a 180s ceiling. A SWEEP is an explicit
opt-in: set PHARMAOS_PROPERTY_SEEDS to a list and run it WITHOUT a timeout wrapper - a wrapper
that kills the process during teardown leaves exit code 124 beside a log that says every test
passed, which is the worst artefact a gate can hold. The day count a sweep reaches is bounded by
the shared QA database as well as by the clock: each day creates its own branch, products and
documents, and 80 days fitted in 98 seconds early in a session that later could not fit 60 in 110.
If a sweep that used to fit no longer does, reset the rig rather than assuming the test got slower.
This only bites a HAND-RUN sweep: the gate creates a fresh database per run, so its twelve days
always meet an empty one and never accumulate the lots that make a day cost more.

WHY THE COST PER DAY CREPT, so the next person does not re-suspect a scan. The expired-lot
operation runs inventory_service.expiry_sweep once per day, and that sweep is PER LOT: for each
past-expiry batch it writes a movement, flips the status and recomputes the cached quantity, and
the recompute flushes the whole session. It also holds a row lock (.with_for_update()) on every
matching batch for the whole sweep - on the boot path of a device whose tills sell from those same
batches. Its cost therefore grows with the number of expired lots in the database and the size of
the pending set, NOT with the size of the table: the branch filter is in the WHERE clause and
idx_batches_expiry matches it. Measured separately on a seeded rig: 2,000 past-expiry lots cost
3.33s and 5,987 statements, about three per lot.
"""

from __future__ import annotations

import datetime as dt
import os
import random
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, MedicationPackaging, Role, User
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import (
    cashier_service,
    customer_service,
    expense_service,
    inventory_service,
    purchase_service,
    return_service,
    sales_service,
    supplier_service,
)
from pharmaos_api.services.purchase_service import PurchaseLineIn, ReceiptLineIn
from pharmaos_api.services.return_service import ReturnLine
from pharmaos_api.services.sales_service import PaymentLine, SaleLine
from pharmaos_api.timeutil import pharmacy_today

PASSWORD = "T3st@user!"
PRICE = Decimal("30.00")
# TWELVE DAYS BY DEFAULT: 18.16s measured COLD - fresh cluster, 262 migrations, this file the
# first pytest of that database - which is what the gate sees, and about 29 seconds on a warm rig
# at 2.4s a day. Either way it fits a 180s gate chunk. A sweep is an explicit env-var run and a
# bigger claim than the gate's; the cost section in the docstring says why a warm number is not
# the gate's to quote.
SEEDS = tuple(
    int(s)
    for s in os.environ.get(
        "PHARMAOS_PROPERTY_SEEDS", ",".join(str(n) for n in range(1, 13))
    ).split(",")
)
DAY_LENGTH = int(os.environ.get("PHARMAOS_PROPERTY_LENGTH", "10"))


@dataclass(frozen=True)
class Op:
    """One step of a generated day."""

    kind: str
    a: int = 0  # a small integer the kind interprets
    b: int = 0
    c: int = 0

    def __str__(self) -> str:
        return f"{self.kind}({self.a},{self.b},{self.c})"


def plan(seed: int, length: int = DAY_LENGTH) -> list[Op]:
    """A day from a seed. Same seed, same day - that is the whole contract of a replay."""
    # S311: a pseudo-random generator is exactly what this needs - a day has to replay from its
    # seed, and a cryptographic one could not.
    rng = random.Random(seed)  # noqa: S311
    # A shelf to sell from, and a supplier that exists before any payment is attempted: a day that
    # only pays a supplier it created later leaves the supplier identity inert.
    # A shelf, a supplier, and one payment the 100.00 float can cover: the supplier identity must
    # have something to check, and a day that happens not to pay leaves it inert.
    ops: list[Op] = [
        Op("receive", 6, 1),
        Op("purchase", 5, 1),
        Op("pay", 10, 0),
        # A cash sale and a return while the drawer still holds money: a refund needs cash in the
        # till, and a day that spends it all before it returns anything has nothing to refund from.
        Op("sale", 1, 0, 0),
        Op("sale", 1, 0, 2),
        # The two paths where a sale's total is not the sum of its lines: loyalty and a
        # below-cost sale. Both need a precondition the day constructs rather than avoids.
        Op("loyalty", 1, 0, 0),
        Op("below_cost", 1, 0, 0),
        Op("return", 1, 0),
        # A CARD SALE to refund: the card refund below needs an invoice paid by card, and a day
        # that only refunds cash never exercises the rule that a card refund leaves the drawer.
        Op("sale", 1, 1, 0),
        # A CARD REFUND: the same return, refunded by the method it was paid with. The drawer must
        # not move for it, which is the rule test_cashier_m10.py proves by hand today.
        Op("card_refund", 1, 0, 0),
        Op("expense", 5, 0),
        # EXPIRED STOCK ON THE SHELF. The day never produced one, so the stock identity's
        # "unexpired" clause and the FEFO pick rested entirely on the OPS-07 journey.
        Op("expired_lot", 1, 0, 0),
    ]
    kinds = (
        "sale",
        "sale",
        "return",
        "expense",
        "receive",
        "purchase",
        "pay",
        "card_refund",
        "expired_lot",
    )
    for _ in range(length):
        kind = rng.choice(kinds)
        if kind == "sale":
            # b: 0 cash, 1 card, 2 split. c: 0 the first product, 1 the second, 2 the second with
            # a manual discount - the money paths that were previously never generated.
            ops.append(
                Op("sale", rng.randint(1, 2), rng.choice((0, 1, 2)), rng.choice((0, 0, 1, 2)))
            )
        elif kind == "return":
            ops.append(Op("return", 1, rng.choice((0, 1))))
        elif kind == "expense":
            ops.append(Op("expense", rng.randint(5, 15), 0))
        elif kind == "purchase":
            # qty ordered, bonus on the delivery; a refusal is added by the day itself
            ops.append(Op("purchase", rng.randint(4, 8), rng.randint(0, 2)))
        elif kind == "pay":
            ops.append(Op("pay", rng.randint(10, 40), 0))
        elif kind == "loyalty":
            ops.append(Op("loyalty", 1, 0, 0))
        elif kind == "below_cost":
            ops.append(Op("below_cost", 1, 0, 0))
        elif kind == "card_refund":
            ops.append(Op("card_refund", 1, 0, 0))
        elif kind == "expired_lot":
            ops.append(Op("expired_lot", 1, 0, 0))
        else:
            ops.append(Op("receive", rng.randint(3, 6), rng.randint(0, 2)))
    # A CLOSE IN THE MIDDLE OF THE DAY, ALWAYS. The post-close refund is a defect class of its
    # own, and a day that never closes a drawer never reaches it. An expense goes before it: a
    # drawer that is already shut refuses every expense, and a day whose only expenses landed
    # after the close leaves the expense path unexercised - the generator avoiding a path by
    # accident, which the coverage guard then reports as a coverage gap rather than a bug.
    middle = len(ops) // 2
    if not any(op.kind == "expense" for op in ops[:middle]):
        ops.insert(middle, Op("expense", 5, 0))
        middle += 1
    ops.insert(middle, Op("close", 0, 0))
    return ops


class Day:
    """One pharmacy day: its own branch, product, cashier and drawer."""

    def __init__(self, db_session: AsyncSession) -> None:
        self.db = db_session
        self.branch: Branch | None = None
        self.branch_id: uuid.UUID | None = None
        self.cashier: User | None = None
        self.cashier_id: uuid.UUID | None = None
        self.session_id: uuid.UUID | None = None
        self.opening_float = Decimal("100.00")
        self.med_id: uuid.UUID | None = None
        self.strip_id: uuid.UUID | None = None
        # A SECOND product, at a different price and cost: one product at one price meant the
        # identities never saw a discount, a second line or a mixed basket.
        self.med2_id: uuid.UUID | None = None
        self.strip2_id: uuid.UUID | None = None
        self.med_ids: list[uuid.UUID] = []
        self.supplier_id: uuid.UUID | None = None
        self.invoices: list[uuid.UUID] = []
        self.pre_close_invoices: list[uuid.UUID] = []
        self.customer_id: uuid.UUID | None = None
        # What the day's own operations should have moved in points, and which invoices could
        # have had points reversed by a later return.
        self.points_expected = 0
        self.loyalty_invoices: set[uuid.UUID] = set()
        # Per loyalty invoice: what the sale took, what it redeemed, what has been refunded and
        # what has already been handed back. The reversal is cumulative, so the day has to carry
        # the running figures rather than look at one return at a time.
        self.loyalty_state: dict[uuid.UUID, dict] = {}
        # Days where a return hit an invoice whose points the day cannot model (a zero-total
        # invoice). Counted, not silently tolerated.
        self.loyalty_unmodelled = 0
        self.loyalty_unmodelled = 0
        # Violations an operation can see at the moment it acts, before the end-of-day identities
        # run. A card refund has its own rule - it does not touch the drawer - and that rule is
        # only observable right there.
        self.early_violations: list[str] = []
        self.po: Any = None
        self.po_items: list[Any] = []
        self.last_error = ""
        # EVERY OPERATION THIS GENERATOR OFFERS BELONGS HERE. A day that cannot produce one fails
        # with its name rather than passing: a green run is a claim about the operations the day
        # contained, and an operation the generator silently dropped turns that green into a
        # coverage claim nobody can check.
        self.exercised: dict[str, bool] = {
            "sale": False,
            "return": False,
            "expense": False,
            "purchase": False,
            "supplier_payment": False,
            "post_close_refund": False,
            "loyalty_accrual": False,
            "loyalty_redemption": False,
            "card_refund": False,
            "expired_lot": False,
            "below_cost": False,
        }

    async def setup(self) -> None:
        db = self.db
        self.branch = Branch(
            name=f"يوم مولّد {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP"
        )
        db.add(self.branch)
        await db.commit()
        branch_id = self.branch.id
        # Held as a plain UUID: every commit below expires the ORM instance, and reading an
        # expired attribute in async SQLAlchemy is IO outside the greenlet.
        self.branch_id = branch_id

        role = (await db.execute(select(Role).where(Role.code == "super_admin"))).scalar_one()
        cashier = User(
            username=f"prop_{uuid.uuid4().hex[:8]}",
            full_name="م يوم مولّد",
            password_hash=hash_password(PASSWORD),
            role_id=role.id,
        )
        db.add(cashier)
        await db.flush()
        self.cashier_id = cashier.id
        await db.execute(
            text(
                "INSERT INTO user_branches (user_id, branch_id) VALUES (:u, :b) "
                "ON CONFLICT (user_id, branch_id) DO NOTHING"
            ),
            {"u": cashier.id, "b": branch_id},
        )
        await db.commit()
        self.cashier = (
            await db.execute(select(User).where(User.id == self.cashier_id))
        ).scalar_one()

        unit_id = (
            await db.execute(
                text(
                    "INSERT INTO units (name_ar) VALUES ('شريط') "
                    "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
                )
            )
        ).scalar_one()
        await db.commit()
        # A FULL UUID, NOT SIX HEX CHARACTERS. The name carries a unique constraint, and six
        # characters collided once across a few hundred days - a fixture collision reported as a
        # broken day, which is a false positive of the worst kind: it looks like the product.
        med = Medication(trade_name=f"PropMed {uuid.uuid4().hex}", trade_name_ar="صنف مولّد")
        db.add(med)
        await db.flush()
        strip = MedicationPackaging(
            medication_id=med.id,
            level=2,
            unit_id=unit_id,
            name_ar="شريط",
            qty_in_parent=Decimal(1),
            selling_price=PRICE,
            is_default_sale=True,
        )
        db.add(strip)
        await db.commit()
        med2 = Medication(trade_name=f"PropMed2 {uuid.uuid4().hex}", trade_name_ar="صنف مولّد ٢")
        db.add(med2)
        await db.flush()
        strip2 = MedicationPackaging(
            medication_id=med2.id,
            level=2,
            unit_id=unit_id,
            name_ar="شريط",
            qty_in_parent=Decimal(1),
            selling_price=Decimal("45.00"),
            is_default_sale=True,
        )
        db.add(strip2)
        await db.commit()
        self.med_id, self.strip_id = med.id, strip.id
        self.med2_id, self.strip2_id = med2.id, strip2.id
        self.med_ids = [med.id, med2.id]

        customer = await customer_service.create_customer(
            db, actor=self.cashier, name=f"عميل مولّد {uuid.uuid4().hex[:6]}"
        )
        await db.commit()
        self.customer_id = customer.id

        # A branch that allows a 10% cashier discount and permits a below-cost sale WITH the
        # cashier's acknowledgement. Both are branch policy, and a day that cannot configure them
        # would never exercise the two paths this test exists to reach.
        await db.execute(
            text(
                "INSERT INTO settings (branch_id, pharmacy_name, max_discount_percent, "
                "refuse_sales_below_cost) VALUES (:b, 'صيدلية مولّدة', 10, FALSE) "
                "ON CONFLICT (branch_id) DO UPDATE "
                "SET max_discount_percent = 10, refuse_sales_below_cost = FALSE"
            ).bindparams(b=branch_id)
        )
        await db.commit()

        # Both products start with stock: a sale of the second product before any delivery is
        # refused ("not been received into this branch yet"), which is right and would otherwise
        # leave the day's later operations with nothing to sell.
        for product_id in (med.id, med2.id):
            await inventory_service.receive_stock(
                db,
                actor=self.cashier,
                branch_id=branch_id,
                medication_id=product_id,
                batch_number=f"P-{uuid.uuid4().hex[:8]}",
                expiry_date=pharmacy_today() + dt.timedelta(days=90),
                quantity=Decimal(8),
                purchase_price=Decimal("18.00"),
            )
        await db.commit()

        session = await cashier_service.open_session(
            db, actor=self.cashier, branch_id=branch_id, opening_float=self.opening_float
        )
        self.session_id = session.id
        await db.commit()

    async def apply(self, op: Op) -> None:
        db, cashier, branch_id = self.db, self.cashier, self.branch_id
        assert cashier is not None and branch_id is not None
        # The previous operation's commit expired this instance; every service below reads it.
        await db.refresh(cashier)

        if op.kind == "receive":
            await inventory_service.receive_stock(
                db,
                actor=cashier,
                branch_id=branch_id,
                medication_id=self.med_id,
                batch_number=f"P-{uuid.uuid4().hex[:8]}",
                expiry_date=pharmacy_today() + dt.timedelta(days=30 + op.a * 30),
                quantity=Decimal(op.a),
                purchase_price=Decimal("18.00"),
            )
            await db.commit()
            return

        if op.kind == "sale":
            method = ("cash", "card", "split")[op.b]
            # The discounted sale stays on the first product: the second carries the below-cost
            # lot, and a discount on it would be refused for cost rather than exercised for its
            # own reason.
            med_id, strip_id = (
                (self.med_id, self.strip_id) if op.c in (0, 2) else (self.med2_id, self.strip2_id)
            )
            line = SaleLine(quantity=Decimal(op.a), medication_id=med_id, packaging_id=strip_id)
            kwargs: dict[str, Any] = {}
            if method == "split":
                # The cash half is fixed and the card half takes the rest of the server total.
                # PaymentLine objects, not dicts: the service reads attributes, and a dict here
                # raised an AttributeError that the day swallowed - which is how a split sale
                # never happened in an earlier version of this file.
                kwargs["payments"] = [
                    PaymentLine(method="cash", amount=PRICE * op.a - Decimal("5.00")),
                    PaymentLine(method="card"),
                ]
            else:
                kwargs["payment_method"] = method
            if op.c == 2:
                # A cashier-granted discount: the money path that changes the total after the
                # lines are priced, and the one the identities must still reconcile.
                kwargs["manual_discount"] = Decimal("2.00")
            try:
                invoice = await sales_service.create_sale(
                    db, branch_id=branch_id, lines=[line], cashier=cashier, **kwargs
                )
            except Exception as exc:
                await db.rollback()
                self.last_error = f"sale refused: {exc!r}"
                return  # a refused sale is a legitimate outcome of a day
            self.invoices.append(invoice.id)
            await db.commit()
            self.exercised["sale"] = True
            return

        if op.kind == "return":
            if not self.invoices:
                return
            # A CASH invoice: the product refuses to refund a card sale in cash without a
            # manager's override, and the day respects that guard rather than climbing it.
            cash_invoices = (
                (
                    await db.execute(
                        text(
                            "SELECT id FROM invoices WHERE branch_id = :b "
                            "AND payment_method = 'cash' AND status = 'completed' "
                            "AND NOT is_deleted ORDER BY created_at DESC"
                        ).bindparams(b=branch_id)
                    )
                )
                .scalars()
                .all()
            )
            invoice_id = None
            line = None
            for candidate in cash_invoices:
                view = await return_service.get_returnable(db, candidate)
                candidates = [
                    entry for entry in view.get("lines", []) if Decimal(entry["returnable_qty"]) > 0
                ]
                if candidates:
                    invoice_id, line = candidate, candidates[0]
                    break
            if invoice_id is None or line is None:
                return
            # The reversal is clamped to the balance the customer holds at this moment, so the
            # figure has to be read before the return runs, not after it.
            points_before = (
                await self._points_before(db) if invoice_id in self.loyalty_invoices else 0
            )
            try:
                note = await return_service.create_return(
                    db,
                    actor=cashier,
                    original_invoice_id=invoice_id,
                    lines=[
                        ReturnLine(
                            invoice_item_id=uuid.UUID(str(line["invoice_item_id"])),
                            quantity=Decimal(1),
                            condition="sound" if op.b == 0 else "damaged",
                        )
                    ],
                    reason="يوم مولّد",
                    refund_method="cash",
                )
            except Exception as exc:
                await db.rollback()
                self.last_error = f"return refused: {exc!r}"
                return
            if invoice_id in self.loyalty_invoices:
                self._model_loyalty_reversal(invoice_id, note, points_before)
                if os.environ.get("PHARMAOS_PROPERTY_TRACE") == "1":
                    print(
                        f"[property] return on loyalty invoice {invoice_id}: "
                        f"points now expected {self.points_expected}",
                        flush=True,
                    )
            await db.commit()
            self.exercised["return"] = True
            return

        if op.kind == "expense":
            category = await expense_service.create_category(db, actor=cashier, name_ar="نثريات")
            live = await db.get(cashier_service.CashSession, self.session_id)
            await db.refresh(live)
            summary = await cashier_service.session_summary(db, live)
            affordable = Decimal(str(summary["expected_cash"])) - Decimal("20.00")
            amount = min(Decimal(op.a), affordable)
            if amount <= 0:
                return
            try:
                await expense_service.create_expense(
                    db,
                    actor=cashier,
                    branch_id=branch_id,
                    expense_category_id=category.id,
                    amount=amount,
                    expense_date=pharmacy_today(),
                    payment_method="cash",
                )
            except Exception as exc:
                await db.rollback()
                self.last_error = f"expense refused: {exc!r}"
                return  # the drawer may not cover it, which is a legitimate refusal
            await db.commit()
            self.exercised["expense"] = True
            return

        if op.kind == "purchase":
            if self.supplier_id is None:
                supplier = await supplier_service.create_supplier(
                    db, actor=cashier, name=f"مورد مولّد {uuid.uuid4().hex[:6]}"
                )
                await db.commit()
                self.supplier_id = supplier.id
            po, items = await purchase_service.create_purchase_order(
                db,
                actor=cashier,
                branch_id=branch_id,
                supplier_id=self.supplier_id,
                lines=[
                    PurchaseLineIn(
                        medication_id=self.med_id,
                        packaging_id=self.strip_id,
                        qty_ordered=Decimal(op.a),
                        unit_cost=Decimal("18.00"),
                    )
                ],
            )
            await purchase_service.submit(db, actor=cashier, po=po)
            await purchase_service.approve(db, actor=cashier, po=po)
            await purchase_service.receive(
                db,
                actor=cashier,
                po=po,
                receipts=[
                    ReceiptLineIn(
                        purchase_item_id=items[0].id,
                        batch_number=f"PO-{uuid.uuid4().hex[:8]}",
                        expiry_date=pharmacy_today() + dt.timedelta(days=240),
                        quantity=Decimal(op.a - 1),  # one box refused by the driver
                        bonus_quantity=Decimal(op.b),
                        refused_quantity=Decimal(1),
                        refusal_reason="تالف عند الاستلام",
                    )
                ],
                supplier_invoice_number=f"SUP-{uuid.uuid4().hex[:6]}",
                supplier_invoice_date=pharmacy_today(),
            )
            await db.commit()
            self.po = po
            self.exercised["purchase"] = True
            return

        if op.kind == "pay":
            if self.supplier_id is None:
                return
            # Pay what the drawer can actually cover: a refusal for want of cash is a legitimate
            # outcome of a day, but a day that NEVER pays leaves the supplier identity inert.
            live = await db.get(cashier_service.CashSession, self.session_id)
            await db.refresh(live)
            summary = await cashier_service.session_summary(db, live)
            # Leave 60.00 in the drawer: a day that pays every pound out has no cash left for the
            # expense and the refund it must also exercise, and the guard would fail the day for a
            # reason the generator created.
            affordable = Decimal(str(summary["expected_cash"])) - Decimal("60.00")
            amount = min(Decimal(op.a), affordable)
            if amount <= 0:
                return
            try:
                await supplier_service.pay_supplier(
                    db,
                    actor=cashier,
                    branch_id=branch_id,
                    supplier_id=self.supplier_id,
                    amount=amount,
                    method="cash",
                    note="يوم مولّد",
                )
            except Exception as exc:
                await db.rollback()
                self.last_error = f"supplier payment refused: {exc!r}"
                return  # the drawer may refuse a payment it cannot cover
            await db.commit()
            self.exercised["supplier_payment"] = True
            return

        if op.kind == "loyalty":
            # ACCRUE, then REDEEM. The redemption needs a balance, so the day makes one rather
            # than waiting for a day that happens to have one - and 1 point per EGP means one
            # 30.00 sale is enough for a 10-point redemption (10 points = 1 EGP).
            base = SaleLine(
                quantity=Decimal(1), medication_id=self.med_id, packaging_id=self.strip_id
            )
            try:
                accrual = await sales_service.create_sale(
                    db,
                    branch_id=branch_id,
                    lines=[base],
                    cashier=cashier,
                    payment_method="cash",
                    customer_id=self.customer_id,
                )
            except Exception as exc:
                await db.rollback()
                self.last_error = f"loyalty accrual sale refused: {exc!r}"
                return
            self.invoices.append(accrual.id)
            self.loyalty_invoices.add(accrual.id)
            self.loyalty_state[accrual.id] = {
                "total": Decimal(str(accrual.total)),
                "redeemed": 0,
                "refunded": Decimal("0.00"),
                "restored": 0,
            }
            self.points_expected += int(accrual.total)  # 1 point per EGP, floored
            await db.commit()
            self.exercised["loyalty_accrual"] = True
            try:
                redeemed = await sales_service.create_sale(
                    db,
                    branch_id=branch_id,
                    lines=[
                        SaleLine(
                            quantity=Decimal(1),
                            medication_id=self.med_id,
                            packaging_id=self.strip_id,
                        )
                    ],
                    cashier=cashier,
                    payment_method="cash",
                    customer_id=self.customer_id,
                    redeem_points=10,
                )
            except Exception as exc:
                await db.rollback()
                self.last_error = f"loyalty redemption refused: {exc!r}"
                return
            self.invoices.append(redeemed.id)
            self.loyalty_invoices.add(redeemed.id)
            self.loyalty_state[redeemed.id] = {
                "total": Decimal(str(redeemed.total)),
                "redeemed": 10,
                "refunded": Decimal("0.00"),
                "restored": 0,
            }
            # A redeemed sale EARNS on its own total as well as burning the points it spent:
            # the first version of this identity forgot the earn and reported 49 against 20, which
            # was the test's arithmetic, not the product's.
            self.points_expected += int(redeemed.total) - 10
            await db.commit()
            self.exercised["loyalty_redemption"] = True
            return

        if op.kind == "below_cost":
            # A lot that cost more than the shelf price: any sale of it is below cost, and the
            # product refuses one without the cashier's acknowledgement. The day constructs that
            # lot and sends the acknowledgement rather than selling something cheaper instead.
            await inventory_service.receive_stock(
                db,
                actor=cashier,
                branch_id=branch_id,
                medication_id=self.med2_id,
                batch_number=f"BC-{uuid.uuid4().hex[:8]}",
                expiry_date=pharmacy_today() + dt.timedelta(days=30),
                quantity=Decimal(2),
                purchase_price=Decimal("50.00"),
            )
            await db.commit()
            try:
                sold = await sales_service.create_sale(
                    db,
                    branch_id=branch_id,
                    lines=[
                        SaleLine(
                            quantity=Decimal(1),
                            medication_id=self.med2_id,
                            packaging_id=self.strip2_id,
                            acknowledge_below_cost=True,
                        )
                    ],
                    cashier=cashier,
                    payment_method="cash",
                )
            except Exception as exc:
                await db.rollback()
                self.last_error = f"below-cost sale refused: {exc!r}"
                return
            self.invoices.append(sold.id)
            await db.commit()
            self.exercised["below_cost"] = True
            return

        if op.kind == "expired_lot":
            # AN OPENING BALANCE OF EXPIRED STOCK, which is the one case the product's own
            # receiving rule allows (allow_expired exists for a pharmacy switching over: it is
            # holding expired stock right now, and refusing it would hide the write-off the expiry
            # screen exists to show). The day then runs the product's own sweep - what a booting
            # device runs - and the stock identity has to keep holding with an expired lot on the
            # shelf: the cache must not count it and FEFO must not pick it.
            try:
                await inventory_service.receive_batch(
                    db,
                    actor=cashier,
                    branch_id=branch_id,
                    medication_id=self.med2_id,
                    batch_number=f"EXP-{uuid.uuid4().hex[:8]}",
                    expiry_date=pharmacy_today() - dt.timedelta(days=2),
                    quantity=Decimal(3),
                    purchase_price=Decimal("18.00"),
                    allow_expired=True,
                )
                await db.commit()
                await inventory_service.expiry_sweep(
                    db, allowed_branch_ids=[branch_id], trigger="manual"
                )
                await db.commit()
            except Exception as exc:
                await db.rollback()
                self.last_error = f"expired lot refused: {exc!r}"
                return
            self.exercised["expired_lot"] = True
            return

        if op.kind == "card_refund":
            card_invoices = (
                (
                    await db.execute(
                        text(
                            "SELECT id FROM invoices WHERE branch_id = :b "
                            "AND payment_method = 'card' AND status = 'completed' "
                            "AND NOT is_deleted ORDER BY created_at DESC"
                        ).bindparams(b=branch_id)
                    )
                )
                .scalars()
                .all()
            )
            # THE RULE THIS PATH EXISTS FOR: a refund by card leaves the drawer where it was. The
            # end-of-day cash identity would see a wrong payout, but only as an unexplained
            # difference in a drawer that also took cash sales and cash refunds; here it is
            # attributable to one operation.
            live = await db.get(cashier_service.CashSession, self.session_id)
            await db.refresh(live)
            before = Decimal(
                str((await cashier_service.session_summary(db, live))["expected_cash"])
            )
            points_before = await self._points_before(db)
            for candidate in card_invoices:
                view = await return_service.get_returnable(db, candidate)
                lines = [
                    entry for entry in view.get("lines", []) if Decimal(entry["returnable_qty"]) > 0
                ]
                if not lines:
                    continue
                try:
                    note = await return_service.create_return(
                        db,
                        actor=cashier,
                        original_invoice_id=candidate,
                        lines=[
                            ReturnLine(
                                invoice_item_id=uuid.UUID(str(lines[0]["invoice_item_id"])),
                                quantity=Decimal(1),
                                condition="sound",
                            )
                        ],
                        reason="مرتجع بطاقة",
                        refund_method="card",
                    )
                except Exception as exc:
                    await db.rollback()
                    self.last_error = f"card refund refused: {exc!r}"
                    return
                await db.commit()
                if candidate in self.loyalty_invoices:
                    self._model_loyalty_reversal(candidate, note, points_before)
                live = await db.get(cashier_service.CashSession, self.session_id)
                await db.refresh(live)
                after = Decimal(
                    str((await cashier_service.session_summary(db, live))["expected_cash"])
                )
                if after != before:
                    self.early_violations.append(
                        f"a card refund moved the drawer: expected cash went {before} -> {after} "
                        f"for invoice {candidate}"
                    )
                self.exercised["card_refund"] = True
                return
            return

        if op.kind == "close":
            # THE POST-CLOSE SHAPE IS RESERVED, NOT DISCOVERED. Before the drawer closes, the day
            # makes one cash sale of one unit - putting stock on the shelf first if it has none -
            # so that the refund after the close always has an invoice to point at. Discovering at
            # close time that nothing is returnable is how a day silently loses the case.
            async def _fresh_cash_sale() -> uuid.UUID | None:
                for attempt in (1, 2):
                    try:
                        fresh = await sales_service.create_sale(
                            db,
                            branch_id=branch_id,
                            lines=[
                                SaleLine(
                                    quantity=Decimal(1),
                                    medication_id=self.med_id,
                                    packaging_id=self.strip_id,
                                )
                            ],
                            cashier=cashier,
                            payment_method="cash",
                        )
                    except Exception as exc:
                        await db.rollback()
                        if attempt == 2:
                            self.last_error = f"no invoice to reserve before the close: {exc!r}"
                            return None
                        await inventory_service.receive_stock(
                            db,
                            actor=cashier,
                            branch_id=branch_id,
                            medication_id=self.med_id,
                            batch_number=f"P-{uuid.uuid4().hex[:8]}",
                            expiry_date=pharmacy_today() + dt.timedelta(days=60),
                            quantity=Decimal(5),
                            purchase_price=Decimal("18.00"),
                        )
                        await db.commit()
                    else:
                        self.invoices.append(fresh.id)
                        await db.commit()
                        return fresh.id
                return None

            refund_target = await _fresh_cash_sale()

            session = await db.get(cashier_service.CashSession, self.session_id)
            await db.refresh(session)
            summary = await cashier_service.session_summary(db, session)
            await cashier_service.close_session(
                db,
                actor=cashier,
                cash_session=session,
                counted_cash=Decimal(str(summary["expected_cash"])),
            )
            await db.commit()
            self.pre_close_invoices = list(self.invoices)
            reopened = await cashier_service.open_session(
                db, actor=cashier, branch_id=branch_id, opening_float=Decimal("50.00")
            )
            self.session_id = reopened.id
            await db.commit()

            # THE REFUND AFTER THE CLOSE, against the drawer that has just been closed. Cash,
            # because the product refuses to refund a card sale in cash without a manager's
            # override - a guard this day respects rather than climbs.
            if refund_target is not None:
                view = await return_service.get_returnable(db, refund_target)
                lines = [
                    line for line in view.get("lines", []) if Decimal(line["returnable_qty"]) > 0
                ]
                if lines:
                    try:
                        await return_service.create_return(
                            db,
                            actor=cashier,
                            original_invoice_id=refund_target,
                            lines=[
                                ReturnLine(
                                    invoice_item_id=uuid.UUID(str(lines[0]["invoice_item_id"])),
                                    quantity=Decimal(1),
                                    condition="sound",
                                )
                            ],
                            reason="مرتجع بعد الإغلاق",
                            refund_method="cash",
                        )
                    except Exception as exc:
                        await db.rollback()
                        self.last_error = f"post-close refund refused: {exc!r}"
                        return
                    await db.commit()
                    self.exercised["post_close_refund"] = True
            return

        raise AssertionError(f"unknown operation {op.kind}")

    async def _cash_identity(self, db: AsyncSession, session_id: uuid.UUID, out: list[str]) -> None:
        """The drawer's figure against the equation the product prints on its close sheet:
        float + cash payments - cash expenses + movements in - movements out = expected."""
        session = await db.get(cashier_service.CashSession, session_id)
        await db.refresh(session)  # a commit expired it; async SQLAlchemy will not lazy-load here
        summary = await cashier_service.session_summary(db, session)
        cash_total = Decimal(
            str(
                (
                    await db.execute(
                        text(
                            "SELECT COALESCE(SUM(amount), 0) FROM payments "
                            "WHERE cash_session_id = :s AND method = 'cash' AND NOT is_deleted"
                        ).bindparams(s=session_id)
                    )
                ).scalar_one()
            )
        )
        cash_expenses = Decimal(
            str(
                (
                    await db.execute(
                        text(
                            "SELECT COALESCE(SUM(amount), 0) FROM expenses "
                            "WHERE cash_session_id = :s AND payment_method = 'cash' "
                            "AND NOT is_deleted"
                        ).bindparams(s=session_id)
                    )
                ).scalar_one()
            )
        )
        mv = (
            await db.execute(
                text(
                    "SELECT COALESCE(SUM(amount) FILTER (WHERE amount > 0), 0), "
                    "COALESCE(-SUM(amount) FILTER (WHERE amount < 0), 0) "
                    "FROM cash_movements WHERE cash_session_id = :s AND NOT is_deleted"
                ).bindparams(s=session_id)
            )
        ).one()
        opening = Decimal(str(session.opening_float))
        expected = opening + cash_total - cash_expenses + Decimal(str(mv[0])) - Decimal(str(mv[1]))
        if Decimal(str(summary["expected_cash"])) != expected:
            out.append(
                f"cash identity: session {session_id} says "
                f"expected_cash={summary['expected_cash']} but "
                f"float {opening} + cash {cash_total} - expenses {cash_expenses} + in {mv[0]} "
                f"- out {mv[1]} = {expected}"
            )

    async def _points_before(self, db) -> int:
        return int(
            (
                await db.execute(
                    text("SELECT loyalty_points FROM customers WHERE id = :c").bindparams(
                        c=self.customer_id
                    )
                )
            ).scalar_one()
        )

    def _model_loyalty_reversal(self, invoice_id: uuid.UUID, note, balance_before: int) -> None:
        """What the product does with the points when a loyalty invoice is returned.

        This is the reversal the day used to stand down on. The figures come from the credit note
        and the original invoice, through the product's own published rules, not from the ledger:
        the earned points reverse by the DIFFERENCE of the floored accrual over the cumulative
        refunded amount - so buying and returning in slices cannot farm points - and the points
        redeemed on the invoice come back in proportion to the refunded share, capped at what was
        spent and at what has not already been restored. The reversal is clamped to the balance
        the customer held at that moment, which is the one input that has to come from the
        product's state rather than from the day's own arithmetic.
        """
        state = self.loyalty_state.get(invoice_id)
        if state is None or state["total"] <= 0:
            # Nothing to model: a walk-in sale has no customer and a zero-total invoice has no
            # proportional base. The stand-down stays for this case only, and it is counted.
            self.loyalty_unmodelled += 1
            return
        # THE CUMULATIVE-DIFFERENCE RULE IS A FRAUD CONTROL, NOT AN IMPLEMENTATION DETAIL. The sale
        # floors its accrual once, on the whole total. Flooring each refunded slice on its own
        # would hand back less than the sale granted, and a customer could buy and return in
        # pieces to farm the remainder every cycle. A future simplification of this line to
        # floor-per-slice would look harmless and would be a money leak.
        refunded = Decimal(str(note.total))
        before = state["refunded"]
        after = min(before + refunded, state["total"])
        # A REVERSAL CANNOT CREATE POINTS, so it is clamped to the balance the customer holds at
        # this moment - a rule of the product, not a defensive guard in the test. The balance is
        # read before the return runs because that is the figure the product clamps against.
        reverse = min(int(after) - int(before), balance_before)  # 1 point per EGP, floored
        if reverse > 0:
            self.points_expected -= reverse
        if state["redeemed"]:
            target = int(Decimal(state["redeemed"]) * min(after, state["total"]) / state["total"])
            restore = min(max(target - state["restored"], 0), state["redeemed"] - state["restored"])
            self.points_expected += restore
            state["restored"] += restore
        state["refunded"] = after

    async def violations(self) -> list[str]:
        """The five identities, read independently of the product's own summaries."""
        db = self.db
        assert (
            self.session_id is not None and self.med_id is not None and self.branch_id is not None
        )
        branch_id = self.branch_id
        out: list[str] = list(self.early_violations)

        # 1. CASH. The drawer's figure against the equation the product prints on its close sheet:
        #    float + cash payments - cash expenses + movements in - movements out = expected.
        # EVERY session of the branch, not only the open one: a refund that lands on a closed
        # drawer is exactly the case this identity has to see.
        sessions = (
            (
                await db.execute(
                    text(
                        "SELECT id FROM cash_sessions WHERE branch_id = :b AND NOT is_deleted "
                        "ORDER BY opened_at"
                    ).bindparams(b=branch_id)
                )
            )
            .scalars()
            .all()
        )
        for one in sessions:
            await self._cash_identity(db, one, out)

        # 2. STOCK.
        cached = (
            await db.execute(
                text(
                    "SELECT COALESCE(SUM(cached_quantity), 0) FROM branch_inventory "
                    "WHERE branch_id = :b"
                ).bindparams(b=branch_id)
            )
        ).scalar_one()
        batch = (
            await db.execute(
                text(
                    "SELECT COALESCE(SUM(quantity - held_quantity), 0), COALESCE(MIN(quantity), 0) "
                    "FROM medication_batches WHERE branch_id = :b "
                    "AND status = 'active' AND NOT is_deleted AND expiry_date >= CURRENT_DATE"
                ).bindparams(b=branch_id)
            )
        ).one()
        if Decimal(str(cached)) != Decimal(str(batch[0])):
            out.append(
                f"stock identity: the cache reads {cached} while the sellable batches hold "
                f"{batch[0]} "
                f"(active, unexpired, minus held)"
            )
        if Decimal(str(batch[1])) < Decimal(0):
            out.append(f"stock identity: a batch quantity went negative ({batch[1]})")

        # 3. SUPPLIER. The ledger's own sum against the balance the product computes for it.
        # The rows are signed (a payment is a negative entry, and so is a credit opening balance),
        # so this is a plain SUM - the first version of this check negated the payment rows and
        # reported a disagreement that was mine, not the product's.
        if self.supplier_id is not None:
            ledger = Decimal(
                str(
                    (
                        await db.execute(
                            text(
                                "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries "
                                "WHERE supplier_id = :s AND NOT is_deleted"
                            ).bindparams(s=self.supplier_id)
                        )
                    ).scalar_one()
                )
            )
            product_balance = await supplier_service._balance_of(db, self.supplier_id)
            if ledger != Decimal(str(product_balance)):
                out.append(
                    f"supplier identity: the ledger sums to {ledger} but the product's "
                    f"balance reads {product_balance}"
                )

        # 4. LOYALTY. Loyalty is money the pharmacy owes, so it gets an identity like the rest:
        # the balance the customer record carries against the append-only ledger that is supposed
        # to be its truth, and against what this day's own earn, burn and return reversals should
        # have moved. All-earn-no-burn and all-burn-no-earn both fail. A return on a loyalty
        # invoice used to stand this comparison down; the reversal is modelled now, so the check
        # holds through it and only an invoice the day cannot model stands down.
        if self.customer_id is not None:
            balance = int(
                (
                    await db.execute(
                        text("SELECT loyalty_points FROM customers WHERE id = :c").bindparams(
                            c=self.customer_id
                        )
                    )
                ).scalar_one()
            )
            ledger = int(
                (
                    await db.execute(
                        text(
                            "SELECT COALESCE(SUM(points_delta), 0) FROM loyalty_transactions "
                            "WHERE customer_id = :c AND NOT is_deleted"
                        ).bindparams(c=self.customer_id)
                    )
                ).scalar_one()
            )
            if balance != ledger:
                out.append(
                    f"loyalty identity: the customer balance reads {balance} while the ledger "
                    f"sums to {ledger}"
                )
            if self.loyalty_unmodelled == 0 and balance != self.points_expected:
                out.append(
                    f"loyalty identity: the balance reads {balance} while the day's earn and burn "
                    f"should have moved {self.points_expected}"
                )

        # 5. INVOICE. Every invoice's total equals the money recorded against it.
        rows = (
            await db.execute(
                text(
                    "SELECT i.id, i.total, COALESCE(SUM(p.amount), 0) FROM invoices i "
                    "LEFT JOIN payments p ON p.invoice_id = i.id AND NOT p.is_deleted "
                    "WHERE i.branch_id = :b AND NOT i.is_deleted GROUP BY i.id, i.total"
                ).bindparams(b=branch_id)
            )
        ).all()
        for invoice_id, total, paid in rows:
            if Decimal(str(total)) != Decimal(str(paid)):
                out.append(
                    f"invoice identity: invoice {invoice_id} total {total} against payments {paid}"
                )
        return out


async def _run(
    db_session: AsyncSession, ops: list[Op]
) -> tuple[list[str], list[Op], dict[str, bool], str, int]:
    """Apply the day; return the first failure, the ops up to it, what it exercised, the last
    refusal, and how often the loyalty expectation had to stand down."""
    day = Day(db_session)
    await day.setup()
    applied: list[Op] = []
    for op in ops:
        await day.apply(op)
        applied.append(op)
        problems = await day.violations()
        if problems:
            return problems, applied, day.exercised, day.last_error, day.loyalty_unmodelled
    return [], applied, day.exercised, day.last_error, day.loyalty_unmodelled


@pytest.mark.asyncio
@pytest.mark.parametrize("seed", SEEDS)
async def test_a_generated_day_keeps_its_identities(db_session: AsyncSession, seed: int) -> None:
    ops = plan(seed)
    problems, applied, exercised, day_error, day_unmodelled = await _run(db_session, ops)

    if problems:
        # SHRINK: halve the prefix until the failure stops reproducing.
        best, best_problems = applied, problems
        while len(best) > 1:
            half = best[: max(1, len(best) // 2)]
            found, applied_half, _, _, _ = await _run(db_session, half)
            if not found:
                break
            best, best_problems = applied_half, found
        raise AssertionError(
            "the generated day broke an identity\n"
            f"  seed: {seed}\n"
            f"  replay: PHARMAOS_PROPERTY_SEEDS={seed} pytest tests/test_property_day.py\n"
            f"  reduced to {len(best)} operation(s): "
            + " ".join(str(op) for op in best)
            + "\n  first failure: "
            + best_problems[0]
            + "\n  full day: "
            + " ".join(str(op) for op in ops)
        )

    # AN IDENTITY THAT NEVER RAN IS NOT AN IDENTITY THAT HELD. A day that happens to contain no
    # purchase leaves the supplier check inert and the run green - the same defect as a gate whose
    # step was skipped. Unless the caller says otherwise, an unexercised operation fails the run.
    if os.environ.get("PHARMAOS_PROPERTY_ALLOW_UNEXERCISED") != "1":
        assert day_unmodelled <= 2, (
            f"seed {seed}: the loyalty expectation stood down {day_unmodelled} times in one day. "
            "The reversal IS modelled now, so a stand-down means a return hit an invoice whose "
            "points this day cannot compute - and one that happens more than twice a day is the "
            "generator building an invoice the model does not cover, not a corner case."
        )
        missing = [name for name, ran in exercised.items() if not ran]
        assert not missing, (
            f"seed {seed}: the day never exercised {missing}, so those identities proved nothing. "
            f"Last refusal seen: {day_error!r}. "
            f"Loyalty stand-downs this day: {day_unmodelled}. "
            f"Day: {' '.join(str(op) for op in ops)}"
        )
