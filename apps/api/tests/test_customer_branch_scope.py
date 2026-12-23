"""Customer PII must follow explicit branch memberships."""

import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Customer, CustomerBranch, User
from pharmaos_api.services import sales_service
from pharmaos_api.services.sales_service import PaymentLine, SaleLine
from tests.test_branch_isolation import World, _login, _user
from tests.test_pos_api import _make_pos_med, _stock_tablets
from tests.customer_support import new_customer
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer_for_username

pytest_plugins = ("tests.test_branch_isolation",)


def _phone() -> str:
    """A phone unique to this run.

    The rows this file creates are committed, so a fixed literal is a precondition the next chunk
    can trip over: the gate runs many chunks against one database, and whether two tests share it is
    decided by a batch boundary. A phone whose value no assertion depends on therefore has to be
    unique per run rather than a constant.
    """
    return "01" + f"{uuid.uuid4().int % 10**9:09d}"


@pytest.fixture
def customer_world(world: World) -> World:
    return world


async def test_customer_detail_is_hidden_from_foreign_branch(
    client,
    db_session: AsyncSession,
    customer_world: World,  # type: ignore[no-untyped-def]
) -> None:
    customer = await new_customer(db_session, name="B-only", phone=_phone())
    db_session.add(customer)
    await db_session.flush()
    db_session.add(CustomerBranch(customer_id=customer.id, branch_id=customer_world.branch_b))
    await db_session.commit()

    headers = await _login(client, customer_world.member_a)
    response = await client.get(f"/api/v1/customers/{customer.id}", headers=headers)
    assert response.status_code == 404


async def test_customer_list_is_limited_to_member_branches(
    client,
    db_session: AsyncSession,
    customer_world: World,  # type: ignore[no-untyped-def]
) -> None:
    customer_a = await new_customer(db_session, name="A-only", phone=_phone())
    customer_b = await new_customer(db_session, name="B-only", phone=_phone())
    db_session.add_all([customer_a, customer_b])
    await db_session.flush()
    db_session.add_all(
        [
            CustomerBranch(customer_id=customer_a.id, branch_id=customer_world.branch_a),
            CustomerBranch(customer_id=customer_b.id, branch_id=customer_world.branch_b),
        ]
    )
    await db_session.commit()

    headers = await _login(client, customer_world.member_a)
    response = await client.get("/api/v1/customers", headers=headers)
    assert response.status_code == 200
    ids = {row["id"] for row in response.json()["data"]}
    assert str(customer_a.id) in ids
    assert str(customer_b.id) not in ids


async def test_direct_sale_service_rejects_foreign_customer(
    db_session: AsyncSession, customer_world: World
) -> None:
    actor = (
        await db_session.execute(select(User).where(User.username == customer_world.member_a))
    ).scalar_one()
    customer = await new_customer(db_session, name="B-only-sale", phone="01000000003")
    db_session.add(customer)
    await db_session.flush()
    db_session.add(CustomerBranch(customer_id=customer.id, branch_id=customer_world.branch_b))
    await db_session.commit()
    customer_id = customer.id

    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, customer_world.branch_a, ids["med_id"], 20)
    # sale-session-ok: both sales in this file must be REFUSED by the branch guard - a
    # customer outside the branch's world, and an unknown customer - and that guard fires
    # before the drawer is consulted, so the file deliberately sells with none open. What
    # is under test here is the refusal, not a sale that has to succeed.
    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=customer_world.branch_a,
            lines=[SaleLine(quantity=1, barcode=ids["barcode"])],
            cashier=actor,
            customer_id=customer_id,
        )
    assert exc.value.http_status == 403
    await db_session.rollback()
    invoice_count = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM invoices WHERE customer_id = :c").bindparams(c=customer_id)
        )
    ).scalar_one()
    assert invoice_count == 0


async def test_direct_sale_service_rejects_unknown_customer_with_validation_error(
    db_session: AsyncSession, customer_world: World
) -> None:
    import uuid

    from pharmaos_api.errors import ErrorCode

    actor = (
        await db_session.execute(select(User).where(User.username == customer_world.member_a))
    ).scalar_one()
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, customer_world.branch_a, ids["med_id"], 20)
    # sale-session-ok: both sales in this file must be REFUSED by the branch guard - a
    # customer outside the branch's world, and an unknown customer - and that guard fires
    # before the drawer is consulted, so the file deliberately sells with none open. What
    # is under test here is the refusal, not a sale that has to succeed.
    with pytest.raises(ApiError) as exc:
        await sales_service.create_sale(
            db_session,
            branch_id=customer_world.branch_a,
            lines=[SaleLine(quantity=1, barcode=ids["barcode"])],
            cashier=actor,
            customer_id=uuid.uuid4(),
        )
    assert exc.value.http_status == 422
    assert exc.value.code == ErrorCode.VALIDATION_FAILED
    await db_session.rollback()


async def test_a_debtor_in_another_branch_is_not_in_this_branchs_figures(
    client,
    db_session: AsyncSession,
    customer_world: World,  # type: ignore[no-untyped-def]
) -> None:
    """The money axis, which the detail and list tests above do not cover.

    A customer linked only to branch B owes B 60.00. A member of A must not see them in the debtors
    list, must not have them counted in `outstanding`, and must not reach them by id. The list and
    detail tests prove the ROW is hidden; this proves the FIGURE is, which is the half that decides
    what an owner reads on the receivables screen - a total that counts another branch's debtors is
    wrong in the direction that gets money chased from the wrong people.

    The QA shim links every customer to every active branch, which is why a fixture that never
    linked its customer still saw one and why this axis was never counted: it has to run under the
    real rule, and `customer_world` is built on `strict_branches`.
    """
    from decimal import Decimal

    from pharmaos_api.services import analytics_service

    customer = await new_customer(
        db_session, name="مدين الفرع ب", phone="01000000009", credit_limit=Decimal("500.00")
    )
    db_session.add(customer)
    await db_session.flush()
    db_session.add(CustomerBranch(customer_id=customer.id, branch_id=customer_world.branch_b))
    await db_session.commit()

    # A credit sale in branch B, so the debt is real and belongs to B.
    # A seller who is a member of B: the world has nobody in B, and a skip here would leave the
    # axis unproven while the suite stayed green - the exact trap this test exists to close.
    seller_username = await _user(db_session, "branch_manager", [customer_world.branch_b])
    seller = (
        await db_session.execute(select(User).where(User.username == seller_username))
    ).scalar_one()
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, customer_world.branch_b, ids["med_id"], 20)
    await open_drawer_for_username(db_session, seller_username, customer_world.branch_b)
    await sales_service.create_sale(
        db_session,
        branch_id=customer_world.branch_b,
        lines=[SaleLine(quantity=Decimal(2), barcode=ids["barcode"])],
        cashier=seller,
        payments=[PaymentLine(method="credit", amount=None)],
        customer_id=customer.id,
    )
    await db_session.commit()

    # Branch B's own figure carries the debt.
    today = pharmacy_today()
    theirs = await analytics_service.debt_report(
        db_session, branch_id=customer_world.branch_b, as_of=today, date_from=today, date_to=today
    )
    assert Decimal(str(theirs["totals"]["outstanding"])) > Decimal("0.00"), (
        "the debt was never recorded, so the assertion below would prove nothing"
    )

    # Branch A's figure does not, and the customer is not in its list.
    mine = await analytics_service.debt_report(
        db_session, branch_id=customer_world.branch_a, as_of=today, date_from=today, date_to=today
    )
    assert mine["totals"]["outstanding"] == "0.00"
    assert [row for row in mine["customers"] if row["customer_id"] == str(customer.id)] == []

    headers = await _login(client, customer_world.member_a)
    debtors = await client.get(
        "/api/v1/receivables/debtors",
        params={"branch_id": str(customer_world.branch_a)},
        headers=headers,
    )
    assert debtors.status_code == 200, debtors.text
    body = debtors.json()["data"]
    assert Decimal(str(body["total_outstanding"])) == Decimal("0.00")
    assert str(customer.id) not in {row["customer_id"] for row in body["debtors"]}
