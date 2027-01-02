"""The Z report's VAT must survive the RESPONSE, not just the service dict.

day_report computed vat_on_sales / vat_on_returns / vat_net and the route's
response model (DayReportData) had no such fields, so pydantic dropped all three
and the Z report carried no tax figure to the screen or the printer. A test that
reads the service's dict cannot see that: the population has to be the response.
"""

from decimal import Decimal

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from pharmaos_api.services import tax_service
from pharmaos_api.timeutil import pharmacy_today
from tests.test_receivables_w2 import (  # noqa: F811 - re-exported fixtures; a local fixture of the same name is defined below
    Env,  # noqa: F401 - imported so pytest can resolve the fixture by name
    _env,
    _post,
    _sale,
    actor,  # noqa: F401 - imported so pytest can resolve the fixture by name
    branch,  # noqa: F401 - imported so pytest can resolve the fixture by name
)


async def test_the_z_report_carries_vat_on_the_wire(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    profile = await tax_service.resolve_for_branch(db_session, branch.id)
    assert profile is not None
    original_rate = profile.medicine_vat_rate
    await db_session.execute(
        text("UPDATE tax_profiles SET medicine_vat_rate = 5.00 WHERE name = :n"),
        {"n": profile.name},
    )
    await db_session.commit()
    try:
        sale = await _post(client, env, _sale(branch, env, [{"method": "cash"}]))
        assert sale.status_code == 200, sale.text

        r = await client.get(
            "/api/v1/cashier/z-report",
            params={"branch_id": str(branch.id), "day": pharmacy_today().isoformat()},
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert "vat_on_sales" in data, (
            "the Z report dropped the VAT on the way out - the response model is "
            f"missing the fields (keys: {sorted(data)})"
        )
        invoice_vat = Decimal(
            str(
                (
                    await db_session.execute(
                        text(
                            "SELECT COALESCE(SUM(tax_amount), 0) FROM invoices"
                            " WHERE branch_id = :b AND NOT is_deleted AND status = 'completed'"
                            "   AND CAST(created_at AS date) = :d"
                        ),
                        {"b": branch.id, "d": pharmacy_today()},
                    )
                ).scalar_one()
            )
        )
        assert invoice_vat > 0, "the sale carried no VAT, so the check proves nothing"
        assert Decimal(str(data["vat_on_sales"])) == invoice_vat, data["vat_on_sales"]
        assert "vat_net" in data and "vat_on_returns" in data, sorted(data)
    finally:
        await db_session.execute(
            text("UPDATE tax_profiles SET medicine_vat_rate = :r WHERE name = :n"),
            {"r": original_rate, "n": profile.name},
        )
        await db_session.commit()
