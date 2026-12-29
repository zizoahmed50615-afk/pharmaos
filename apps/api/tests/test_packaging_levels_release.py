"""What an imported medicine's packaging levels are, in the database.

The pure arithmetic lives in tests/catalog/test_packaging_levels.py. This file proves
the other half: that a release of a workbook row writes those levels, that the schema
refuses a figure which breaks the rule (a price version on a derived level, a unit
price above the cap), that a reprice moves the allocation with it, and that a quantity
expressed in treatment days reaches the stock ledger as base units.

Every row here is SAMPLE data written by the test; the pharmacy's workbook is not in
the tree and none of its rows are fixtures.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import User
from pharmaos_api.services import catalog_price_service as price_service
from tests import drawer_support
from tests.test_catalog_identity_pipeline import _stage_all, sample_row


async def _actor(db_session: AsyncSession, seeded_user: dict[str, str]) -> User:
    return await db_session.get(User, uuid.UUID(seeded_user["id"]))


async def _levels(db_session: AsyncSession, medication_id: uuid.UUID) -> list[dict[str, object]]:
    rows = (
        await db_session.execute(
            text(
                "SELECT id, level, name_ar, qty_in_parent, selling_price, price_kind,"
                " content_source, single_level_reason,"
                " derived_from_packaging_id"
                " FROM medication_packaging WHERE medication_id = :m AND NOT is_deleted"
                " ORDER BY level"
            ).bindparams(m=medication_id)
        )
    ).mappings()
    return [dict(row) for row in rows]


async def _allocation(db_session: AsyncSession, packaging_id: uuid.UUID) -> dict[str, object]:
    row = (
        await db_session.execute(
            text(
                "SELECT pack_price, pack_content_base_units, allocation_price,"
                " allocated_total, unallocated_remainder, pack_packaging_id"
                " FROM medication_unit_allocations WHERE packaging_id = :p"
            ).bindparams(p=packaging_id)
        )
    ).mappings()
    return dict(row.one())


# ------------------------- what a release writes -------------------------


async def test_a_counted_pack_releases_two_levels_and_one_allocation(
    db_session: AsyncSession, seeded_user: dict[str, str]
) -> None:
    """A box of 24 tablets priced at 24.00: the pack is priced, the tablet is derived.

    The division is exact here (1.00 each), so the allocation sums to the pack price
    exactly; the next test takes the inexact case.
    """
    actor = await _actor(db_session, seeded_user)
    nonce = uuid.uuid4().hex[:6].upper()
    batch = await _stage_all(
        db_session,
        actor,
        [
            sample_row(
                nonce=nonce,
                trade_name_en=f"SAMPLEPACK{nonce} 500 MG 24 TAB",
                price_egp="24.00",
            )
        ],
        release=True,
    )
    medication_id = (
        await db_session.execute(
            text(
                "SELECT target_id FROM catalog_batch_facts WHERE batch_id = :b"
                " AND entity_kind = 'product_identity' AND target_id IS NOT NULL LIMIT 1"
            ).bindparams(b=batch.id)
        )
    ).scalar_one()

    levels = await _levels(db_session, uuid.UUID(str(medication_id)))
    assert [row["level"] for row in levels] == [1, 2]

    pack, tablet = levels
    assert pack["price_kind"] == "registered_pack"
    assert pack["name_ar"] == "علبة"
    assert Decimal(str(pack["selling_price"])) == Decimal("24.00")
    # THE FACTOR IS THE CHAIN, NOT A COLUMN. content_in_base_units was dropped by 20261226000500;
    # what a reader needs is the derivation, and the derivation is qty_in_parent.
    assert pack["derived_from_packaging_id"] is None

    assert tablet["price_kind"] == "derived_allocation"
    assert tablet["name_ar"] == "قرص"
    assert Decimal(str(tablet["qty_in_parent"])) == Decimal("24")
    assert tablet["derived_from_packaging_id"] == pack["id"]
    # A pack size read out of a name is a SUGGESTION, and the row says so.
    assert pack["content_source"] == "hint_from_name"

    allocation = await _allocation(db_session, tablet["id"])
    assert Decimal(str(allocation["pack_price"])) == Decimal("24.00")
    assert Decimal(str(allocation["allocation_price"])) == Decimal("1.00")
    assert Decimal(str(allocation["allocated_total"])) == Decimal("24.00")
    assert Decimal(str(allocation["unallocated_remainder"])) == Decimal("0.00")
    assert allocation["pack_packaging_id"] == pack["id"]


async def test_the_allocation_is_floored_so_a_pack_never_costs_more(
    db_session: AsyncSession, seeded_user: dict[str, str]
) -> None:
    """12.50 across 24 tablets: 0.5208 floors to 0.52, so a pack's worth is 12.48."""
    actor = await _actor(db_session, seeded_user)
    nonce = uuid.uuid4().hex[:6].upper()
    batch = await _stage_all(
        db_session,
        actor,
        [
            sample_row(
                nonce=nonce,
                trade_name_en=f"SAMPLEPACK{nonce} 500 MG 24 TAB",
                price_egp="12.50",
            )
        ],
        release=True,
    )
    medication_id = (
        await db_session.execute(
            text(
                "SELECT target_id FROM catalog_batch_facts WHERE batch_id = :b"
                " AND entity_kind = 'product_identity' AND target_id IS NOT NULL LIMIT 1"
            ).bindparams(b=batch.id)
        )
    ).scalar_one()
    levels = await _levels(db_session, uuid.UUID(str(medication_id)))
    allocation = await _allocation(db_session, levels[1]["id"])
    assert Decimal(str(allocation["allocation_price"])) == Decimal("0.52")
    assert Decimal(str(allocation["allocated_total"])) == Decimal("12.48")
    assert Decimal(str(allocation["unallocated_remainder"])) == Decimal("0.02")
    assert Decimal(str(allocation["allocated_total"])) <= Decimal("12.50")


async def test_a_row_with_no_pack_size_keeps_one_level_and_says_why(
    db_session: AsyncSession, seeded_user: dict[str, str]
) -> None:
    """The workbook carries no pack-size column; a name that yields nothing says so."""
    actor = await _actor(db_session, seeded_user)
    nonce = uuid.uuid4().hex[:6].upper()
    batch = await _stage_all(
        db_session,
        actor,
        [sample_row(nonce=nonce, trade_name_en=f"SAMPLEPACK{nonce} SOLUTION", price_egp="9.00")],
        release=True,
    )
    medication_id = (
        await db_session.execute(
            text(
                "SELECT target_id FROM catalog_batch_facts WHERE batch_id = :b"
                " AND entity_kind = 'product_identity' AND target_id IS NOT NULL LIMIT 1"
            ).bindparams(b=batch.id)
        )
    ).scalar_one()
    levels = await _levels(db_session, uuid.UUID(str(medication_id)))
    assert len(levels) == 1
    only = levels[0]
    assert only["price_kind"] == "registered_pack"
    assert only["single_level_reason"] == "no_pack_size_in_source"
    # A single level with no pack size in the source: the chain records no deeper size, which is
    # the fact single_level_reason names.
    assert only["qty_in_parent"] is None
    assert (
        await db_session.execute(
            text(
                "SELECT count(*) FROM medication_unit_allocations WHERE medication_id = :m"
            ).bindparams(m=uuid.UUID(str(medication_id)))
        )
    ).scalar_one() == 0


# ------------------------- what the schema refuses ------------------------


async def test_a_derived_level_cannot_become_a_price(
    db_session: AsyncSession, seeded_user: dict[str, str]
) -> None:
    """E-PACK-005: the moment a strip had a price version it would be priced and claimable."""
    actor = await _actor(db_session, seeded_user)
    nonce = uuid.uuid4().hex[:6].upper()
    batch = await _stage_all(
        db_session,
        actor,
        [
            sample_row(
                nonce=nonce, trade_name_en=f"SAMPLEPACK{nonce} 500 MG 24 TAB", price_egp="24.00"
            )
        ],
        release=True,
    )
    medication_id = (
        await db_session.execute(
            text(
                "SELECT target_id FROM catalog_batch_facts WHERE batch_id = :b"
                " AND entity_kind = 'product_identity' AND target_id IS NOT NULL LIMIT 1"
            ).bindparams(b=batch.id)
        )
    ).scalar_one()
    tablet = (await _levels(db_session, uuid.UUID(str(medication_id))))[1]
    with pytest.raises(DBAPIError) as excinfo:
        await db_session.execute(
            text(
                "INSERT INTO catalog_price_versions (packaging_id, version_no, selling_price,"
                " price_source, effective_date) VALUES (:p, 1, 1.50, 'manual', CURRENT_DATE)"
            ).bindparams(p=tablet["id"])
        )
        await db_session.commit()
    assert "E-PACK-005" in str(excinfo.value)
    await db_session.rollback()


async def test_a_unit_price_above_the_cap_is_refused(
    db_session: AsyncSession, seeded_user: dict[str, str]
) -> None:
    """E-PACK-003: 24 tablets at 1.10 would cost 26.40, more than the 24.00 pack."""
    actor = await _actor(db_session, seeded_user)
    nonce = uuid.uuid4().hex[:6].upper()
    batch = await _stage_all(
        db_session,
        actor,
        [
            sample_row(
                nonce=nonce, trade_name_en=f"SAMPLEPACK{nonce} 500 MG 24 TAB", price_egp="24.00"
            )
        ],
        release=True,
    )
    medication_id = (
        await db_session.execute(
            text(
                "SELECT target_id FROM catalog_batch_facts WHERE batch_id = :b"
                " AND entity_kind = 'product_identity' AND target_id IS NOT NULL LIMIT 1"
            ).bindparams(b=batch.id)
        )
    ).scalar_one()
    tablet = (await _levels(db_session, uuid.UUID(str(medication_id))))[1]
    with pytest.raises(DBAPIError) as excinfo:
        await db_session.execute(
            text("UPDATE medication_packaging SET selling_price = 1.10 WHERE id = :p").bindparams(
                p=tablet["id"]
            )
        )
        await db_session.commit()
    assert "E-PACK-003" in str(excinfo.value)
    await db_session.rollback()


async def test_the_allocation_record_refuses_a_figure_that_is_not_the_division(
    db_session: AsyncSession, seeded_user: dict[str, str]
) -> None:
    """The CHECK, not the service: 0.99 is not 24.00 divided across 24."""
    actor = await _actor(db_session, seeded_user)
    nonce = uuid.uuid4().hex[:6].upper()
    batch = await _stage_all(
        db_session,
        actor,
        [
            sample_row(
                nonce=nonce, trade_name_en=f"SAMPLEPACK{nonce} 500 MG 24 TAB", price_egp="24.00"
            )
        ],
        release=True,
    )
    medication_id = (
        await db_session.execute(
            text(
                "SELECT target_id FROM catalog_batch_facts WHERE batch_id = :b"
                " AND entity_kind = 'product_identity' AND target_id IS NOT NULL LIMIT 1"
            ).bindparams(b=batch.id)
        )
    ).scalar_one()
    tablet = (await _levels(db_session, uuid.UUID(str(medication_id))))[1]
    with pytest.raises(DBAPIError):
        await db_session.execute(
            text(
                "UPDATE medication_unit_allocations SET allocation_price = 0.99,"
                " allocated_total = 23.76, unallocated_remainder = 0.24"
                " WHERE packaging_id = :p"
            ).bindparams(p=tablet["id"])
        )
        await db_session.commit()
    await db_session.rollback()


# ----------------------------- a reprice --------------------------------


async def test_repricing_the_pack_moves_the_allocation_with_it(
    db_session: AsyncSession, seeded_user: dict[str, str]
) -> None:
    """A price CUT that left the unit price alone would sell units above the pack price."""
    actor = await _actor(db_session, seeded_user)
    nonce = uuid.uuid4().hex[:6].upper()
    batch = await _stage_all(
        db_session,
        actor,
        [
            sample_row(
                nonce=nonce, trade_name_en=f"SAMPLEPACK{nonce} 500 MG 24 TAB", price_egp="24.00"
            )
        ],
        release=True,
    )
    medication_id = uuid.UUID(
        str(
            (
                await db_session.execute(
                    text(
                        "SELECT target_id FROM catalog_batch_facts WHERE batch_id = :b"
                        " AND entity_kind = 'product_identity' AND target_id IS NOT NULL LIMIT 1"
                    ).bindparams(b=batch.id)
                )
            ).scalar_one()
        )
    )
    pack, tablet = await _levels(db_session, medication_id)

    await price_service.record_price(
        db_session,
        actor=actor,
        packaging_id=pack["id"],
        selling_price=Decimal("12.00"),
        price_source="manual",
    )
    await db_session.flush()

    after = (await _levels(db_session, medication_id))[1]
    allocation = await _allocation(db_session, after["id"])
    assert Decimal(str(allocation["pack_price"])) == Decimal("12.00")
    assert Decimal(str(allocation["allocation_price"])) == Decimal("0.50")
    assert Decimal(str(after["selling_price"])) == Decimal("0.50")
    assert Decimal(str(allocation["allocated_total"])) <= Decimal("12.00")


# ------------------- quantity in base units, at the counter --------------


async def test_ten_days_of_tablets_is_expressible_and_reaches_the_ledger(
    db_session: AsyncSession, seeded_user: dict[str, str], client
) -> None:
    """Ten days at two tablets a day is 20 base units: 20 tablets, not '0.83 of a box'.

    The regulator's caps are written in treatment duration, so the model has to be able
    to say 20 tablets — and the sale that says it must leave the stock ledger holding
    the same number, drawn from the batch the box came out of.
    """
    from tests import scenario_support as scenario

    branch = await scenario.new_branch(db_session)
    cashier = await scenario.user_with_role(db_session, "cashier", branch.id)
    headers = await scenario.login(client, cashier.username)
    # A sale is recorded against an open drawer; this is the counter's own rule, not
    # something this test is exercising.
    await drawer_support.open_drawer_for_username(db_session, cashier.username, branch.id)

    actor = await _actor(db_session, seeded_user)
    nonce = uuid.uuid4().hex[:6].upper()
    batch = await _stage_all(
        db_session,
        actor,
        [
            sample_row(
                nonce=nonce, trade_name_en=f"SAMPLEPACK{nonce} 500 MG 24 TAB", price_egp="24.00"
            )
        ],
        release=True,
    )
    medication_id = uuid.UUID(
        str(
            (
                await db_session.execute(
                    text(
                        "SELECT target_id FROM catalog_batch_facts WHERE batch_id = :b"
                        " AND entity_kind = 'product_identity' AND target_id IS NOT NULL LIMIT 1"
                    ).bindparams(b=batch.id)
                )
            ).scalar_one()
        )
    )
    pack, tablet = await _levels(db_session, medication_id)
    # Costed below the derived unit price on purpose: this test is about the quantity
    # and the batch, and the below-cost guard is a different rule with its own tests.
    await db_session.execute(
        text(
            "INSERT INTO medication_batches (branch_id, medication_id, batch_number,"
            " expiry_date, quantity, purchase_price) VALUES"
            " (:b, :m, :n, CURRENT_DATE + 365, 120, 0.50)"
        ).bindparams(b=branch.id, m=medication_id, n=f"PACK-{uuid.uuid4().hex[:8]}")
    )
    await db_session.commit()

    response = await scenario.sell(
        client,
        headers,
        branch.id,
        [
            {
                "medication_id": str(medication_id),
                "packaging_id": str(tablet["id"]),
                "quantity": "20",
            }
        ],
    )
    assert response.status_code == 200, response.text
    # Read the line the sale wrote rather than the shape it answers with: the assertion
    # is about what the LEDGER holds, and the payload's field names are a different
    # contract with its own tests.
    line = (
        (
            await db_session.execute(
                text(
                    "SELECT ii.quantity, ii.qty_smallest, ii.unit_price, ii.batch_id,"
                    " b.batch_number"
                    " FROM invoice_items ii JOIN invoices i ON i.id = ii.invoice_id"
                    " LEFT JOIN medication_batches b ON b.id = ii.batch_id"
                    " WHERE ii.medication_id = :m ORDER BY ii.created_at DESC LIMIT 1"
                ).bindparams(m=medication_id)
            )
        )
        .mappings()
        .one()
    )
    # 20 tablets, held in base units, priced at the allocation and not the pack price.
    assert Decimal(str(line["qty_smallest"])) == Decimal("20")
    assert Decimal(str(line["unit_price"])) == Decimal("1.00")
    # The batch the tablets came out of stays reachable from the line.
    assert line["batch_id"] is not None and line["batch_number"]
    remaining = (
        await db_session.execute(
            text(
                "SELECT quantity FROM medication_batches WHERE medication_id = :m"
                " AND branch_id = :b"
            ).bindparams(m=medication_id, b=branch.id)
        )
    ).scalar_one()
    assert Decimal(str(remaining)) == Decimal("100")


async def test_a_unit_price_above_the_cap_is_refused_through_the_api(
    db_session: AsyncSession, seeded_user: dict[str, str], client
) -> None:
    """THE OWNER CORRECTING A PRICE GETS A CRASH, NOT A SENTENCE.

    The cap - a pack's worth of a level cannot cost more than the registered pack price - is
    enforced only by a database trigger, whose message begins "E-PACK-003: ...". The route that
    corrects a pack price validates everything else in Python (_validate_levels) and not this, so
    the trigger's DBAPIError reaches the catch-all handler and the screen is told "Unexpected
    error." with an incident id.

    Measured 28 Dec 2026, before the fix: 500, {"code": "E-SYS-001", "details": {"incident_id":
    ..., "failure_class": ...}}. The assertion below is deliberately on the refusal the product
    owes - a 422 carrying the code the database already names - and it fails today with that 500,
    which is the reproduction. It also asserts the 500 is NOT the answer, so nobody closes this by
    making the 500 prettier.
    """
    from tests import scenario_support as scenario

    branch = await scenario.new_branch(db_session)
    owner = await scenario.user_with_role(db_session, "super_admin", branch.id)

    actor = await _actor(db_session, seeded_user)
    nonce = uuid.uuid4().hex[:6].upper()
    batch = await _stage_all(
        db_session,
        actor,
        [
            sample_row(
                nonce=nonce, trade_name_en=f"SAMPLEPACK{nonce} 500 MG 24 TAB", price_egp="24.00"
            )
        ],
        release=True,
    )
    medication_id = uuid.UUID(
        str(
            (
                await db_session.execute(
                    text(
                        "SELECT target_id FROM catalog_batch_facts WHERE batch_id = :b"
                        " AND entity_kind = 'product_identity' AND target_id IS NOT NULL LIMIT 1"
                    ).bindparams(b=batch.id)
                )
            ).scalar_one()
        )
    )
    rows = (
        (
            await db_session.execute(
                text(
                    "SELECT level, unit_id, name_ar, qty_in_parent, selling_price, is_sellable,"
                    " is_default_sale FROM medication_packaging"
                    " WHERE medication_id = :m AND NOT is_deleted ORDER BY level"
                ).bindparams(m=medication_id)
            )
        )
        .mappings()
        .all()
    )
    assert len(rows) >= 2, rows
    # THE API READS ON ITS OWN CONNECTION. A release staged in this session is invisible to the
    # route until it is committed, and an uncommitted one answers "Medication not found" - a 404
    # about the test's transaction, not about the price rule.
    await db_session.commit()
    levels = []
    for row in rows:
        price = Decimal(str(row["selling_price"]))
        # 24 tablets at 1.10 is 26.40 against a 24.00 pack: the rule the trigger names.
        if int(row["level"]) == max(int(r["level"]) for r in rows):
            price = Decimal("1.10")
        levels.append(
            {
                "level": int(row["level"]),
                "unit_id": str(row["unit_id"]),
                "name_ar": row["name_ar"],
                "qty_in_parent": (
                    None if row["qty_in_parent"] is None else str(row["qty_in_parent"])
                ),
                "selling_price": str(price),
                "is_sellable": bool(row["is_sellable"]),
                "is_default_sale": bool(row["is_default_sale"]),
            }
        )

    # A CLIENT THAT DOES NOT RE-RAISE. Starlette's server-error middleware sends the 500 and then
    # re-raises so the server can log it; the shared fixture re-raises into the test, which would
    # hide the answer the screen actually receives. This asks the same app for the RESPONSE.
    import httpx

    from pharmaos_api.main import create_app

    app = create_app(license_scheduler=False)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as quiet:
        # THE SESSION LIVES ON THE CLIENT. A second app instance has its own, so the login that
        # gives the PUT its cookie has to happen here, on this one.
        quiet_headers = await scenario.login(quiet, owner.username)
        response = await quiet.put(
            f"/api/v1/medications/{medication_id}/packaging",
            headers=quiet_headers,
            json={"levels": levels, "price_source": "manual"},
        )
    assert response.status_code != 500, (
        "the refusal reached the screen as a crash with an incident id: " + response.text
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "E-PACK-003", response.text

    # THE POSITIVE CONTROL, IN THE SAME TEST: the cap is a CEILING, not a ban. 24 tablets at exactly
    # 1.00 are exactly the pack's 24.00, and that save must still go through - otherwise this guard
    # would have refused the owner the price that is right.
    at_cap = [dict(level) for level in levels]
    for level in at_cap:
        if int(level["level"]) == max(int(r["level"]) for r in rows):
            level["selling_price"] = "1.00"
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as quiet:
        quiet_headers = await scenario.login(quiet, owner.username)
        allowed = await quiet.put(
            f"/api/v1/medications/{medication_id}/packaging",
            headers=quiet_headers,
            json={"levels": at_cap, "price_source": "manual"},
        )
    assert allowed.status_code == 200, allowed.text
