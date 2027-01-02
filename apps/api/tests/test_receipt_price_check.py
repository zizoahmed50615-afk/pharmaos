"""Goods-receipt price check — arithmetic, verdicts, the receipt path, and the SQL.

Three layers, deliberately:

* The arithmetic and both verdicts are a pure function, so the rules can be
  tested without a database and cannot hide behind an HTTP call.
* The receipt path is exercised end to end, including the price-managed pack that
  used to answer E-CAT-006 as an unmapped 500 when a receipt changed its price.
* The migration is read as text and checked structurally, because the parts that
  matter (the verdict vocabulary, the corroboration pair encoded as a CHECK, the
  read-only witness view, the paired down file) must not quietly disappear.
"""

import datetime as dt
import pathlib
import uuid
from decimal import Decimal

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    CatalogPriceVersion,
    MedicationPackaging,
    ReceiptPriceCheck,
    User,
)
from pharmaos_api.routers.inventory import ReceiveIn
from pharmaos_api.services import catalog_price_service, receipt_price_service
from pharmaos_api.services.receipt_price_service import GAP_TOLERANCE, assess_prices
from tests.test_purchases_po_m2 import (  # noqa: F401  (fixtures + helpers)
    FUTURE,
    _make_med,
    _make_supplier,
    admin,
    branch,
)

REPO = pathlib.Path(__file__).resolve().parents[3]
MIGRATION = REPO / "supabase/migrations/20261213000100_receipt_price_checks.sql"
DOWN = REPO / "packages/db/downs/20261213000100_receipt_price_checks_down.sql"


# ------------------------------- pure arithmetic -------------------------------


def _assess(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "unit_cost": Decimal("1.00"),
        "pack_factor": Decimal("1"),
        "selling_price": Decimal("10.00"),
        "public_price_on_file": None,
        "previous_public_price": None,
        "public_price_observed": None,
    }
    base.update(over)
    return assess_prices(**base)  # type: ignore[arg-type]


def test_margin_is_computed_on_the_sale_unit_not_the_smallest_unit() -> None:
    # A box of 30 tablets costing 2.00 per tablet sells for 130.00: the cost of
    # one SALE unit is 60.00 and the margin 53.8%, not the 80% a per-tablet
    # comparison would report against the box price.
    out = _assess(
        unit_cost=Decimal("2.0000"), pack_factor=Decimal("30"), selling_price=Decimal("130.00")
    )
    assert out["cost_per_sale_unit"] == Decimal("60.0000")
    assert out["margin_percent"] == Decimal("53.846")


def test_zero_selling_price_has_no_margin_rather_than_a_division() -> None:
    out = _assess(selling_price=Decimal("0.00"))
    assert out["margin_percent"] is None
    assert out["verdict"] == "no_public_price"


def test_verdicts_keep_above_and_below_apart() -> None:
    assert _assess(public_price_on_file=Decimal("10.00"))["verdict"] == "match"
    # One piastre is the same price; two is not.
    assert _assess(public_price_on_file=Decimal("9.99"))["verdict"] == "match"
    above = _assess(public_price_on_file=Decimal("9.98"))
    assert above["verdict"] == "above_approved"
    assert above["gap_egp"] == Decimal("0.02")
    below = _assess(public_price_on_file=Decimal("12.00"))
    assert below["verdict"] == "below_approved"
    assert below["gap_egp"] == Decimal("-2.00")
    assert _assess()["verdict"] == "no_public_price"


def test_corroboration_is_the_exact_price_on_its_own() -> None:
    # A receipt is a current, independent observation, so agreement with the
    # approved price is enough: there is no move guard on this side.
    out = _assess(
        public_price_on_file=Decimal("12.00"),
        previous_public_price=Decimal("10.00"),
        public_price_observed=Decimal("12.00"),
    )
    assert out["exact_match"] is True
    assert out["corroboration"] == "confirms"
    assert out["corroborated"] is True
    # The move is still recorded as context for a human; nothing gates on it.
    assert out["move_ratio"] == Decimal("1.200000")


def test_a_stable_approved_price_is_still_corroborated() -> None:
    # The case the move guard used to block: the price never moved, and the
    # invoice agrees with it anyway.
    out = _assess(
        public_price_on_file=Decimal("12.00"),
        previous_public_price=Decimal("11.90"),  # ratio 1.008
        public_price_observed=Decimal("12.00"),
    )
    assert out["corroboration"] == "confirms"
    assert out["corroborated"] is True


def test_a_stable_price_with_no_previous_value_is_still_corroborated() -> None:
    out = _assess(
        public_price_on_file=Decimal("12.00"),
        previous_public_price=None,
        public_price_observed=Decimal("12.00"),
    )
    assert out["move_ratio"] is None
    assert out["corroborated"] is True


def test_a_piastre_is_the_same_price_and_two_piastres_is_a_disagreement() -> None:
    same = _assess(public_price_on_file=Decimal("12.00"), public_price_observed=Decimal("12.01"))
    assert same["exact_match"] is True and same["corroborated"] is True
    different = _assess(
        public_price_on_file=Decimal("12.00"), public_price_observed=Decimal("12.02")
    )
    assert different["exact_match"] is False
    assert different["corroboration"] == "contradicts"
    assert different["corroborated"] is False


def test_the_tolerance_is_the_documented_one() -> None:
    assert Decimal("0.01") == GAP_TOLERANCE


# ------------------------------ structural (SQL) ------------------------------


def test_migration_declares_the_table_the_vocabulary_and_the_pair() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "CREATE TABLE receipt_price_checks" in sql
    # The two directions of the gap are distinct values, not one "warning".
    assert "above_approved" in sql and "below_approved" in sql
    # The rule is encoded where it cannot be forgotten, and the catalogue's move
    # guard is deliberately NOT on this side.
    assert "chk_receipt_price_corroborated" in sql
    assert "NOT corroborated OR COALESCE(exact_match, FALSE)" in sql
    assert "move_guard_passed" not in sql
    # The witness view is read-only and never writes into the catalogue.
    assert "CREATE OR REPLACE VIEW pack_price_witness" in sql
    assert "corroborated_by_receipt" in sql
    assert "UPDATE catalog_price_versions" not in sql
    assert "UPDATE medication_packaging" not in sql


def test_down_migration_drops_what_the_up_creates() -> None:
    down = DOWN.read_text(encoding="utf-8")
    assert "DROP VIEW IF EXISTS pack_price_witness" in down
    assert "DROP TABLE IF EXISTS receipt_price_checks" in down
    assert "DROP FUNCTION IF EXISTS receipt_price_check_guard()" in down


# --------------------------------- receipt path ---------------------------------


async def _receive(
    client: httpx.AsyncClient,
    csrf: str,
    *,
    branch_id: uuid.UUID,
    medication_id: str,
    packaging_id: str,
    purchase_price: str,
    public_price: str | None = None,
    selling_price: str | None = None,
) -> httpx.Response:
    payload: dict[str, object] = {
        "branch_id": str(branch_id),
        "medication_id": medication_id,
        "batch_number": f"B{uuid.uuid4().hex[:8]}",
        "expiry_date": FUTURE,
        "quantity": "10",
        "purchase_price": purchase_price,
        "packaging_id": packaging_id,
    }
    if public_price is not None:
        payload["public_price"] = public_price
    if selling_price is not None:
        payload["selling_price"] = selling_price
    return await client.post(
        "/api/v1/inventory/receive", headers={"X-CSRF-Token": csrf}, json=payload
    )


async def _check_row(db_session: AsyncSession, batch_id: str) -> ReceiptPriceCheck:
    row = (
        await db_session.execute(
            select(ReceiptPriceCheck).where(ReceiptPriceCheck.batch_id == uuid.UUID(batch_id))
        )
    ).scalar_one()
    return row


async def test_receive_records_the_margin_and_a_matching_price(
    admin, branch, db_session: AsyncSession  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2), branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    client, csrf = admin
    med_id, pkg_id = await _make_med(db_session)  # box sells at 10.00
    r = await _receive(
        client,
        csrf,
        branch_id=branch.id,
        medication_id=med_id,
        packaging_id=pkg_id,
        purchase_price="6.00",
        public_price="10.00",
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["price_check"]["verdict"] == "match"
    assert data["price_check"]["verdict_basis"] == "observed"
    assert data["price_check"]["margin_percent"] == 40.0
    assert data["price_check"]["public_price_observed"] == "10.00"

    row = await _check_row(db_session, data["id"])
    assert row.unit_cost == Decimal("6.0000")
    assert row.selling_price == Decimal("10.00")
    assert row.cost_per_sale_unit == Decimal("6.0000")
    # No catalogue price on file yet, so the invoice price is a first observation
    # and nothing claims to be corroborated.
    assert row.corroboration == "first_observation"
    assert row.corroborated is False


async def test_selling_above_the_approved_price_is_its_own_verdict(
    admin, branch, db_session: AsyncSession  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2), branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    client, csrf = admin
    med_id, pkg_id = await _make_med(db_session)
    r = await _receive(
        client,
        csrf,
        branch_id=branch.id,
        medication_id=med_id,
        packaging_id=pkg_id,
        purchase_price="6.00",
        public_price="9.00",  # pack sells at 10.00
    )
    assert r.status_code == 200, r.text
    check = r.json()["data"]["price_check"]
    assert check["verdict"] == "above_approved"
    assert check["gap_egp"] == "1.00"

    # Nothing was adjusted: the pack still sells at its own price.
    pkg = (
        await db_session.execute(
            select(MedicationPackaging).where(MedicationPackaging.id == uuid.UUID(pkg_id))
        )
    ).scalar_one()
    assert pkg.selling_price == Decimal("10.00")


async def test_receive_without_a_public_price_is_silent_about_it(
    admin, branch, db_session: AsyncSession  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2), branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    client, csrf = admin
    med_id, pkg_id = await _make_med(db_session)
    r = await _receive(
        client,
        csrf,
        branch_id=branch.id,
        medication_id=med_id,
        packaging_id=pkg_id,
        purchase_price="6.00",
    )
    assert r.status_code == 200, r.text
    check = r.json()["data"]["price_check"]
    assert check["verdict"] == "no_public_price"
    assert check["verdict_basis"] == "none"
    assert check["corroboration"] == "none"
    assert check["public_price_observed"] is None
    # The margin is still real; only the comparison is absent.
    assert check["margin_percent"] == 40.0


async def test_receipt_corroborates_a_catalogue_price_that_moved(
    admin, branch, db_session: AsyncSession  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2), branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    client, csrf = admin
    med_id, pkg_id = await _make_med(db_session)
    actor = (await db_session.execute(select(User).limit(1))).scalar_one()

    # The catalogue recorded 8.00 and then 12.00 for this pack (a real move), and
    # left the selling price at the approved one.
    await catalog_price_service.record_price(
        db_session,
        actor=actor,
        packaging_id=uuid.UUID(pkg_id),
        selling_price=Decimal("8.00"),
        public_price=Decimal("8.00"),
        price_source="import",
    )
    await catalog_price_service.record_price(
        db_session,
        actor=actor,
        packaging_id=uuid.UUID(pkg_id),
        selling_price=Decimal("12.00"),
        public_price=Decimal("12.00"),
        price_source="import",
    )
    # The price history is written by one request; the receipt below reads it on
    # its own connection, so it has to be committed first.
    await db_session.commit()

    r = await _receive(
        client,
        csrf,
        branch_id=branch.id,
        medication_id=med_id,
        packaging_id=pkg_id,
        purchase_price="9.00",
        public_price="12.00",
    )
    assert r.status_code == 200, r.text
    check = r.json()["data"]["price_check"]
    assert check["verdict"] == "match"
    assert check["corroboration"] == "confirms"
    assert check["corroborated"] is True

    witness = (
        await db_session.execute(
            text(
                "SELECT catalog_has_price, receipt_witnesses, corroborated_by_receipt "
                "FROM pack_price_witness WHERE packaging_id = :p"
            ).bindparams(p=uuid.UUID(pkg_id))
        )
    ).one()
    # One catalogue source plus one agreeing invoice is two witnesses.
    assert witness[0] is True and witness[1] == 1 and witness[2] is True


async def test_a_receipt_corroborates_a_stable_approved_price(
    admin, branch, db_session: AsyncSession  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2), branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The case the catalogue's move guard used to refuse: a price that barely moved."""
    client, csrf = admin
    med_id, pkg_id = await _make_med(db_session)
    actor = (await db_session.execute(select(User).limit(1))).scalar_one()
    # 11.90 -> 12.00 is a real price change but only 1.008x, so the catalogue's
    # move guard would refuse to count any agreement with it.
    await catalog_price_service.record_price(
        db_session,
        actor=actor,
        packaging_id=uuid.UUID(pkg_id),
        selling_price=Decimal("11.90"),
        public_price=Decimal("11.90"),
        price_source="import",
    )
    await catalog_price_service.record_price(
        db_session,
        actor=actor,
        packaging_id=uuid.UUID(pkg_id),
        selling_price=Decimal("12.00"),
        public_price=Decimal("12.00"),
        price_source="import",
    )
    # The price history is written by one request; the receipt below reads it on
    # its own connection, so it has to be committed first. (This is the commit my
    # previous edit put in the wrong test.)
    await db_session.commit()

    r = await _receive(
        client,
        csrf,
        branch_id=branch.id,
        medication_id=med_id,
        packaging_id=pkg_id,
        purchase_price="9.00",
        public_price="12.00",
    )
    assert r.status_code == 200, r.text
    check = r.json()["data"]["price_check"]
    assert check["verdict"] == "match"
    assert check["verdict_basis"] == "file"
    assert check["corroborated"] is True


async def test_a_receipt_price_change_on_a_price_managed_pack_goes_through_the_ledger(
    admin, branch, db_session: AsyncSession  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2), branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The E-CAT-006 regression: this used to be an unmapped 500."""
    client, csrf = admin
    med_id, pkg_id = await _make_med(db_session)
    actor = (await db_session.execute(select(User).limit(1))).scalar_one()
    await catalog_price_service.record_price(
        db_session,
        actor=actor,
        packaging_id=uuid.UUID(pkg_id),
        selling_price=Decimal("10.00"),
        public_price=Decimal("10.00"),
        price_source="import",
    )
    await db_session.commit()  # the receipt below reads this on its own connection

    r = await _receive(
        client,
        csrf,
        branch_id=branch.id,
        medication_id=med_id,
        packaging_id=pkg_id,
        purchase_price="7.00",
        public_price="10.00",
        selling_price="11.50",  # a new price at receipt, on a price-managed pack
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["price_check"]["selling_price"] == "11.50"

    versions = (
        (
            await db_session.execute(
                select(CatalogPriceVersion)
                .where(CatalogPriceVersion.packaging_id == uuid.UUID(pkg_id))
                .order_by(CatalogPriceVersion.version_no)
            )
        )
        .scalars()
        .all()
    )
    assert [str(v.selling_price) for v in versions] == ["10.00", "11.50"]
    assert versions[0].superseded_at is not None
    pkg = (
        await db_session.execute(
            select(MedicationPackaging).where(MedicationPackaging.id == uuid.UUID(pkg_id))
        )
    ).scalar_one()
    assert pkg.selling_price == Decimal("11.50")


async def test_the_check_row_is_immutable(
    admin, branch, db_session: AsyncSession  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2), branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    client, csrf = admin
    med_id, pkg_id = await _make_med(db_session)
    r = await _receive(
        client,
        csrf,
        branch_id=branch.id,
        medication_id=med_id,
        packaging_id=pkg_id,
        purchase_price="6.00",
        public_price="10.00",
    )
    assert r.status_code == 200, r.text
    with pytest.raises(Exception):  # noqa: B017 — the DB raises check_violation
        await db_session.execute(
            text("UPDATE receipt_price_checks SET unit_cost = 1 WHERE batch_id = :b").bindparams(
                b=uuid.UUID(r.json()["data"]["id"])
            )
        )
        await db_session.commit()
    await db_session.rollback()


async def test_price_checks_endpoint_lists_the_gaps(
    admin, branch, db_session: AsyncSession  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2), branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    client, csrf = admin
    med_id, pkg_id = await _make_med(db_session)
    r = await _receive(
        client,
        csrf,
        branch_id=branch.id,
        medication_id=med_id,
        packaging_id=pkg_id,
        purchase_price="6.00",
        public_price="9.00",
    )
    assert r.status_code == 200, r.text

    listed = await client.get(
        f"/api/v1/inventory/price-checks?branch_id={branch.id}&verdict=above_approved"
    )
    assert listed.status_code == 200, listed.text
    rows = listed.json()["data"]
    assert len(rows) == 1
    assert rows[0]["trade_name"]
    assert rows[0]["batch_number"]

    empty = await client.get(
        f"/api/v1/inventory/price-checks?branch_id={branch.id}&verdict=below_approved"
    )
    assert empty.json()["data"] == []


# ------------------------- the rule, held by the rule -------------------------


def test_the_money_helper_rounds_half_up_like_the_written_rule() -> None:
    """docs/money-rounding.md: every money quantize names ROUND_HALF_UP.

    `_q` did not. It called `Decimal(value).quantize(quant)`, which takes the
    interpreter default, ROUND_HALF_EVEN, so 5.025 became 5.02 where
    `money.to_piastre` gives 5.03, and 4.1650 became 4.16 where the rule gives 4.17.

    No input reaches it today with a half piastre, because every price is pinned to
    two decimals at the boundary and the selling price is read back from a
    NUMERIC(12,2) column. That is why this test asserts the helper directly: the
    rule should be held by the rule, not by the boundary happening to round first.
    The cost scale keeps four decimals and takes the same rule.
    """
    money = receipt_price_service._MONEY
    cost = receipt_price_service._COST
    assert receipt_price_service._q(Decimal("5.025"), money) == Decimal("5.03")
    assert receipt_price_service._q(Decimal("4.1650"), money) == Decimal("4.17")
    assert receipt_price_service._q(Decimal("0.00025"), cost) == Decimal("0.0003")


def _receive_body(**over: object) -> ReceiveIn:
    base: dict[str, object] = {
        "branch_id": uuid.uuid4(),
        "medication_id": uuid.uuid4(),
        "batch_number": "B-1",
        "expiry_date": dt.date(2027, 1, 1),
        "quantity": "1",
        "purchase_price": "1.00",
    }
    base.update(over)
    return ReceiveIn(**base)  # type: ignore[arg-type]


def test_a_sub_piastre_price_is_refused_at_the_boundary() -> None:
    """The boundary is what keeps `_q` out of trouble, so it has to be a test.

    A three-decimal price is refused here rather than rounded on insert by
    NUMERIC(12,2): the refusal names the field, and nothing downstream ever sees a
    price nobody entered. If this ever starts accepting 1.005, the half-piastre
    case above stops being hypothetical.
    """
    for field in ("selling_price", "public_price"):
        with pytest.raises(ValidationError) as caught:
            _receive_body(**{field: "1.005"})
        assert field in str(caught.value)
    assert _receive_body(selling_price="1.05", public_price="2.50").selling_price == Decimal("1.05")
