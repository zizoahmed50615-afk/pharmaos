"""Every figure equals the operations its drill lists.

The specification's centrepiece is that a number can be opened into what composed it. A
drill that opens a DIFFERENT set from the one the figure counted is worse than no drill: it
looks like proof. So each test here takes a figure from a report, asks the drill endpoint
for its rows, and asserts the two totals are the same number - and that the rows are the
ones expected, not an empty page that "matches" zero.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    Invoice,
    Medication,
    MedicationBarcode,
    MedicationBatch,
    MedicationPackaging,
    User,
)
from pharmaos_api.services import analytics_service, sales_service
from pharmaos_api.services.analytics_service import _q2
from pharmaos_api.services.sales_service import PaymentLine, SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.customer_support import new_customer


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, actor: User, branch: Branch) -> None:
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, actor, branch.id)


async def _make_med(db_session: AsyncSession, branch_id: uuid.UUID) -> str:
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('شريط') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(
        trade_name=f"AnaMed {uuid.uuid4().hex[:6]}", trade_name_ar="دواء التحليل", is_medicine=True
    )
    db_session.add(med)
    await db_session.flush()
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=unit_id,
        name_ar="شريط",
        qty_in_parent=Decimal(10),
        selling_price=Decimal("30.00"),
        is_default_sale=True,
    )
    db_session.add(strip)
    await db_session.flush()
    barcode = f"624{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=strip.id, barcode=barcode))
    db_session.add(
        MedicationBatch(
            branch_id=branch_id,
            medication_id=med.id,
            batch_number=f"ANA-{uuid.uuid4().hex[:8]}",
            expiry_date=pharmacy_today() + dt.timedelta(days=365),
            quantity=Decimal(1000),
            purchase_price=Decimal("2.00"),
        )
    )
    await db_session.commit()
    return barcode


async def _sale(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    barcode: str,
    *,
    strips: int = 1,
    payments: list[PaymentLine] | None = None,
    customer_id: uuid.UUID | None = None,
) -> Invoice:
    return await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(strips), barcode=barcode)],
        cashier=actor,
        payments=payments,
        customer_id=customer_id,
    )


async def test_the_executive_gross_equals_the_totals_its_drill_lists(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """Two cash sales and one split sale; the figure and the drill must be the same money."""
    barcode = await _make_med(db_session, branch.id)
    await _sale(db_session, actor, branch, barcode, strips=2)  # 60.00 cash
    await _sale(db_session, actor, branch, barcode, strips=1)  # 30.00 cash
    await _sale(
        db_session,
        actor,
        branch,
        barcode,
        strips=1,
        payments=[
            PaymentLine(method="cash", amount=Decimal("10.00")),
            PaymentLine(method="card", amount=Decimal("20.00")),
        ],
    )  # 30.00 split
    await db_session.commit()

    today = pharmacy_today()
    summary = await analytics_service.executive_summary(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    figures = summary["figures"]
    assert isinstance(figures, dict)
    gross = figures["gross_sales"]["value"]
    drill_params = figures["gross_sales"]["drill"]["params"]

    drill = await analytics_service.invoice_operations(
        db_session,
        analytics_service.InvoiceFilters(
            branch_id=uuid.UUID(str(drill_params["branch_id"])),
            date_from=today,
            date_to=today,
        ),
    )
    assert drill["totals"]["gross_sales"] == gross == "120.00"
    assert drill["totals"]["invoice_count"] == figures["invoice_count"]["value"] == 3
    # The rows are real rows, not an empty page that matches a zero.
    assert len(drill["operations"]) == 3

    # The tender mix reads the lines: the split sale is 10 cash + 20 card, never "mixed".
    mix = {row["method"]: row["total"] for row in summary["tender_mix"]}
    # 60 + 30 cash, plus the split sale's 10.
    assert mix["cash"] == "100.00" and mix["card"] == "20.00"
    assert "mixed" not in mix


async def test_a_drill_page_smaller_than_the_set_still_reports_the_sets_totals(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The defect this file exists for, measured on a page SMALLER than the set.

    Every other test here drills a set that fits on one page, so a drill that summed the
    page would return the same number as one that summed the filtered set, and pass. This
    one asks for one row out of three: the totals must still be the set's.
    """
    barcode = await _make_med(db_session, branch.id)
    await _sale(db_session, actor, branch, barcode, strips=2)  # 60.00
    await _sale(db_session, actor, branch, barcode, strips=1)  # 30.00
    await _sale(db_session, actor, branch, barcode, strips=1)  # 30.00
    await db_session.commit()

    today = pharmacy_today()
    summary = await analytics_service.executive_summary(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    figures = summary["figures"]
    assert isinstance(figures, dict)

    drill = await analytics_service.invoice_operations(
        db_session,
        analytics_service.InvoiceFilters(branch_id=branch.id, date_from=today, date_to=today),
        limit=1,
    )
    assert len(drill["operations"]) == 1, "the page must carry one row, not the whole set"
    assert (
        drill["totals"]["invoice_count"] == 3
    ), "totals.invoice_count must count the filtered set (3), not the page (1)"
    assert (
        drill["totals"]["gross_sales"] == "120.00"
    ), "totals.gross_sales must sum the filtered set (120.00), not the one-row page"
    assert drill["totals"]["gross_sales"] == figures["gross_sales"]["value"]
    assert drill["pagination"]["total"] == 3


async def test_an_employees_figure_equals_the_invoices_their_drill_lists(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    barcode = await _make_med(db_session, branch.id)
    await _sale(db_session, actor, branch, barcode, strips=2)
    await db_session.commit()

    today = pharmacy_today()
    report = await analytics_service.employee_performance(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    rows = [r for r in report["employees"] if r["employee_id"] == str(actor.id)]
    assert rows, "the employee who sold is missing from their own report"
    row = rows[0]
    assert row["gross_sales"] == "60.00"

    drill = await analytics_service.invoice_operations(
        db_session,
        analytics_service.InvoiceFilters(
            branch_id=branch.id, date_from=today, date_to=today, employee_id=actor.id
        ),
    )
    assert drill["totals"]["gross_sales"] == row["gross_sales"]
    assert drill["totals"]["invoice_count"] == row["invoice_count"] == 1


async def test_the_returns_figure_equals_the_credit_notes_its_drill_lists(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    from pharmaos_api.models import InvoiceItem
    from pharmaos_api.services import return_service

    barcode = await _make_med(db_session, branch.id)
    invoice = await _sale(db_session, actor, branch, barcode, strips=3)
    item = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)))
        .scalars()
        .first()
    )
    assert item is not None
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal(1), condition="sound"
            )
        ],
        refund_method="cash",
    )
    await db_session.commit()

    today = pharmacy_today()
    report = await analytics_service.returns_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    figures = report["figures"]
    assert isinstance(figures, dict)
    assert figures["return_value"]["value"] == "30.00"

    drill = await analytics_service.return_operations(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    assert drill["totals"]["return_value"] == figures["return_value"]["value"]
    assert drill["totals"]["return_count"] == figures["return_count"]["value"] == 1
    assert len(drill["operations"]) == 1
    assert drill["operations"][0]["invoice_id"] == str(invoice.id)


async def test_the_debt_figure_equals_the_customer_balances_it_reports(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A 60.00 credit sale and a 20.00 collection: 40.00 outstanding, one partial debtor."""
    barcode = await _make_med(db_session, branch.id)
    customer = await new_customer(
        db_session, name=f"عميل {uuid.uuid4().hex[:6]}", credit_limit=Decimal("500.00")
    )
    await db_session.execute(
        text(
            "INSERT INTO customer_branches (customer_id, branch_id) VALUES (:c, :b) "
            "ON CONFLICT DO NOTHING"
        ).bindparams(c=customer.id, b=branch.id)
    )
    await db_session.commit()
    await _sale(
        db_session,
        actor,
        branch,
        barcode,
        strips=2,
        payments=[PaymentLine(method="credit", amount=None)],
        customer_id=customer.id,
    )
    await db_session.execute(
        text(
            "INSERT INTO customer_ledger_entries "
            "(branch_id, customer_id, entry_type, business_day, amount, method, created_by) "
            "VALUES (:b, :c, 'collection', :d, -20.00, 'cash', :u)"
        ).bindparams(b=branch.id, c=customer.id, d=pharmacy_today(), u=actor.id)
    )
    await db_session.commit()

    today = pharmacy_today()
    report = await analytics_service.debt_report(
        db_session, branch_id=branch.id, as_of=today, date_from=today, date_to=today
    )
    totals = report["totals"]
    assert isinstance(totals, dict)
    assert totals["outstanding"] == "40.00"
    assert totals["collections_total"] == "20.00"
    customers = report["customers"]
    assert isinstance(customers, list) and len(customers) == 1
    assert customers[0]["outstanding"] == "40.00"
    assert customers[0]["status"] == "partial"
    assert customers[0]["buckets"]["0_30"] == "40.00"

    # The collection figure opens into the ledger entries behind it.
    ledger = await analytics_service.ledger_operations(
        db_session,
        branch_id=branch.id,
        date_from=today,
        date_to=today,
        entry_type="collection",
    )
    assert ledger["totals"]["amount_total"] == "-20.00"
    assert ledger["totals"]["entry_count"] == 1


async def test_the_invoice_detail_shows_the_tenders_the_lines_and_the_returns(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    from pharmaos_api.models import InvoiceItem
    from pharmaos_api.services import return_service

    barcode = await _make_med(db_session, branch.id)
    invoice = await _sale(
        db_session,
        actor,
        branch,
        barcode,
        strips=2,
        payments=[
            PaymentLine(method="cash", amount=Decimal("30.00")),
            PaymentLine(method="card", amount=Decimal("30.00")),
        ],
    )
    item = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)))
        .scalars()
        .first()
    )
    assert item is not None
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal(1), condition="sound"
            )
        ],
        refund_method="cash",
    )
    await db_session.commit()

    detail = await analytics_service.invoice_detail(db_session, invoice_id=invoice.id)
    assert detail["total"] == "60.00"
    assert {t["method"] for t in detail["tenders"]} == {"cash", "card"}
    assert len(detail["lines"]) == 1
    assert len(detail["returns"]) == 1
    assert detail["returns"][0]["total"] == "30.00"


async def test_every_executive_figure_opens_to_its_own_number(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The general form of the three tests above: walk the figures, follow each drill, compare.

    The three earlier tests each pin one figure. This one does not name a figure: it takes
    whatever the executive states, resolves the drill the API emitted for it, and asserts the
    drill's total is the figure. A figure whose descriptor points at the wrong set fails here
    without anyone remembering to add a test for it - which is how `collections_total`
    (opened the whole ledger), `net_sales` (opened gross) and `outstanding_debt` (opened a
    window sum, and 422'd for a missing date) survived.
    """
    from tests.customer_support import new_customer

    barcode = await _make_med(db_session, branch.id)
    customer = await new_customer(
        db_session, name=f"عميل {uuid.uuid4().hex[:6]}", credit_limit=Decimal("500.00")
    )
    await db_session.execute(
        text(
            "INSERT INTO customer_branches (customer_id, branch_id) VALUES (:c, :b) "
            "ON CONFLICT DO NOTHING"
        ).bindparams(c=customer.id, b=branch.id)
    )
    await db_session.commit()
    await _sale(db_session, actor, branch, barcode, strips=2)  # 60.00 cash
    await _sale(
        db_session,
        actor,
        branch,
        barcode,
        strips=1,
        payments=[PaymentLine(method="credit", amount=None)],
        customer_id=customer.id,
    )  # 30.00 on account
    await db_session.execute(
        text(
            "INSERT INTO customer_ledger_entries "
            "(branch_id, customer_id, entry_type, business_day, amount, method, created_by) "
            "VALUES (:b, :c, 'collection', :d, -10.00, 'cash', :u)"
        ).bindparams(b=branch.id, c=customer.id, d=pharmacy_today(), u=actor.id)
    )
    await db_session.commit()

    today = pharmacy_today()
    summary = await analytics_service.executive_summary(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    figures = summary["figures"]
    assert isinstance(figures, dict)

    async def _open(drill: dict) -> dict:
        params = drill["params"]
        kind = drill["kind"]
        if kind == "invoice":
            return await analytics_service.invoice_operations(
                db_session,
                analytics_service.InvoiceFilters(
                    branch_id=uuid.UUID(params["branch_id"]),
                    date_from=today,
                    date_to=today,
                ),
            )
        if kind == "return":
            return await analytics_service.return_operations(
                db_session, branch_id=branch.id, date_from=today, date_to=today
            )
        return await analytics_service.ledger_operations(
            db_session,
            branch_id=branch.id,
            date_from=today,
            date_to=today,
            entry_type=params.get("entry_type"),
            balance=params.get("balance") == "true",
        )

    def _expected(key: str, totals: dict) -> object:
        return {
            "gross_sales": totals.get("gross_sales"),
            "invoice_count": totals.get("invoice_count"),
            "average_invoice": (
                str(_q2(Decimal(totals["gross_sales"]) / totals["invoice_count"]))
                if totals.get("invoice_count")
                else "0.00"
            ),
            "discount_total": totals.get("discount_total"),
            "net_sales": totals.get("net_sales"),
            "refunds_total": totals.get("return_value"),
            "refund_count": totals.get("return_count"),
            "collections_total": totals.get("collected_total"),
            "outstanding_debt": totals.get("amount_total"),
            "debtor_count": totals.get("entry_count"),
        }[key]

    checked = 0
    for key, figure in figures.items():
        assert isinstance(figure, dict)
        # A descriptor that omits a required parameter is a 422 on the screen, not a drill.
        assert {"branch_id", "date_from", "date_to"} <= set(
            figure["drill"]["params"]
        ), f"{key}: the drill cannot even be called - {figure['drill']['params']}"
        opened = await _open(figure["drill"])
        totals = opened["totals"]
        if key == "collections_total":
            assert {r["entry_type"] for r in opened["operations"]} == {
                "collection"
            }, "a collections figure opened a list that is not collections"
        if key in ("outstanding_debt", "debtor_count"):
            assert {r["entry_type"] for r in opened["operations"]} == {
                "balance"
            }, "a balance opened a list of movements"
        expected = _expected(key, totals)
        assert str(figure["value"]) == str(expected), (
            f"{key}: the figure says {figure['value']}, its drill says {expected} "
            f"({figure['drill']['endpoint']}?{figure['drill']['params']})"
        )
        checked += 1
    assert checked == len(figures) >= 10, "the walk must cover every figure the executive states"


async def test_the_balance_drill_over_http_returns_one_row_per_debtor(
    client, db_session: AsyncSession, actor: User, branch: Branch
) -> None:  # type: ignore[no-untyped-def]
    """The balance mode, exercised through the route rather than through the service.

    A service test proves the SQL; it does not prove the route passes `balance` through, that the
    response model carries the two totals, or that the query parameters a panel actually sends are
    accepted. This is the same drill the executive's outstanding-debt figure opens, so a 422 or a
    silently ignored flag here would break the figure's own proof.
    """
    from tests.test_alerts_m6 import _login, _seed_role_user

    barcode = await _make_med(db_session, branch.id)
    customer = await new_customer(
        db_session, name=f"عميل {uuid.uuid4().hex[:6]}", credit_limit=Decimal("500.00")
    )
    await db_session.execute(
        text(
            "INSERT INTO customer_branches (customer_id, branch_id) VALUES (:c, :b) "
            "ON CONFLICT DO NOTHING"
        ).bindparams(c=customer.id, b=branch.id)
    )
    await db_session.commit()
    await _sale(
        db_session,
        actor,
        branch,
        barcode,
        strips=2,
        payments=[PaymentLine(method="credit", amount=None)],
        customer_id=customer.id,
    )
    await db_session.execute(
        text(
            "INSERT INTO customer_ledger_entries "
            "(branch_id, customer_id, entry_type, business_day, amount, method, created_by) "
            "VALUES (:b, :c, 'collection', :d, -20.00, 'cash', :u)"
        ).bindparams(b=branch.id, c=customer.id, d=pharmacy_today(), u=actor.id)
    )
    await db_session.commit()

    csrf = await _login(client, await _seed_role_user(db_session, "super_admin", branch.id))
    today = pharmacy_today()
    response = await client.get(
        "/api/v1/reports/analytics/operations/ledger",
        params={
            "branch_id": str(branch.id),
            "date_from": str(today),
            "date_to": str(today),
            "balance": "true",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["totals"]["amount_total"] == "40.00"
    assert data["totals"]["entry_count"] == 1
    assert [row["customer_id"] for row in data["operations"]] == [str(customer.id)]


async def test_the_invoice_detail_withholds_cost_from_a_caller_who_may_not_see_it(
    client, db_session: AsyncSession, actor: User, branch: Branch
) -> None:  # type: ignore[no-untyped-def]
    """`unit_cost` is the pharmacy's buying price; it is blanked, not omitted.

    The route is gated on `reports.sales`, and every role the seed grants that also holds
    `reports.financial` today - which is exactly why the leak was latent rather than live. It is
    still the wrong shape: a role edited tomorrow to drop the financial permission would start
    handing a cashier the cost of every line, silently. So the redaction is proven against a role
    that has `reports.sales` and NOT `reports.financial`, built here rather than assumed.
    """
    from tests.test_alerts_m6 import _login, _seed_role_user

    barcode = await _make_med(db_session, branch.id)
    invoice = await _sale(
        db_session, actor, branch, barcode, strips=1, payments=[PaymentLine(method="cash")]
    )

    # A role with reports.sales and no reports.financial, so the route answers and the redaction
    # is what is under test.
    role_code = f"sales_only_{uuid.uuid4().hex[:6]}"
    await db_session.execute(
        text(
            "INSERT INTO roles (code, name_ar, is_system) VALUES (:c, :n, FALSE) "
            "ON CONFLICT (code) DO NOTHING"
        ).bindparams(c=role_code, n="مبيعات فقط")
    )
    await db_session.execute(
        text(
            "INSERT INTO role_permissions (role_id, permission_id) "
            "SELECT r.id, p.id FROM roles r, permissions p "
            "WHERE r.code = :c AND p.code = 'reports.sales' "
            "ON CONFLICT DO NOTHING"
        ).bindparams(c=role_code)
    )
    await db_session.commit()

    csrf = await _login(client, await _seed_role_user(db_session, role_code, branch.id))
    withheld = await client.get(
        f"/api/v1/reports/analytics/invoices/{invoice.id}", headers={"X-CSRF-Token": csrf}
    )
    assert withheld.status_code == 200, withheld.text
    lines = withheld.json()["data"]["lines"]
    assert lines, "the invoice detail answered no lines, so the assertion below proves nothing"
    assert all(line["unit_cost"] is None for line in lines), lines

    # And a caller who MAY see financials still gets the number: the redaction is the permission's,
    # not a field that was quietly removed for everyone.
    manager_csrf = await _login(
        client, await _seed_role_user(db_session, "branch_manager", branch.id)
    )
    shown = await client.get(
        f"/api/v1/reports/analytics/invoices/{invoice.id}",
        headers={"X-CSRF-Token": manager_csrf},
    )
    assert shown.status_code == 200, shown.text
    assert any(line["unit_cost"] is not None for line in shown.json()["data"]["lines"])
