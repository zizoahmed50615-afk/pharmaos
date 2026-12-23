"""The spec's own mixed-payment example, in the methods Egypt actually uses.

    A 1,000 invoice paid 300 cash + 400 card + 100 e-wallet + 200 credit,
    each part a payment movement of its own, the arithmetic balanced, and the
    mixed total counted once.

That is the shape this file holds, end to end: the sale path, the money ledger,
the invoice's one-word summary, the receipt, the day report and the sales report.
It also holds the two new methods everywhere money moves afterwards - a debt
collected by wallet, a refund leaving by wallet - because a method that can only
be taken at the till is half a method.

The anti-double-count assertion is the important one: the day report's method
buckets must sum to total_sales, and the sales report's buckets to gross_sales.
A split sale that is counted once per tender and once again as a sale would pass
a per-bucket check and fail this one.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import (
    cashier_service,
    receipt_service,
    receivables_service,
    reporting_service,
    return_service,
    sales_service,
)
from pharmaos_api.services.sales_service import PaymentLine, SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.customer_support import new_customer
from tests.drawer_support import open_drawer_for_username
from tests.test_pos_api import _seed_role_user
from tests.test_reports_m1 import _make_med

#: 1,000.00: 300 cash + 400 card + 100 wallet + 200 credit, the spec's example.
SPEC_TENDER = [
    PaymentLine(method="cash", amount=Decimal("300.00")),
    PaymentLine(method="card", amount=Decimal("400.00")),
    PaymentLine(method="wallet", amount=Decimal("100.00")),
    PaymentLine(method="credit", amount=Decimal("200.00")),
]


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def seller(db_session: AsyncSession, branch: Branch) -> User:
    username = await _seed_role_user(db_session, "super_admin", branch.id)
    await open_drawer_for_username(db_session, username, branch.id)
    return (await db_session.execute(select(User).where(User.username == username))).scalar_one()


async def _four_way_sale(
    db_session: AsyncSession, branch: Branch, seller: User, customer_id: uuid.UUID
) -> uuid.UUID:
    """Ten strips at 100.00 = 1,000.00, paid the four ways the spec names."""
    barcode = await _make_med(db_session, branch.id, price=Decimal("100.00"))
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(10), barcode=barcode)],
        cashier=seller,
        customer_id=customer_id,
        payments=SPEC_TENDER,
    )
    await db_session.commit()
    return invoice.id


async def test_a_four_way_sale_books_four_movements_and_counts_the_total_once(
    db_session: AsyncSession, branch: Branch, seller: User
) -> None:
    customer = await new_customer(
        db_session, name="عميل الأربع طرق", credit_limit=Decimal("900.00")
    )
    await db_session.commit()
    invoice_id = await _four_way_sale(db_session, branch, seller, customer.id)

    invoice = (
        await db_session.execute(
            text("SELECT total, payment_method FROM invoices WHERE id = :i").bindparams(
                i=invoice_id
            )
        )
    ).one()
    assert Decimal(str(invoice[0])) == Decimal("1000.00")
    assert invoice[1] == "mixed", "four tenders is not any one method"

    rows = (
        await db_session.execute(
            text(
                "SELECT method, amount FROM payments WHERE invoice_id = :i "
                "AND NOT is_deleted ORDER BY method"
            ).bindparams(i=invoice_id)
        )
    ).all()
    assert {r[0]: Decimal(str(r[1])) for r in rows} == {
        "cash": Decimal("300.00"),
        "card": Decimal("400.00"),
        "wallet": Decimal("100.00"),
        "credit": Decimal("200.00"),
    }, f"the four tenders are not four movements of their own: {rows}"
    assert sum(Decimal(str(r[1])) for r in rows) == Decimal("1000.00")

    # The credit part is debt on the customer's account, and the other three are money.
    assert await receivables_service.balance(db_session, customer.id) == Decimal("200.00")

    day = await cashier_service.day_report(db_session, branch_id=branch.id, day=pharmacy_today())
    assert Decimal(str(day["cash_in_session"]["total"])) == Decimal("300.00")
    assert Decimal(str(day["card_in_session"]["total"])) == Decimal("400.00")
    assert Decimal(str(day["wallet_in_session"]["total"])) == Decimal("100.00")
    assert Decimal(str(day["credit_sales"]["total"])) == Decimal("200.00")
    assert Decimal(str(day["total_sales"])) == Decimal("1000.00"), (
        "the day's total is not the invoice: the mixed sale was counted twice or a "
        "tender was dropped"
    )
    # The day report's own contract: for a split sale its count is TENDERS, not
    # invoices ("for mixed, n counts payment lines" - cashier_service.day_report).
    # The invoice count is the sales report's, below, and it is 1.
    assert day["invoice_count"] == 4
    # The buckets add up to the day. This is the anti-double-count assertion.
    buckets = (
        Decimal(str(day["cash_in_session"]["total"]))
        + Decimal(str(day["cash_outside_sessions"]["total"]))
        + Decimal(str(day["card_in_session"]["total"]))
        + Decimal(str(day["card_outside_sessions"]["total"]))
        + Decimal(str(day["wallet_in_session"]["total"]))
        + Decimal(str(day["wallet_outside_sessions"]["total"]))
        + Decimal(str(day["bank_transfer_in_session"]["total"]))
        + Decimal(str(day["bank_transfer_outside_sessions"]["total"]))
        + Decimal(str(day["credit_sales"]["total"]))
        + Decimal(str(day["store_credit_sales"]["total"]))
        + Decimal(str(day["exchange_sales"]["total"]))
    )
    assert buckets == Decimal(str(day["total_sales"]))

    report = await reporting_service.sales_report(
        db_session, branch_id=branch.id, date_from=pharmacy_today(), date_to=pharmacy_today()
    )
    by_method = {r["method"]: Decimal(str(r["total"])) for r in report["by_payment_method"]}
    # The report gives every method in TENDER_METHODS a row of its own, zero when the period used
    # none of it, so the page's shape does not move with the data. This assertion used to pin the
    # exact dict, which made it a statement about which tender methods EXIST rather than about
    # splitting one sale: the money lane added bank_transfer, store_credit and exchange, and a test
    # whose subject is this invoice's four tenders went red for it. The four are still asserted to
    # the piastre, and every other method is asserted to be zero, so a dropped tender or one
    # bucketed under the wrong method still fails here.
    assert {k: v for k, v in by_method.items() if v} == {
        "cash": Decimal("300.00"),
        "card": Decimal("400.00"),
        "wallet": Decimal("100.00"),
        "credit": Decimal("200.00"),
    }, f"the sales report does not split the four tenders: {by_method}"
    used = {"cash", "card", "wallet", "credit"}
    assert all(by_method[m] == 0 for m in by_method if m not in used), (
        f"a tender this sale did not use carries a total: {by_method}"
    )
    assert sum(by_method.values()) == Decimal(str(report["summary"]["gross_sales"]))
    assert report["summary"]["invoice_count"] == 1, "one sale, four tenders"
    assert report["mixed_invoice_count"] == 1


async def test_the_receipt_lists_the_wallet_line_in_arabic(
    db_session: AsyncSession, branch: Branch, seller: User
) -> None:
    customer = await new_customer(db_session, name="عميل الإيصال", credit_limit=Decimal("900.00"))
    await db_session.commit()
    invoice_id = await _four_way_sale(db_session, branch, seller, customer.id)

    receipt = await receipt_service.load_invoice_receipt(db_session, invoice_id=invoice_id)
    assert [(line.method, line.display) for line in receipt.payment_lines] == [
        ("cash", "نقدي"),
        ("card", "بطاقة"),
        ("wallet", "محفظة إلكترونية"),
        ("credit", "آجل"),
    ] or sorted((line.method, line.display) for line in receipt.payment_lines) == sorted(
        [
            ("cash", "نقدي"),
            ("card", "بطاقة"),
            ("wallet", "محفظة إلكترونية"),
            ("credit", "آجل"),
        ]
    ), [
        (line.method, line.display) for line in receipt.payment_lines
    ]


async def test_a_debt_can_be_collected_by_wallet_and_lands_in_its_own_bucket(
    db_session: AsyncSession, branch: Branch, seller: User
) -> None:
    customer = await new_customer(db_session, name="عميل المحفظة", credit_limit=Decimal("900.00"))
    await db_session.commit()
    await _four_way_sale(db_session, branch, seller, customer.id)

    result = await receivables_service.collect(
        db_session,
        actor=seller,
        customer_id=customer.id,
        branch_id=branch.id,
        amount=Decimal("200.00"),
        method="wallet",
    )
    await db_session.commit()
    assert result["method"] == "wallet"
    assert await receivables_service.balance(db_session, customer.id) == Decimal("0.00")

    day = await cashier_service.day_report(db_session, branch_id=branch.id, day=pharmacy_today())
    assert Decimal(str(day["collections_wallet"]["total"])) == Decimal("200.00")
    assert Decimal(str(day["collections_cash"]["total"])) == Decimal("0.00")


async def test_a_wallet_sale_can_be_refunded_to_the_wallet(
    db_session: AsyncSession, branch: Branch, seller: User
) -> None:
    barcode = await _make_med(db_session, branch.id, price=Decimal("100.00"))
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=seller,
        payments=[PaymentLine(method="wallet")],
    )
    await db_session.commit()
    item_id = (
        await db_session.execute(
            text("SELECT id FROM invoice_items WHERE invoice_id = :i").bindparams(i=invoice.id)
        )
    ).scalar_one()

    credit_note = await return_service.create_return(
        db_session,
        actor=seller,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item_id, quantity=Decimal(1), condition="sound"
            )
        ],
        refund_method="wallet",
    )
    await db_session.commit()
    assert credit_note.refund_method == "wallet", (
        "a wallet sale was refused a wallet refund, so the money came back by a route "
        "the customer never used"
    )
    day = await cashier_service.day_report(db_session, branch_id=branch.id, day=pharmacy_today())
    assert Decimal(str(day["refunds_wallet"]["total"])) == Decimal("100.00")


async def test_an_unknown_method_is_refused_by_the_database_not_only_by_python(
    db_session: AsyncSession, branch: Branch, seller: User
) -> None:
    """The list is closed in the schema, which is what makes a new method a migration."""
    barcode = await _make_med(db_session, branch.id)
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=seller,
    )
    await db_session.commit()
    with pytest.raises(Exception) as refused:
        await db_session.execute(
            text(
                "INSERT INTO payments (branch_id, invoice_id, amount, method) "
                "VALUES (:b, :i, 1.00, 'crypto')"
            ).bindparams(b=branch.id, i=invoice.id)
        )
        await db_session.commit()
    assert "chk_payment_method" in str(refused.value)
    await db_session.rollback()


async def test_the_http_sale_route_accepts_a_wallet_line(
    client, db_session: AsyncSession, branch: Branch
) -> None:
    """The HTTP boundary, not just the service.

    This is the layer that was missed: the service accepted `wallet` while the request
    model's pattern still said cash|card|credit|store_credit, so the counter would have
    been answered 422 for a tender the ledger can already hold. A service-level test
    cannot see that, which is why this one posts the sale.
    """
    import uuid as _uuid

    from tests.customer_support import new_customer as _new_customer
    from tests.drawer_support import open_drawer_for_username as _open
    from tests.test_pos_api import _login, _make_pos_med

    username = await _seed_role_user(db_session, "super_admin", branch.id)
    csrf = await _login(client, username)
    await _open(db_session, username, branch.id)
    ids = await _make_pos_med(db_session)
    customer = await _new_customer(db_session, name="عميل الواجهة", credit_limit=Decimal("500.00"))
    # A product is not stock: the sale needs a batch in this branch (E-STK-009).
    import datetime as _dt

    from pharmaos_api.services import inventory_service as _inv
    from pharmaos_api.timeutil import pharmacy_today as _today

    seller_user = (
        await db_session.execute(select(User).where(User.username == username))
    ).scalar_one()
    await _inv.receive_stock(
        db_session,
        actor=seller_user,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"W-{uuid.uuid4().hex[:6]}",
        expiry_date=_today() + _dt.timedelta(days=365),
        quantity=Decimal(200),
        purchase_price=Decimal("2.00"),
    )
    await db_session.commit()

    r = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"wallet-{_uuid.uuid4().hex}"},
        json={
            "branch_id": str(branch.id),
            "customer_id": str(customer.id),
            "lines": [
                {
                    "medication_id": ids["med_id"],
                    "packaging_id": ids["strip_id"],
                    "quantity": "2",
                }
            ],
            "payments": [
                {"method": "cash", "amount": "10.00"},
                {"method": "card", "amount": "10.00"},
                {"method": "wallet", "amount": "5.00"},
                {"method": "credit"},
            ],
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["payment_method"] == "mixed"
    assert {p["method"]: p["amount"] for p in data["payments"]} == {
        "cash": "10.00",
        "card": "10.00",
        "wallet": "5.00",
        "credit": "35.00",
    }
