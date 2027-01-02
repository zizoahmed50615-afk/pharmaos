"""2.8: the readiness panel must not say ready before the till can see stock.

THE ROW, in the plan's words: "the readiness panel does not say ready before the imported stock
is visible to the stock query". The panel counted medications and stopped there
(`first_run_readiness._counts`), so a pharmacy that imported a catalogue and no stock - which is
exactly what the setup wizard's importer produced, writing quantity, batch, expiry and shelf into
`catalog_demo_stock`, a table no inventory query reads - was told it was ready over an install
where every sale would have been refused for want of stock.

The check now asks the till's own question in the till's own predicate
(`stock_rules.SELLABLE_BATCH_SQL`, the same constant `search_pos_catalog` and the inventory list
read): an item is sellable stock when a batch is active, not deleted, not expired, and holds more
than it has already promised to someone else.

RED BEFORE GREEN: on the tree before this change there was no `stock` check at all, so the first
test's `_check(report, "stock")` raised StopIteration, and the panel's answer for a catalogue with
no shelf behind it was `ready`.

The counts are asserted as DELTAS, not absolutes: the QA database is shared by the whole suite and
already holds stock other tests created. A test that asserted "zero sellable items" on it would be
measuring the suite's history, not this rule.
"""

import uuid
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from pharmaos_api.services import first_run_readiness, inventory_service
from pharmaos_api.timeutil import pharmacy_today
from tests.pos_catalog_support import make_pos_med
from tests.test_printing_m9 import branch  # noqa: F401  (the branch fixture these tests take)


def _check(report: dict, key: str) -> dict:
    return next(c for c in report["checks"] if c["key"] == key)


def _summary(sellable: int, with_batches: int) -> dict[str, int]:
    return {
        "sellable_items": sellable,
        "items_with_batches": with_batches,
    }


async def test_the_panel_is_not_ready_when_no_item_has_sellable_stock(
    db_session: AsyncSession, monkeypatch
) -> None:
    """The panel's own rule, without the database's residue in the way.

    A catalogue with nothing on a shelf the till can read is not ready, the check is blocking, and
    the action it offers is the one that fixes it - the same import action the catalogue check
    offers. When the same device does have sellable stock the check turns green, so this is a
    check and not a permanent complaint.
    """

    async def _nothing_sellable(_session: AsyncSession) -> dict[str, int]:
        # Three items have batch rows; none of them can be sold (expired, or fully held).
        return _summary(sellable=0, with_batches=3)

    monkeypatch.setattr(inventory_service, "shelf_stock_summary", _nothing_sellable)
    report = await first_run_readiness.build(db_session)
    stock = _check(report, "stock")
    assert stock["status"] == "pending", stock
    assert stock["blocking"] is True, stock
    assert stock["action"] == first_run_readiness.ACTION_IMPORT_CATALOG, stock
    assert stock["facts"]["items_with_batches"] == 3, stock
    assert "stock" in report["open_blocking"], report["open_blocking"]
    assert report["overall"] == "not_ready", report["overall"]

    async def _one_sellable(_session: AsyncSession) -> dict[str, int]:
        return _summary(sellable=1, with_batches=3)

    monkeypatch.setattr(inventory_service, "shelf_stock_summary", _one_sellable)
    assert _check(await first_run_readiness.build(db_session), "stock")["status"] == "verified"


async def test_only_stock_the_till_could_sell_counts(
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_printing_m9); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A catalogue row is not stock; an expired lot is not stock; a fully held lot is not stock.

    Each of those is on the shelf and none of them can be sold, and a panel that counted rows in
    `medication_batches` would call every one of them ready - the same false green one layer down
    from the one this row is about.
    """
    before = await inventory_service.shelf_stock_summary(db_session)

    # The catalogue arrives: a sellable packaging level and no batch at all.
    med = await make_pos_med(db_session)
    after_catalogue = await inventory_service.shelf_stock_summary(db_session)
    assert after_catalogue["sellable_items"] == before["sellable_items"], after_catalogue
    assert after_catalogue["items_with_batches"] == before["items_with_batches"], after_catalogue

    # Two lots that exist and cannot be sold: one expired, one entirely held. Written as two
    # statements rather than one interpolated template, so the SQL is a literal a reader can
    # check and there is nothing for a linter to wonder about.
    today = pharmacy_today()
    for expiry, quantity, held in (
        (today - timedelta(days=1), 5, 0),  # expired
        (today + timedelta(days=365), 3, 3),  # every unit already held
    ):
        await db_session.execute(
            text(
                "INSERT INTO medication_batches (branch_id, medication_id, batch_number, "
                "expiry_date, quantity, held_quantity, purchase_price, status) VALUES "
                "(:b, :m, :n, CAST(:expiry AS date), :q, :h, 1.00, 'active')"
            ).bindparams(
                b=branch.id,
                m=uuid.UUID(med["med_id"]),
                n=f"B-{uuid.uuid4().hex[:6]}",
                expiry=expiry,
                q=Decimal(quantity),
                h=Decimal(held),
            )
        )
    await db_session.commit()
    unsellable = await inventory_service.shelf_stock_summary(db_session)
    assert unsellable["sellable_items"] == before["sellable_items"], unsellable
    assert unsellable["items_with_batches"] == before["items_with_batches"] + 1, unsellable

    # One lot the till can actually dispense.
    await db_session.execute(
        text(
            "INSERT INTO medication_batches (branch_id, medication_id, batch_number, "
            "expiry_date, quantity, purchase_price, status) "
            "VALUES (:b, :m, :n, CURRENT_DATE + 365, 12, 1.00, 'active')"
        ).bindparams(b=branch.id, m=uuid.UUID(med["med_id"]), n=f"B-{uuid.uuid4().hex[:6]}")
    )
    await db_session.commit()
    stocked = await inventory_service.shelf_stock_summary(db_session)
    assert stocked["sellable_items"] == before["sellable_items"] + 1, stocked
