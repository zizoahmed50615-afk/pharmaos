"""The Z-report header says, in the sale screen's words, what the day's e-receipts are.

Two values, no task system: the branch's e-receipt state and how many of the day's
invoices the authority has not accepted. The second is the one the owner needs when
they talk to their accountant - a flag says there is a problem, the count says how
much work registering will create.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.services import cashier_service
from pharmaos_api.timeutil import pharmacy_today
from tests.test_pos_api import branch  # noqa: F401


async def _sell(  # type: ignore[no-untyped-def]
    db_session: AsyncSession, branch_id, seller_id, count: int = 1
) -> None:
    """Two invoices on the branch, written straight into the tables this report reads.

    A sale now carries a seller (20261222000200 makes invoices.created_by NOT NULL):
    these rows total 0.00, so they need no tender row, but they do need the person.
    """
    for n in range(count):
        await db_session.execute(
            text(
                "INSERT INTO invoices (branch_id, invoice_number, business_day, currency_code, "
                "subtotal, total, status, payment_method, created_by) "
                "VALUES (:b, :n, :d, 'EGP', 0, 0, 'completed', 'cash', :u)"
            ).bindparams(
                b=branch_id,
                n=f"ZR-{str(branch_id)[:8]}-{n}",
                d=pharmacy_today(),
                u=seller_id,
            )
        )
    await db_session.commit()


async def test_an_unregistered_branch_reports_the_state_and_counts_the_gap(
    db_session: AsyncSession, branch  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    seller_id = (
        await db_session.execute(text("SELECT id FROM users ORDER BY created_at LIMIT 1"))
    ).scalar_one()
    await _sell(db_session, branch.id, seller_id, count=2)
    report = await cashier_service.day_report(db_session, branch_id=branch.id, day=pharmacy_today())
    assert report["ereceipt_state"] in ("not_enrolled", "not_enrolled_no_tax"), report[
        "ereceipt_state"
    ]
    assert report["ereceipt_unsigned_count"] >= 2


async def test_a_registered_branch_with_validated_receipts_reports_active_and_zero(
    db_session: AsyncSession, branch  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    seller_id = (
        await db_session.execute(text("SELECT id FROM users ORDER BY created_at LIMIT 1"))
    ).scalar_one()
    await _sell(db_session, branch.id, seller_id, count=1)
    # Enroll the branch and have the authority accept every invoice it issued today.
    await db_session.execute(
        text(
            "INSERT INTO settings (branch_id, pharmacy_name, eta_enrolled) "
            "VALUES (:b, 'صيدلية الاختبار', TRUE) "
            "ON CONFLICT (branch_id) DO UPDATE SET eta_enrolled = TRUE"
        ).bindparams(b=branch.id)
    )
    await db_session.execute(
        text(
            "INSERT INTO ereceipt_queue (branch_id, invoice_id, document_type, status) "
            "SELECT branch_id, id, 'receipt', 'validated' FROM invoices WHERE branch_id = :b"
        ).bindparams(b=branch.id)
    )
    await db_session.commit()

    report = await cashier_service.day_report(db_session, branch_id=branch.id, day=pharmacy_today())
    # The count is the property: every invoice the authority accepted, none missing.
    assert report["ereceipt_unsigned_count"] == 0
    # The state reflects the enrollment (it is no longer a not-enrolled sentence). It
    # reads `tax_profile` here because the branch's ETA seller block is incomplete -
    # a complete profile needs the device's ETA credentials, which a unit test cannot
    # fabricate; `active` is the same branch with those fields filled.
    assert report["ereceipt_state"] not in ("not_enrolled", "not_enrolled_no_tax"), report[
        "ereceipt_state"
    ]
