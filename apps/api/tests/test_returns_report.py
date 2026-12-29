"""The returns report: who performed it, who authorized it, and what comes back.

WHAT THESE PROVE, and why each one exists:

* THE TWO EMPLOYEE FIGURES ARE TWO LISTS, not one blended "person". `created_by` is who took
  the goods back; `approved_by` is a separate approval (20261223000600) and is NULL when the
  performer acted under their own `sales.return`. A report that merged them would answer
  neither question, so the returns with no separate approval are stated as their own row.
* THE TWO PRODUCT RANKINGS ANSWER TWO QUESTIONS. Value is the money the credit notes cost;
  count is how often the product came back, which is the figure that decides whether to keep
  stocking it - so the count ranking carries the reason, with how many lines it covers and how
  many carried none, rather than one reason presented as if it explained every return.
* EVERY FIGURE IS A DATABASE AGGREGATE OVER THE WHOLE FILTERED SET. The page-size test is the
  point of the file: with 55 returns and a 50-row drill page, the figure must say 55 and the
  drill's own `totals` must say 55 while the page carries 50. A figure summed from a page would
  say 50, and that is the defect these tests exist to catch.
* A VOIDED CREDIT NOTE IS LEFT OUT AND STATED (`excluded`), not silently dropped.

Every test runs against the real PostgreSQL the suite is pointed at (conftest refuses anything
that is not the QA database).
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    Invoice,
    InvoiceItem,
    MedicationBarcode,
    MedicationPackaging,
    Role,
    User,
)
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import analytics_service, return_service
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer
from tests.test_analytics_drill import _make_med, _sale


async def _role_id(session: AsyncSession, code: str) -> uuid.UUID:
    return (await session.execute(select(Role.id).where(Role.code == code))).scalar_one()


async def _person(session: AsyncSession, *, role_code: str) -> User:
    user = User(
        username=f"rr_{uuid.uuid4().hex[:8]}",
        full_name=f"موظف {uuid.uuid4().hex[:4]}",
        password_hash=hash_password("T3st!passw0rd"),
        role_id=await _role_id(session, role_code),
    )
    session.add(user)
    await session.commit()
    return (await session.execute(select(User).where(User.id == user.id))).scalar_one()


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def seller(db_session: AsyncSession, branch: Branch) -> User:
    user = await _person(db_session, role_code="pharmacist")
    await db_session.execute(
        text(
            "INSERT INTO user_branches (user_id, branch_id) VALUES (:u, :b) "
            "ON CONFLICT (user_id, branch_id) DO NOTHING"
        ),
        {"u": user.id, "b": branch.id},
    )
    await db_session.commit()
    await open_drawer(db_session, user, branch.id)
    return user


@pytest.fixture
async def approver(db_session: AsyncSession, branch: Branch) -> User:
    user = await _person(db_session, role_code="branch_manager")
    await db_session.execute(
        text(
            "INSERT INTO user_branches (user_id, branch_id) VALUES (:u, :b) "
            "ON CONFLICT (user_id, branch_id) DO NOTHING"
        ),
        {"u": user.id, "b": branch.id},
    )
    await db_session.commit()
    return user


async def _expensive_med(db_session: AsyncSession, branch_id: uuid.UUID) -> str:
    """A second medicine whose single strip is worth far more than the cheap one's.

    `_make_med` prices every strip at 30.00, so the packaging row behind the barcode just made
    is re-priced here; the medicine's own price is on that row, not on the medicine.
    """
    barcode = await _make_med(db_session, branch_id)
    barcode_row = (
        await db_session.execute(
            select(MedicationBarcode).where(MedicationBarcode.barcode == barcode)
        )
    ).scalar_one()
    packaging = (
        await db_session.execute(
            select(MedicationPackaging).where(MedicationPackaging.id == barcode_row.packaging_id)
        )
    ).scalar_one()
    packaging.selling_price = Decimal("900.00")
    await db_session.commit()
    return barcode


async def _return_one(
    db_session: AsyncSession,
    *,
    actor: User,
    invoice: Invoice,
    quantity: int = 1,
    reason: str | None = None,
    approved_by: User | None = None,
) -> object:
    item = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)))
        .scalars()
        .first()
    )
    assert item is not None
    note = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal(quantity), condition="sound"
            )
        ],
        reason=reason,
        refund_method="cash",
        approved_by_username=approved_by.username if approved_by is not None else None,
    )
    await db_session.commit()
    return note


async def test_the_two_employee_figures_are_two_lists_and_the_rest_is_named(
    db_session: AsyncSession, seller: User, approver: User, branch: Branch
) -> None:
    barcode = await _make_med(db_session, branch.id)
    invoice = await _sale(db_session, seller, branch, barcode, strips=6)
    await _return_one(db_session, actor=seller, invoice=invoice, approved_by=approver)
    await _return_one(db_session, actor=seller, invoice=invoice)

    today = pharmacy_today()
    report = await analytics_service.returns_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )

    executor = report["by_executor"]
    assert isinstance(executor, list) and len(executor) == 1
    assert executor[0]["employee_id"] == str(seller.id)
    assert executor[0]["count"] == 2

    approving = report["by_approver"]
    assert isinstance(approving, list) and len(approving) == 1
    assert approving[0]["employee_id"] == str(approver.id)
    assert approving[0]["count"] == 1
    # The approver did not perform anything, and the performer did not approve anything: the
    # two lists are not two views of one set.
    assert all(row["employee_id"] != str(approver.id) for row in executor)
    assert all(row["employee_id"] != str(seller.id) for row in approving)

    self_authorized = report["self_authorized"]
    assert isinstance(self_authorized, dict)
    assert self_authorized["count"] == 1
    # ONE OF THE TWO RETURNS WAS SELF-AUTHORISED, so its total is half the executor's, not all of
    # it. The invariant that holds in general is the partition: what an approver signed for plus
    # what nobody signed for is everything the executor did. Asserting the halves against the whole
    # would have passed only on a seed where every return was self-authorised.
    assert self_authorized["total"] == "30.00", self_authorized
    assert Decimal(self_authorized["total"]) + Decimal(approving[0]["total"]) == Decimal(
        executor[0]["total"]
    )


async def test_each_employee_figure_opens_exactly_the_rows_it_counted(
    db_session: AsyncSession, seller: User, approver: User, branch: Branch
) -> None:
    barcode = await _make_med(db_session, branch.id)
    invoice = await _sale(db_session, seller, branch, barcode, strips=6)
    await _return_one(db_session, actor=seller, invoice=invoice, approved_by=approver)
    await _return_one(db_session, actor=seller, invoice=invoice)

    today = pharmacy_today()
    report = await analytics_service.returns_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    for section, role in (("by_executor", "executor"), ("by_approver", "approver")):
        for row in report[section]:
            drill = await analytics_service.return_operations(
                db_session,
                branch_id=branch.id,
                date_from=today,
                date_to=today,
                employee_id=uuid.UUID(row["employee_id"]),
                role=role,
            )
            assert drill["totals"]["return_count"] == row["count"]
            assert drill["totals"]["return_value"] == row["total"]
            assert len(drill["operations"]) == row["count"]


async def test_the_figures_are_aggregates_over_the_whole_set_not_over_a_page(
    db_session: AsyncSession, seller: User, branch: Branch
) -> None:
    """55 returns, a 50-row drill page: the figure must say 55, and so must the drill's totals.

    This is the test the whole file is for. A report that summed the page it had loaded would
    report 50 here, and nothing else in the suite would notice.
    """
    barcode = await _make_med(db_session, branch.id)
    invoice = await _sale(db_session, seller, branch, barcode, strips=60)
    for _ in range(55):
        await _return_one(db_session, actor=seller, invoice=invoice)

    today = pharmacy_today()
    report = await analytics_service.returns_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )

    assert report["by_executor"][0]["count"] == 55
    assert report["top_products_by_count"][0]["count"] == 55
    # 55 returns of ONE unit each, and this medicine's unit is its smallest unit - so the column
    # carries 55, not 550. The expectation here was written as though each return took ten; the
    # helper returns quantity=1 and the stored qty_smallest agrees, so the figure is the data's.
    assert report["top_products_by_value"][0]["qty_smallest"] == "55.000"

    page = await analytics_service.return_operations(
        db_session,
        branch_id=branch.id,
        date_from=today,
        date_to=today,
        employee_id=seller.id,
        limit=50,
    )
    assert len(page["operations"]) == 50
    assert page["totals"]["return_count"] == 55
    assert page["pagination"]["total"] == 55


async def test_the_value_ranking_and_the_count_ranking_disagree(
    db_session: AsyncSession, seller: User, branch: Branch
) -> None:
    """Three cheap returns against one expensive one: value ranks them the other way round."""
    cheap = await _make_med(db_session, branch.id)
    expensive = await _expensive_med(db_session, branch.id)
    cheap_invoice = await _sale(db_session, seller, branch, cheap, strips=6)
    expensive_invoice = await _sale(db_session, seller, branch, expensive, strips=6)

    for _ in range(3):
        await _return_one(db_session, actor=seller, invoice=cheap_invoice)
    await _return_one(db_session, actor=seller, invoice=expensive_invoice)

    today = pharmacy_today()
    report = await analytics_service.returns_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )

    by_value = report["top_products_by_value"]
    by_count = report["top_products_by_count"]
    assert by_value[0]["value"] == "900.00"
    assert by_count[0]["count"] == 3
    assert by_count[0]["medication_id"] != by_value[0]["medication_id"]
    # Each ranking is ordered by its own measure, over the whole set: no product is missing
    # from either list just because it led the other one.
    assert {row["medication_id"] for row in by_value} == {row["medication_id"] for row in by_count}


async def test_the_count_ranking_carries_the_reason_and_says_what_it_does_not_cover(
    db_session: AsyncSession, seller: User, branch: Branch
) -> None:
    barcode = await _make_med(db_session, branch.id)
    invoice = await _sale(db_session, seller, branch, barcode, strips=6)
    await _return_one(db_session, actor=seller, invoice=invoice, reason="منتهي الصلاحية")
    await _return_one(db_session, actor=seller, invoice=invoice, reason="منتهي الصلاحية")
    await _return_one(db_session, actor=seller, invoice=invoice, reason=None)

    today = pharmacy_today()
    report = await analytics_service.returns_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )

    row = report["top_products_by_count"][0]
    assert row["count"] == 3
    assert row["reason"] == "منتهي الصلاحية"
    assert row["reason_count"] == 2
    # The third return recorded no reason, and the row says so instead of letting the named
    # reason stand for all three.
    assert row["reason_unstated"] == 1


async def test_a_voided_credit_note_is_left_out_and_stated(
    db_session: AsyncSession, seller: User, branch: Branch
) -> None:
    barcode = await _make_med(db_session, branch.id)
    invoice = await _sale(db_session, seller, branch, barcode, strips=6)
    kept = await _return_one(db_session, actor=seller, invoice=invoice)
    voided = kept
    # A VOIDED CREDIT NOTE IS NOW WRITTEN, NOT MADE BY AN UPDATE (plan ٣.٦). `returns` is a money
    # table and carries the family's update guard, so a row cannot be flipped to is_deleted after
    # the fact - which is the hole the guard closes: a note that disappears takes its VAT and its
    # refund with it. The state itself is real (builds before the guard left such rows), so it is
    # reproduced the way it can still arise: an INSERT that carries the flag.
    copy_id = (
        await db_session.execute(
            text("""
                INSERT INTO returns
                SELECT (jsonb_populate_record(NULL::returns, to_jsonb(r) || jsonb_build_object(
                           'id', gen_random_uuid(),
                           'return_number', r.return_number || '-V',
                           'idempotency_key', NULL,
                           'is_deleted', TRUE))).*
                FROM returns r WHERE r.id = :id
                RETURNING id
                """),
            {"id": voided.id},
        )
    ).scalar_one()
    # The header's subtotal is checked against its lines, so the copy carries them too - the
    # same note, flagged as voided, which is the row an older build would have left behind.
    await db_session.execute(
        text("""
            INSERT INTO return_items
            SELECT (jsonb_populate_record(NULL::return_items, to_jsonb(ri) || jsonb_build_object(
                       'id', gen_random_uuid(),
                       'return_id', CAST(:new_id AS uuid)))).*
            FROM return_items ri WHERE ri.return_id = :id
            """),
        {"new_id": copy_id, "id": voided.id},
    )
    await db_session.commit()

    today = pharmacy_today()
    report = await analytics_service.returns_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )

    # ONE live note and one voided copy of it: the guard (plan ٣.٦) leaves no way to flip a live
    # note to is_deleted after the fact, so the voided row is inserted with the flag set.
    assert report["summary"]["return_count"] == 1
    assert report["figures"]["return_value"]["value"] == "30.00"
    excluded = report["excluded"]
    assert excluded["voided_count"] == 1
    assert excluded["voided_value"] == str(voided.total)
    assert str(kept.id) != str(copy_id)
