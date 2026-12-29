"""A recommendation is a record: its figures, its rule, the decision about it, and the outcome.

The gap this covers was measured, not imagined: nothing in the tree could store a recommendation,
the version of the rule that produced it, who accepted, changed or rejected it, or what was
actually bought and sold afterwards. An owner asked to spend money on a number could not check the
number, and the engine could never be shown to be right or wrong about anything.

Six things are held here, and each is a different way the record could lie:

  * the figures and the rule version survive the write, including the packaging factor the
    comparison depends on;
  * a person who edits the suggested quantity leaves BOTH numbers on the record - the rule's and
    theirs - because "how often a human overrode the rule" is the question this exists to answer;
  * a rejection carries a reason, and a rejection without one is refused;
  * a second decision is refused rather than replacing the first, which is what makes the first
    one evidence;
  * the comparison answers recommended / bought / sold for one line, in the line's own packaging
    units, over the window the line itself named;
  * the money on a line follows the one redaction rule: a pharmacist holding purchases.view reads
    the plan with cost and value blanked, a branch manager reads the same route with them.

Everything runs against a real database: the comparison is arithmetic over a real purchase receipt
and a real sale, and a stub would prove nothing about it.
"""

from __future__ import annotations

import datetime as dt
import pathlib
import sys
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationBarcode,
    MedicationBatch,
    MedicationPackaging,
    PurchasePlanDecision,
    PurchasePlanLine,
    User,
)
from pharmaos_api.services import (
    catalog_service,
    purchase_plan_service,
    purchase_service,
    sales_service,
)
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer
from tests.test_alerts_m6 import _login, _seed_role_user
from tests.test_skeleton_sale import branch, cashier  # noqa: F401  (pytest fixtures)

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

pytestmark = pytest.mark.asyncio

#: The fixtures are imported for pytest, which resolves them by name in this module.
SHARED_FIXTURES = (branch, cashier)


async def _medication(
    db_session: AsyncSession, branch: Branch, *, tablets: int = 300
) -> tuple[Medication, MedicationPackaging, MedicationPackaging, str]:
    """A medicine with box / strip / tablet levels and one batch, built as the product builds it.

    Box = 3 strips, strip = 10 tablets, so one box is 30 smallest units and the factor the plan line
    freezes is 30. The strip is the sellable default and carries the barcode.
    """
    unit_ids = {}
    for name_ar in ("علبة", "شريط", "قرص"):
        unit_ids[name_ar] = (
            await db_session.execute(
                text(
                    "INSERT INTO units (name_ar) VALUES (:n) "
                    "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
                ).bindparams(n=name_ar)
            )
        ).scalar_one()

    med = Medication(trade_name=f"PlanMed {uuid.uuid4().hex[:6]}", trade_name_ar="دواء خطة")
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_ids["علبة"],
        name_ar="علبة",
        qty_in_parent=None,
        selling_price=Decimal("90.00"),
    )
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=unit_ids["شريط"],
        name_ar="شريط",
        qty_in_parent=Decimal(3),
        selling_price=Decimal("30.00"),
        is_default_sale=True,
    )
    tablet = MedicationPackaging(
        medication_id=med.id,
        level=3,
        unit_id=unit_ids["قرص"],
        name_ar="قرص",
        qty_in_parent=Decimal(10),
        selling_price=Decimal("3.50"),
    )
    db_session.add_all([box, strip, tablet])
    await db_session.flush()

    barcode = f"633{uuid.uuid4().int % 10**10:010d}"
    db_session.add(
        MedicationBarcode(
            medication_id=med.id, packaging_id=strip.id, barcode=barcode, is_primary=True
        )
    )
    db_session.add(
        MedicationBatch(
            branch_id=branch.id,
            medication_id=med.id,
            batch_number=f"{uuid.uuid4().hex[:8]}-B1",
            expiry_date=pharmacy_today() + dt.timedelta(days=300),
            quantity=Decimal(tablets),
            purchase_price=Decimal("2.00"),
        )
    )
    await db_session.commit()
    return med, box, strip, barcode


def _recommendation(
    med: Medication, packaging: MedicationPackaging, **overrides: object
) -> purchase_plan_service.RecommendationIn:
    base: dict[str, object] = {
        "medication_id": med.id,
        "packaging_id": packaging.id,
        "on_hand_qty": Decimal("0.000"),
        "on_order_qty": Decimal("0.000"),
        "sold_qty_window": Decimal("10.000"),
        "demand_window_days": 30,
        "suggested_qty": Decimal("5.000"),
        "reason_code": "below_reorder",
        "reorder_point": Decimal("20.000"),
        "unit_cost": Decimal("60.0000"),
        "inputs": {"source": "test", "window": 30},
    }
    base.update(overrides)
    return purchase_plan_service.RecommendationIn(**base)  # type: ignore[arg-type]


async def _record(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    rec: purchase_plan_service.RecommendationIn,
) -> dict[str, object]:
    return await purchase_plan_service.record_run(
        db_session,
        actor=actor,
        branch_id=branch.id,
        rule_name="classical.reorder_point",
        rule_version="1",
        recommendations=[rec],
    )


async def _only_line(db_session: AsyncSession, recorded: dict[str, object]) -> PurchasePlanLine:
    return (
        await db_session.execute(
            select(PurchasePlanLine).where(
                PurchasePlanLine.run_id == uuid.UUID(str(recorded["run_id"]))
            )
        )
    ).scalar_one()


async def test_the_frozen_pack_factor_is_the_ledger_s_own_factor(
    db_session: AsyncSession, branch: Branch
) -> None:
    """The plan freezes its own copy of a rule the batch ledger already owns.

    `_factor` restates catalog_service.smallest_unit_factor as a pure function so a whole plan can
    be compared without one query per line, and the service's own docstring promises this test
    exists. Two copies of one rule are a defect on the day they disagree, and the day they disagree
    every quantity on the plan screen is wrong in a way that still looks plausible - so the two are
    compared here at every level of a three-level medicine (box = 3 strips, strip = 10 tablets).
    """
    med, box, strip, _ = await _medication(db_session, branch)
    levels, by_id = await purchase_plan_service._levels_by_medication(db_session, [med.id])
    tablet = next(p for p in by_id.values() if p.level == 3)

    for packaging in (box, strip, tablet):
        frozen = purchase_plan_service._factor(levels[med.id], packaging.level)
        ledger = await catalog_service.smallest_unit_factor(db_session, med.id, packaging.level)
        assert frozen == ledger, f"level {packaging.level}: plan {frozen} vs ledger {ledger}"

    # The numbers themselves, so a change to both copies at once is still caught.
    assert purchase_plan_service._factor(levels[med.id], box.level) == Decimal(30)
    assert purchase_plan_service._factor(levels[med.id], strip.level) == Decimal(10)


async def test_a_recommendation_keeps_its_figures_and_the_rule_that_produced_it(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The figures, the rule version, the frozen packaging factor and the input snapshot survive."""
    med, box, _strip, _barcode = await _medication(db_session, branch)
    recorded = await _record(db_session, cashier, branch, _recommendation(med, box))
    await db_session.commit()

    line = await _only_line(db_session, recorded)
    assert line.rule_name == "classical.reorder_point"
    assert line.rule_version == "1"
    assert line.sold_qty_window == Decimal("10.000")
    assert line.demand_window_days == 30
    assert line.reorder_point == Decimal("20.000")
    # 3 strips in a box x 10 tablets in a strip. Frozen here so the comparison cannot move when
    # somebody edits a pack size in the catalogue.
    assert line.units_per_pack == Decimal("30.000")
    assert line.inputs == {"source": "test", "window": 30}
    assert line.as_of == pharmacy_today()


async def test_an_edited_recommendation_keeps_both_numbers(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The rule said 5, the pharmacist ordered 3, and the record says both."""
    med, box, _strip, _barcode = await _medication(db_session, branch)
    recorded = await _record(db_session, cashier, branch, _recommendation(med, box))
    await db_session.commit()
    line = await _only_line(db_session, recorded)

    decided = await purchase_plan_service.decide(
        db_session,
        actor=cashier,
        line_id=line.id,
        action="change",
        accepted_qty=Decimal("3"),
        reason=None,
    )
    await db_session.commit()

    row = (
        await db_session.execute(
            select(PurchasePlanDecision).where(PurchasePlanDecision.line_id == line.id)
        )
    ).scalar_one()
    assert row.action == "change"
    assert row.suggested_qty == Decimal("5.000")
    assert row.accepted_qty == Decimal("3.000")
    assert row.decided_by == cashier.id
    assert decided["accepted_qty"] == "3.000"


async def test_a_change_that_is_really_an_acceptance_is_refused(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """Same quantity recorded as a "change" would inflate how often people override the rule."""
    med, box, _strip, _barcode = await _medication(db_session, branch)
    recorded = await _record(db_session, cashier, branch, _recommendation(med, box))
    await db_session.commit()
    line = await _only_line(db_session, recorded)

    with pytest.raises(ApiError) as refused:
        await purchase_plan_service.decide(
            db_session,
            actor=cashier,
            line_id=line.id,
            action="change",
            accepted_qty=Decimal("5"),
            reason=None,
        )
    assert refused.value.code == ErrorCode.VALIDATION_FAILED


async def test_a_rejection_records_its_reason_and_one_without_a_reason_is_refused(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """A rejection is a decision somebody will read in six months; it has to say why."""
    med, box, _strip, _barcode = await _medication(db_session, branch)
    recorded = await _record(db_session, cashier, branch, _recommendation(med, box))
    await db_session.commit()
    line = await _only_line(db_session, recorded)
    # THE ID IS TAKEN BEFORE THE ROLLBACK THAT EXPIRES THE INSTANCE. A rollback expires every ORM
    # object in the session, so reading line.id afterwards re-fetches it lazily - outside the async
    # context - and the test dies with MissingGreenlet before it asserts anything about the
    # rejection. The id is a value, not a row: hold it.
    line_id = line.id

    with pytest.raises(ApiError):
        await purchase_plan_service.decide(
            db_session,
            actor=cashier,
            line_id=line_id,
            action="reject",
            accepted_qty=None,
            reason="   ",
        )
    await db_session.rollback()
    # The rollback expires every loaded object, and `decide` reads the actor's own columns to stamp
    # the decision: without this refresh the second call dies in a MissingGreenlet instead of
    # recording the rejection this test exists to prove.
    await db_session.refresh(cashier)

    await purchase_plan_service.decide(
        db_session,
        actor=cashier,
        line_id=line_id,
        action="reject",
        accepted_qty=None,
        reason="المورد مش بيوفر العلبة، والبديل أرخص",
    )
    await db_session.commit()
    row = (
        await db_session.execute(
            select(PurchasePlanDecision).where(PurchasePlanDecision.line_id == line_id)
        )
    ).scalar_one()
    assert row.action == "reject"
    assert row.accepted_qty is None
    assert "البديل" in (row.reason or "")


async def test_a_second_decision_is_refused_rather_than_replacing_the_first(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The first decision is what the pharmacy acted on; a replaceable record is not evidence."""
    med, box, _strip, _barcode = await _medication(db_session, branch)
    recorded = await _record(db_session, cashier, branch, _recommendation(med, box))
    await db_session.commit()
    line = await _only_line(db_session, recorded)
    await purchase_plan_service.decide(
        db_session, actor=cashier, line_id=line.id, action="accept", accepted_qty=None, reason=None
    )
    await db_session.commit()

    with pytest.raises(ApiError) as refused:
        await purchase_plan_service.decide(
            db_session,
            actor=cashier,
            line_id=line.id,
            action="reject",
            accepted_qty=None,
            reason="غيّرت رأيي",
        )
    assert refused.value.code == ErrorCode.PLAN_LINE_ALREADY_DECIDED


async def test_the_comparison_answers_recommended_bought_and_sold_for_one_line(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The engine can be checked against reality: 5 boxes recommended, 2 bought, one strip sold.

    Everything is in the line's own packaging units (boxes): 2 boxes received is 2.000, and one
    strip sold is 10 of the 30 tablets in a box, so 0.333.
    """
    med, box, _strip, barcode = await _medication(db_session, branch)
    recorded = await _record(db_session, cashier, branch, _recommendation(med, box))
    await db_session.commit()
    assert recorded["lines"] == 1

    supplier_id = (
        await db_session.execute(
            text("INSERT INTO suppliers (name) VALUES (:n) RETURNING id").bindparams(
                n=f"مورد {uuid.uuid4().hex[:6]}"
            )
        )
    ).scalar_one()
    po, items = await purchase_service.create_purchase_order(
        db_session,
        actor=cashier,
        branch_id=branch.id,
        supplier_id=supplier_id,
        expected_date=None,
        notes=None,
        lines=[
            purchase_service.PurchaseLineIn(
                medication_id=med.id,
                packaging_id=box.id,
                qty_ordered=Decimal("2"),
                unit_cost=Decimal("60.0000"),
            )
        ],
    )
    # Goods-in happens against an order somebody approved: receiving a draft is refused, and the
    # refusal is the product's, not a test convenience.
    po = await purchase_service.submit(db_session, actor=cashier, po=po)
    po = await purchase_service.approve(db_session, actor=cashier, po=po)
    await purchase_service.receive(
        db_session,
        actor=cashier,
        po=po,
        receipts=[
            purchase_service.ReceiptLineIn(
                purchase_item_id=items[0].id,
                batch_number=f"RCV-{uuid.uuid4().hex[:6]}",
                expiry_date=pharmacy_today() + dt.timedelta(days=400),
                quantity=Decimal("2"),
            )
        ],
        idempotency_key=None,
    )
    await open_drawer(db_session, cashier, branch.id)
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(barcode=barcode, quantity=Decimal(1))],
        cashier=cashier,
    )
    await db_session.commit()

    plan = await purchase_plan_service.list_plan(db_session, branch_id=branch.id)
    line = next(row for row in plan["lines"] if row["medication_id"] == str(med.id))
    outcome = line["outcome"]
    assert outcome["recommended_qty"] == "5.000"
    assert outcome["purchased_qty"] == "2.000"
    # One strip = 10 tablets = a third of the 30-tablet box.
    assert outcome["sold_qty"] == "0.333"
    assert outcome["state"] == "open"
    assert outcome["window_end"] > outcome["window_start"]


async def test_the_plan_blanks_money_for_a_pharmacist_and_shows_it_to_a_manager(
    client, db_session: AsyncSession, branch: Branch, cashier: User
) -> None:  # type: ignore[no-untyped-def]
    """purchases.view is not reports.financial: the quantities stay, the cost and value do not.

    The control is the same route with a branch manager, because a route that never sent the field
    would pass the first assertion for the wrong reason.
    """
    med, box, _strip, _barcode = await _medication(db_session, branch)
    await _record(db_session, cashier, branch, _recommendation(med, box))
    await db_session.commit()

    csrf = await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    response = await client.get(
        f"/api/v1/purchases/plan?branch_id={branch.id}", headers={"X-CSRF-Token": csrf}
    )
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    assert body["count"] >= 1
    line = next(row for row in body["lines"] if row["medication_id"] == str(med.id))
    assert line["unit_cost"] is None
    assert line["value"] is None
    # The quantity is not money and stays: the screen still shows what to buy.
    assert line["suggested_qty"] == "5.000"

    manager = await _login(client, await _seed_role_user(db_session, "branch_manager", branch.id))
    control = await client.get(
        f"/api/v1/purchases/plan?branch_id={branch.id}", headers={"X-CSRF-Token": manager}
    )
    assert control.status_code == 200, control.text
    shown = next(
        row for row in control.json()["data"]["lines"] if row["medication_id"] == str(med.id)
    )
    assert shown["unit_cost"] == "60.0000"
    assert shown["value"] == "300.00"
