"""The tax leg of a trading day: the VAT on a sale is the number that gets filed.

Every pharmacy in Egypt issues through the Tax Authority, so the day's VAT is not
an accounting nicety. This day sells medicine that carries VAT (the Egyptian
default is exempt, so the profile is set to 5% for the test), returns one unit,
and checks:
  T1  every invoice: net + VAT = total, and the line's VAT is its own
  T2  the day report carries VAT at all - on sales, on returns and net
  T3  the day report's VAT on sales = the invoices' tax_amount, and its VAT on
      returns = the credit notes' tax_amount
  T4  the drawer still reconciles with VAT in the prices

The tax profile is a SHARED reference row. The rate is set for the day and put
back in a finally block: an earlier version of this file left it at 5% and made
two unrelated money tests fail, which is exactly the kind of pollution that makes
a suite stop being read.
"""

import uuid
from decimal import Decimal

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from pharmaos_api.services import cashier_service, tax_service
from pharmaos_api.timeutil import pharmacy_today
from tests.test_receivables_w2 import (  # noqa: F811 - re-exported fixtures; a local fixture of the same name is defined below
    Env,  # noqa: F401 - imported so pytest can resolve the fixture by name
    _env,
    _post,
    _sale,
    actor,  # noqa: F401 - imported so pytest can resolve the fixture by name
    branch,  # noqa: F401 - imported so pytest can resolve the fixture by name
)


def _money(value: object) -> Decimal:
    return Decimal(str(value))


async def test_a_day_with_vat_files_the_right_number(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    profile = await tax_service.resolve_for_branch(db_session, branch.id)
    assert profile is not None, "the branch has no tax profile"

    original_rate = profile.medicine_vat_rate
    await db_session.execute(
        text("UPDATE tax_profiles SET medicine_vat_rate = 5.00 WHERE name = :n"),
        {"n": profile.name},
    )
    await db_session.commit()
    try:
        await _trade_a_vat_day(client, db_session, branch, env)
    finally:
        await db_session.execute(
            text("UPDATE tax_profiles SET medicine_vat_rate = :r WHERE name = :n"),
            {"r": original_rate, "n": profile.name},
        )
        await db_session.commit()


async def _trade_a_vat_day(client, db_session, branch, env) -> None:  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    drawer = await cashier_service.get_open_session(
        db_session, branch_id=branch.id, cashier_id=env.seller.id
    )
    assert drawer is not None

    first = await _post(client, env, _sale(branch, env, [{"method": "cash"}]))
    assert first.status_code == 200, first.text
    second = await _post(client, env, _sale(branch, env, [{"method": "card"}]))
    assert second.status_code == 200, second.text
    item_id = (
        await db_session.execute(
            text("SELECT id FROM invoice_items WHERE invoice_id = :i"),
            {"i": uuid.UUID(first.json()["data"]["invoice_id"])},
        )
    ).scalar_one()
    ret = await client.post(
        "/api/v1/returns",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": uuid.uuid4().hex},
        json={
            "original_invoice_id": first.json()["data"]["invoice_id"],
            "lines": [{"invoice_item_id": str(item_id), "quantity": "1", "condition": "sound"}],
            "refund_method": "cash",
        },
    )
    assert ret.status_code == 200, ret.text

    # T1 - net + VAT = total, invoice by invoice
    rows = (
        await db_session.execute(
            text(
                "SELECT id, subtotal, tax_amount, total FROM invoices"
                " WHERE branch_id = :b AND NOT is_deleted AND status = 'completed'"
                "   AND CAST(created_at AS date) = :d"
            ),
            {"b": branch.id, "d": pharmacy_today()},
        )
    ).all()
    assert rows
    for inv_id, subtotal, tax, total in rows:
        assert _money(subtotal) + _money(tax) == _money(
            total
        ), f"invoice {inv_id}: net {subtotal} + VAT {tax} != total {total}"
        assert _money(tax) > 0, f"invoice {inv_id} carried no VAT at a 5% profile"

    report = await cashier_service.day_report(db_session, branch_id=branch.id, day=pharmacy_today())
    # T2 - the report carries VAT at all
    assert "vat_on_sales" in report, (
        "the day report has no VAT figure - the number that gets filed is missing "
        f"from the report the pharmacist reads (keys: {sorted(report)})"
    )
    invoices_vat = sum((_money(r[2]) for r in rows), Decimal("0.00"))
    returns_vat = _money(
        (
            await db_session.execute(
                text(
                    "SELECT COALESCE(SUM(tax_amount), 0) FROM returns"
                    " WHERE branch_id = :b AND NOT is_deleted AND CAST(created_at AS date) = :d"
                ),
                {"b": branch.id, "d": pharmacy_today()},
            )
        ).scalar_one()
    )
    # T3 - the report's VAT is the documents' VAT
    assert (
        _money(report["vat_on_sales"]) == invoices_vat
    ), f"report VAT on sales {report['vat_on_sales']} != invoices {invoices_vat}"
    assert (
        _money(report["vat_on_returns"]) == returns_vat
    ), f"report VAT on returns {report['vat_on_returns']} != credit notes {returns_vat}"
    assert _money(report["vat_net"]) == invoices_vat - returns_vat, report["vat_net"]

    # T4 - the drawer still reconciles with VAT inside the prices
    summary = await cashier_service.session_summary(db_session, drawer)
    expected = _money(summary["expected_cash"])
    await cashier_service.close_session(
        db_session, actor=env.seller, cash_session=drawer, counted_cash=expected
    )
    assert _money(drawer.counted_cash) == _money(drawer.expected_cash)
    print(
        "\nVAT DAY\n"
        f"  vat_on_sales    {report['vat_on_sales']}\n"
        f"  vat_on_returns  {report['vat_on_returns']}\n"
        f"  vat_net         {report['vat_net']}\n"
        f"  expected_cash   {expected}\n"
    )
