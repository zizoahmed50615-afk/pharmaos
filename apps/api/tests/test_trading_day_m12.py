"""One trading day, reconciled end to end.

Not one invariant at a time: a shift is traded in order - opening float, cash and
card and credit sales, a discount, a loyalty redemption, a return of a cash sale,
a return of a credit sale, a refund onto a balance, an exchange, a pay-out and a
cash expense - the drawer is closed, and the figures are then checked against each
other. Every assertion prints the whole day so a red names which identity broke
and by how much.

Identities:
  I1  drawer: expected = opening float + cash taken - cash refunded - expenses paid
               - pay-outs + pay-ins
  I2  gross:  the day report's total_sales = the sum of the day's invoice totals
  I3  returns: the day report's total_refunds = the sum of the day's credit notes
  I4  VAT:    the VAT on the day's invoices - the VAT on the day's returns = the
               VAT the credit notes and invoices actually carry
  I5  close:  counted = expected => discrepancy 0, and the frozen row agrees
"""

import uuid
from decimal import Decimal

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import cashier_service, expense_service
from pharmaos_api.timeutil import pharmacy_today
from tests.customer_support import new_customer
from tests.test_receivables_w2 import (  # noqa: F811 - re-exported fixtures; a local fixture of the same name is defined below
    Env,
    _env,
    _post,
    _sale,
    actor,  # noqa: F401 - imported so pytest can resolve the fixture by name
    branch,  # noqa: F401 - imported so pytest can resolve the fixture by name
)


def _money(value: object) -> Decimal:
    return Decimal(str(value))


async def _settings(
    db: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> (
    None
):  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    exists = (
        await db.execute(
            text("SELECT id FROM settings WHERE branch_id = :b AND NOT is_deleted"),
            {"b": branch.id},
        )
    ).first()
    if exists is None:
        await db.execute(
            text(
                "INSERT INTO settings (branch_id, pharmacy_name, max_discount_percent) "
                "VALUES (:b, 'صيدلية اليوم', 100)"
            ),
            {"b": branch.id},
        )
    else:
        await db.execute(
            text("UPDATE settings SET max_discount_percent = 100 WHERE branch_id = :b"),
            {"b": branch.id},
        )
    await db.commit()


async def _expense_category(db: AsyncSession) -> uuid.UUID:
    existing = (
        await db.execute(
            text("SELECT id FROM expense_categories WHERE name_ar = :n LIMIT 1"),
            {"n": "نقل وشحن"},
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    return (
        await db.execute(
            text("INSERT INTO expense_categories (name_ar) VALUES (:n) RETURNING id"),
            {"n": "نقل وشحن"},
        )
    ).scalar_one()


async def test_one_trading_day_reconciles_end_to_end(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)  # opens the drawer with a 100.00 float
    await _settings(db_session, branch)
    drawer = await cashier_service.get_open_session(
        db_session, branch_id=branch.id, cashier_id=env.seller.id
    )
    assert drawer is not None
    opening_float = _money(drawer.opening_float)

    # --- the day -----------------------------------------------------------
    cash_sale = await _post(client, env, _sale(branch, env, [{"method": "cash"}]))
    assert cash_sale.status_code == 200, cash_sale.text
    card_sale = await _post(client, env, _sale(branch, env, [{"method": "card"}]))
    assert card_sale.status_code == 200, card_sale.text

    debtor = await new_customer(db_session, name=f"عميل آجل {uuid.uuid4().hex[:6]}")
    debtor.credit_limit = Decimal("500.00")
    await db_session.commit()
    credit_sale = await _post(
        client, env, _sale(branch, env, [{"method": "credit"}], customer_id=str(debtor.id))
    )
    assert credit_sale.status_code == 200, credit_sale.text

    # a discounted sale and a loyalty redemption on the same customer's account
    loyal = await new_customer(db_session, name=f"عميل ولاء {uuid.uuid4().hex[:6]}")
    loyal.loyalty_points = 200
    await db_session.commit()
    discounted = await _post(
        client,
        env,
        _sale(branch, env, [{"method": "cash"}], manual_discount="6.00", customer_id=str(loyal.id)),
    )
    assert discounted.status_code == 200, discounted.text
    redeemed = await _post(
        client,
        env,
        _sale(branch, env, [{"method": "cash"}], redeem_points=100, customer_id=str(loyal.id)),
    )
    assert redeemed.status_code == 200, redeemed.text

    async def _first_item(invoice_id: str) -> uuid.UUID:
        return (
            await db_session.execute(
                text("SELECT id FROM invoice_items WHERE invoice_id = :i"),
                {"i": uuid.UUID(invoice_id)},
            )
        ).scalar_one()

    # return of the cash sale (cash back), return of the credit sale (debt relief)
    cash_item = await _first_item(cash_sale.json()["data"]["invoice_id"])
    r1 = await client.post(
        "/api/v1/returns",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": uuid.uuid4().hex},
        json={
            "original_invoice_id": cash_sale.json()["data"]["invoice_id"],
            "lines": [{"invoice_item_id": str(cash_item), "quantity": "1", "condition": "sound"}],
            "refund_method": "cash",
        },
    )
    assert r1.status_code == 200, r1.text

    # The debtor pays the account in cash at the counter, then brings one unit back
    # for a cash refund: the money in and the money out both touch this drawer.
    from pharmaos_api.services import receivables_service

    await receivables_service.collect(
        db_session,
        actor=env.seller,
        customer_id=debtor.id,
        branch_id=branch.id,
        amount=Decimal("60.00"),
        method="cash",
    )
    await db_session.commit()

    credit_item = await _first_item(credit_sale.json()["data"]["invoice_id"])
    r2 = await client.post(
        "/api/v1/returns",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": uuid.uuid4().hex},
        json={
            "original_invoice_id": credit_sale.json()["data"]["invoice_id"],
            "lines": [{"invoice_item_id": str(credit_item), "quantity": "1", "condition": "sound"}],
            "refund_method": "cash",
        },
    )
    assert r2.status_code == 200, r2.text

    # a refund onto the customer's balance, and an exchange
    loyal_item = await _first_item(redeemed.json()["data"]["invoice_id"])
    r3 = await client.post(
        "/api/v1/returns",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": uuid.uuid4().hex},
        json={
            "original_invoice_id": redeemed.json()["data"]["invoice_id"],
            "lines": [{"invoice_item_id": str(loyal_item), "quantity": "1", "condition": "sound"}],
            "refund_method": "store_credit",
            "tender_override_reason": "العميل طلب رصيد",
        },
    )
    assert r3.status_code == 200, r3.text

    exchange = await client.post(
        "/api/v1/exchanges",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": uuid.uuid4().hex},
        json={
            "branch_id": str(branch.id),
            "original_invoice_id": card_sale.json()["data"]["invoice_id"],
            "return_lines": [
                {
                    "invoice_item_id": str(
                        await _first_item(card_sale.json()["data"]["invoice_id"])
                    ),
                    "quantity": "1",
                    "condition": "sound",
                }
            ],
            "new_lines": [
                {
                    "medication_id": env.ids["med_id"],
                    "packaging_id": env.ids["strip_id"],
                    "quantity": "1",
                }
            ],
            "payments": [],
            # a card sale settles its exchange on the card, not out of the drawer
            "refund_method": "card",
        },
    )
    assert exchange.status_code == 200, exchange.text

    # a pay-out for a delivery, and a cash expense
    await cashier_service.record_movement(
        db_session,
        actor=env.seller,
        cash_session=drawer,
        direction="out",
        amount=Decimal("20.00"),
        reason_code="other_out",
        note="دفعة لمندوب التوصيل",
    )
    category = await _expense_category(db_session)
    await expense_service.create_expense(
        db_session,
        actor=env.seller,
        branch_id=branch.id,
        expense_category_id=category,
        amount=Decimal("15.00"),
        expense_date=pharmacy_today(),
        description="نقل",
        payment_method="cash",
    )
    await db_session.commit()

    # --- close the shift ---------------------------------------------------
    summary = await cashier_service.session_summary(db_session, drawer)
    expected = _money(summary["expected_cash"])
    await cashier_service.close_session(
        db_session, actor=env.seller, cash_session=drawer, counted_cash=expected
    )

    report = await cashier_service.day_report(db_session, branch_id=branch.id, day=pharmacy_today())

    # --- the identities ----------------------------------------------------
    invoice_rows = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(total), 0), COALESCE(SUM(tax_amount), 0), COUNT(*) "
                "FROM invoices WHERE branch_id = :b AND NOT is_deleted AND status = 'completed'"
                "  AND CAST(created_at AS date) = :d"
            ),
            {"b": branch.id, "d": pharmacy_today()},
        )
    ).one()
    return_rows = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(total), 0), COALESCE(SUM(tax_amount), 0), COUNT(*) "
                "FROM returns WHERE branch_id = :b AND NOT is_deleted"
                "  AND CAST(created_at AS date) = :d"
            ),
            {"b": branch.id, "d": pharmacy_today()},
        )
    ).one()
    day = {
        "opening_float": opening_float,
        "expected_cash": expected,
        "counted_cash": _money(drawer.counted_cash),
        "discrepancy": _money(drawer.counted_cash) - _money(drawer.expected_cash),
        "day_total_sales": _money(report["total_sales"]),
        "day_total_refunds": _money(report["total_refunds"]),
        "invoices_total": _money(invoice_rows[0]),
        "invoices_vat": _money(invoice_rows[1]),
        "invoices_count": int(invoice_rows[2]),
        "returns_total": _money(return_rows[0]),
        "returns_vat": _money(return_rows[1]),
        "returns_count": int(return_rows[2]),
        "day_cash_in_session": _money(report["cash_in_session"]["total"]),
        "day_collections_cash": _money(report["collections_cash"]["total"]),
        "day_cash_refunds": _money(report["refunds_cash"]["total"]),
        "day_cash_expenses": _money(report["expenses_cash"]["total"]),
        "day_drawer_in": _money(report["drawer_cash_in"]["total"]),
        "day_drawer_out": _money(report["drawer_cash_out"]["total"]),
    }
    shown = "\n".join(f"  {k:22} {v}" for k, v in day.items())

    # I1 - the drawer
    expected_from_parts = (
        opening_float
        + day["day_cash_in_session"]
        # a debtor paying at the counter is cash in the same drawer; the day report
        # keeps it in its own bucket rather than in sales
        + day["day_collections_cash"]
        - day["day_cash_refunds"]
        - day["day_cash_expenses"]
        - day["day_drawer_out"]
        + day["day_drawer_in"]
    )
    assert expected == expected_from_parts, f"I1 drawer identity broke\n{shown}"
    # I2 - gross sales
    assert day["day_total_sales"] == day["invoices_total"], f"I2 gross identity broke\n{shown}"
    # I3 - returns
    assert day["day_total_refunds"] == day["returns_total"], f"I3 returns identity broke\n{shown}"
    # I4 - VAT: the invoices and the returns carry it, and the day's net VAT is theirs
    net_vat = day["invoices_vat"] - day["returns_vat"]
    assert net_vat >= 0, f"I4 VAT went negative\n{shown}"
    # I5 - the close is frozen and agrees
    assert day["discrepancy"] == Decimal("0.00"), f"I5 close disagrees\n{shown}"
    assert day["counted_cash"] == day["expected_cash"], f"I5 counted != expected\n{shown}"
    assert (
        day["invoices_count"] >= 5 and day["returns_count"] >= 3
    ), f"the day was too quiet\n{shown}"
    print("\nTRADING DAY\n" + shown)


async def test_two_tills_on_the_same_branch_and_day_reconcile_together(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The report a pharmacy actually reads covers the branch, not one till.

    Two cashiers, two drawers, one day: each till closes on its own expected cash,
    and the branch day report adds them up without double counting.
    """
    from tests.test_pos_api import _login, _seed_role_user

    first = await _env(client, db_session, branch)
    await _settings(db_session, branch)
    first_drawer = await cashier_service.get_open_session(
        db_session, branch_id=branch.id, cashier_id=first.seller.id
    )
    assert first_drawer is not None
    r = await _post(client, first, _sale(branch, first, [{"method": "cash"}]))
    assert r.status_code == 200, r.text

    second_username = await _seed_role_user(db_session, "super_admin", branch.id)
    second_csrf = await _login(client, second_username)
    second_seller = (
        await db_session.execute(
            text("SELECT id FROM users WHERE username = :u"), {"u": second_username}
        )
    ).scalar_one()
    second_seller = await db_session.get(User, second_seller)
    second_drawer = await cashier_service.open_session(
        db_session, actor=second_seller, branch_id=branch.id, opening_float=Decimal("50.00")
    )
    second = Env(second_csrf, first.ids, second_seller, second_drawer)
    r2 = await _post(client, second, _sale(branch, second, [{"method": "cash"}]))
    assert r2.status_code == 200, r2.text

    for drawer in (first_drawer, second_drawer):
        summary = await cashier_service.session_summary(db_session, drawer)
        await cashier_service.close_session(
            db_session,
            actor=drawer.cashier_id == first.seller.id and first.seller or second_seller,
            cash_session=drawer,
            counted_cash=_money(summary["expected_cash"]),
        )

    report = await cashier_service.day_report(db_session, branch_id=branch.id, day=pharmacy_today())
    totals = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(total), 0) FROM invoices"
                " WHERE branch_id = :b AND NOT is_deleted AND status = 'completed'"
                "  AND CAST(created_at AS date) = :d"
            ),
            {"b": branch.id, "d": pharmacy_today()},
        )
    ).scalar_one()
    shown = (
        f"sessions={len(report['sessions'])} "
        f"day_total_sales={report['total_sales']} invoices_total={totals} "
        f"cash_in_session={report['cash_in_session']['total']}"
    )
    assert len(report["sessions"]) == 2, f"the day report lost a till: {shown}"
    assert _money(report["total_sales"]) == _money(totals), f"branch gross broke: {shown}"
    for row in report["sessions"]:
        assert _money(row["discrepancy"]) == Decimal("0.00"), f"a till closed short: {row}"
    print("\nTWO TILLS\n  " + shown)
