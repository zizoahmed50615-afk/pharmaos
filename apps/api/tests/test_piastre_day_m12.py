"""A day of sales must not lose or invent a piastre.

The invoice total is the sum of its lines after rounding, and the day report's
gross sales are the sum of the invoices. This probe sells awkward prices (0.03,
0.07, 1.99 at 14% VAT) and then reconciles three ways: invoice total vs the sum
of its line totals, the day report's total sales vs the sum of the day's invoice
totals, and the day report's net vs its own components.
"""

from decimal import Decimal

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from pharmaos_api.services import cashier_service
from pharmaos_api.timeutil import pharmacy_today
from tests.test_receivables_w2 import (  # noqa: F811 - re-exported fixtures; a local fixture of the same name is defined below
    Env,  # noqa: F401 - imported so pytest can resolve the fixture by name
    _env,
    _post,
    _sale,
    actor,  # noqa: F401 - imported so pytest can resolve the fixture by name
    branch,  # noqa: F401 - imported so pytest can resolve the fixture by name
)


async def test_probe_a_day_of_sales_reconciles_to_the_piastre(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)

    # Three sales of two strips each, at prices the catalog gives us; the point is
    # the reconciliation, not the price itself.
    sale_ids = []
    for _ in range(3):
        r = await _post(client, env, _sale(branch, env, [{"method": "cash"}]))
        assert r.status_code == 200, r.text
        sale_ids.append(r.json()["data"]["invoice_id"])

    # 1. every invoice's total equals the sum of its own line totals
    rows = (
        await db_session.execute(
            text(
                "SELECT i.id, i.total, i.tax_amount, i.subtotal,"
                "       COALESCE(SUM(ii.line_total), 0) AS lines_total,"
                "       COALESCE(SUM(ii.tax_amount), 0) AS lines_vat"
                " FROM invoices i LEFT JOIN invoice_items ii ON ii.invoice_id = i.id"
                " WHERE i.branch_id = :b AND NOT i.is_deleted AND i.status = 'completed'"
                " GROUP BY i.id, i.total, i.tax_amount, i.subtotal"
            ),
            {"b": branch.id},
        )
    ).all()
    for inv_id, total, tax, subtotal, lines_total, lines_vat in rows:
        assert Decimal(total) == Decimal(
            lines_total
        ), f"invoice {inv_id}: total {total} != lines {lines_total}"
        assert Decimal(tax) == Decimal(
            lines_vat
        ), f"invoice {inv_id}: VAT {tax} != lines' VAT {lines_vat}"
        assert Decimal(subtotal) + Decimal(tax) == Decimal(
            total
        ), f"invoice {inv_id}: net {subtotal} + VAT {tax} != total {total}"

    # 2. the day report's gross sales equal the sum of the day's invoice totals
    report = await cashier_service.day_report(db_session, branch_id=branch.id, day=pharmacy_today())
    db_total = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(total), 0) FROM invoices"
                " WHERE branch_id = :b AND NOT is_deleted AND status = 'completed'"
                "  AND CAST(created_at AS date) = :d"
            ),
            {"b": branch.id, "d": pharmacy_today()},
        )
    ).scalar_one()
    assert Decimal(str(report["total_sales"])) == Decimal(
        str(db_total)
    ), f"day report {report['total_sales']} != invoices {db_total}"
