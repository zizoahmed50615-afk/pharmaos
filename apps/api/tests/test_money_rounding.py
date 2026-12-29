"""The money rule (docs/money-rounding.md), pinned.

Two layers, because either alone can pass while the other is wrong:

- the rule itself: half-up to the piastre, in the module every money path uses;
- the rule as it reaches a stored invoice, driven through the real API and read
  back out of Postgres, including the two cases where per-line VAT and
  single-shot VAT must differ by a piastre and where a fractional quantity lands
  exactly on half a piastre.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from pharmaos_api.money import is_whole_piastre, require_whole_piastre, to_piastre
from pharmaos_api.services import discount_service, tax_service
from tests.drawer_support import open_drawer
from tests.test_ddi_flow import _login, _seed_user
from tests.test_pos_api import _make_pos_med, _stock_tablets


def test_half_a_piastre_rounds_up_not_to_even() -> None:
    """5.025 -> 5.03. Half-even (the interpreter default) would give 5.02."""
    assert to_piastre(Decimal("5.025")) == Decimal("5.03")
    assert to_piastre(Decimal("5.175")) == Decimal("5.18")
    assert to_piastre(Decimal("1.675")) == Decimal("1.68")
    # Below half still rounds down.
    assert to_piastre(Decimal("5.0249")) == Decimal("5.02")


def test_negative_amounts_round_by_magnitude() -> None:
    """A refund is rounded the same way as the charge it reverses."""
    assert to_piastre(Decimal("-5.025")) == Decimal("-5.03")


def test_whole_piastre_detection_and_refusal() -> None:
    assert is_whole_piastre(Decimal("3.5"))
    assert is_whole_piastre(Decimal("0.01"))
    assert not is_whole_piastre(Decimal("0.3335"))

    with pytest.raises(ValueError) as refused:
        require_whole_piastre(Decimal("0.3335"), field="selling_price")
    message = str(refused.value)
    assert "whole number of piastres" in message
    # The message has to tell the person what to do instead.
    assert "smallest unit" in message

    # Two decimals pass through unchanged, whatever their form.
    assert require_whole_piastre(Decimal("3.5"), field="selling_price") == Decimal("3.50")
    assert require_whole_piastre(None, field="selling_price") is None


def test_vat_extraction_uses_half_up() -> None:
    net, vat = tax_service.split_inclusive(Decimal("7.00"), Decimal("14"))
    assert (net, vat) == (Decimal("6.14"), Decimal("0.86"))
    # An exempt line is all net.
    assert tax_service.split_inclusive(Decimal("7.00"), Decimal("0")) == (
        Decimal("7.00"),
        Decimal("0.00"),
    )


def test_per_line_vat_and_on_total_vat_can_differ_by_a_piastre() -> None:
    """The documented consequence: VAT is per line, and it is what is stored.

    Two lines of 0.35 at 14%: per line 0.0430 -> 0.04, so the invoice carries
    0.08; extracted from the 0.70 total in one shot it would be 0.09. The
    per-line figure is the one that prints and the one the ETA reconciles.
    """
    per_line = sum(
        (tax_service.split_inclusive(Decimal("0.35"), Decimal("14"))[1] for _ in range(2)),
        Decimal("0.00"),
    )
    on_total = tax_service.split_inclusive(Decimal("0.70"), Decimal("14"))[1]
    assert per_line == Decimal("0.08")
    assert on_total == Decimal("0.09")
    assert per_line != on_total


def test_percentage_discount_on_half_a_piastre_rounds_up() -> None:
    """10% of 5.05 is 0.505: charged as 0.51, not 0.50."""
    assert discount_service.amount_for(Decimal("5.05"), Decimal("10")) == Decimal("0.51")
    assert discount_service.amount_for(Decimal("5.00"), Decimal("10")) == Decimal("0.50")


# --- the rule as it reaches a stored invoice ---------------------------------


@pytest.fixture
async def shop(client, db_session):  # type: ignore[no-untyped-def]
    """A branch with 14% VAT on everything and a stocked medicine.

    The country row is the test's own (a throwaway two-letter code), never the
    seeded 'EG' one: the seeded profile keeps medicines exempt and the VAT suite
    asserts that, so editing it here would break tests in another file.
    """
    from pharmaos_api.models import Branch

    country = uuid.uuid4().hex[:2].upper()
    tp = (
        await db_session.execute(
            text(
                "INSERT INTO tax_profiles (name, vat_rate, medicine_vat_rate, einvoice_system) "
                "VALUES (:n, CAST('14' AS numeric), CAST('14' AS numeric), 'eta_ereceipt') "
                "RETURNING id"
            ).bindparams(n=f"money rule {country}")
        )
    ).scalar_one()
    await db_session.execute(
        text(
            "INSERT INTO countries (code, name_ar, default_currency, tax_profile_id) "
            "VALUES (:c, 'مصر', 'EGP', :tp) ON CONFLICT (code) DO NOTHING"
        ).bindparams(c=country, tp=tp)
    )
    branch = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code=country, currency_code="EGP")
    db_session.add(branch)
    await db_session.commit()

    user, pw = await _seed_user(db_session, "super_admin", branch.id)
    csrf = await _login(client, user.username, pw)
    # A sale belongs to an open drawer (17 Dec): this fixture sells, so it opens one.
    await open_drawer(db_session, user, branch.id)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 500)
    return {"branch": branch, "csrf": csrf, "ids": ids, "client": client}


async def _sale(shop, lines, **extra):  # type: ignore[no-untyped-def]
    body = {"branch_id": str(shop["branch"].id), "lines": lines, **extra}
    return await shop["client"].post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": shop["csrf"], "Idempotency-Key": f"money-{uuid.uuid4().hex}"},
        json=body,
    )


async def _price_tablet(db_session, tablet_id, price: str) -> None:  # type: ignore[no-untyped-def]
    await db_session.execute(
        text(
            "UPDATE medication_packaging SET selling_price = CAST(:p AS numeric) "
            "WHERE id = CAST(:i AS uuid)"
        ).bindparams(p=price, i=tablet_id)
    )
    await db_session.commit()


async def test_fractional_quantity_rounds_half_up_on_the_invoice(shop, db_session) -> None:  # type: ignore[no-untyped-def]
    """1.5 tablets at 3.35 is 5.025 and must be charged as 5.03."""
    await _price_tablet(db_session, shop["ids"]["tablet_id"], "3.35")
    r = await _sale(
        shop,
        [
            {
                "barcode": shop["ids"]["barcode"],
                "packaging_id": shop["ids"]["tablet_id"],
                "quantity": "1.5",
            }
        ],
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["total"] == "5.03", data
    # VAT came out of the gross and the two add back to it exactly.
    assert Decimal(data["subtotal"]) + Decimal(data["tax_amount"]) == Decimal(data["total"])
    assert Decimal(data["tax_amount"]) == Decimal("0.62")  # 5.03*14/114 = 0.6177

    row = (
        await db_session.execute(
            text(
                "SELECT line_total, tax_amount FROM invoice_items "
                "WHERE invoice_id = CAST(:i AS uuid)"
            ).bindparams(i=data["invoice_id"])
        )
    ).first()
    assert row is not None
    assert row[0] == Decimal("5.03")
    assert row[1] == Decimal("0.62")


async def test_invoice_tax_is_the_sum_of_line_taxes(shop) -> None:  # type: ignore[no-untyped-def]
    """Two tiny lines: the invoice carries the per-line sum, not the single-shot figure."""
    r = await _sale(
        shop,
        [
            {
                "barcode": shop["ids"]["barcode"],
                "packaging_id": shop["ids"]["tablet_id"],
                "quantity": "0.1",
            },
            {
                "barcode": shop["ids"]["barcode"],
                "packaging_id": shop["ids"]["tablet_id"],
                "quantity": "0.1",
            },
        ],
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    tax = Decimal(data["tax_amount"])
    total = Decimal(data["total"])
    # Each 0.35 line carries 0.04 of VAT; the sum is 0.08, while extracting from
    # the 0.70 total in one shot would give 0.09.
    assert total == Decimal("0.70"), data
    assert tax == Decimal("0.08"), data
    assert Decimal(data["subtotal"]) == total - tax


async def test_discounted_return_reverses_the_tax_to_the_piastre(shop, db_session) -> None:  # type: ignore[no-untyped-def]
    """Discount, then a full return: the credit note's VAT must equal the invoice's."""
    sale = await _sale(
        shop,
        [
            {
                "barcode": shop["ids"]["barcode"],
                "packaging_id": shop["ids"]["strip_id"],
                "quantity": "4",
            }
        ],
        discount_percent="10",
        payments=[{"method": "cash"}],
    )
    assert sale.status_code == 200, sale.text
    inv = sale.json()["data"]
    inv_total = Decimal(inv["total"])
    inv_tax = Decimal(inv["tax_amount"])
    assert inv_total == Decimal("108.00"), inv  # 4 x 30.00 less 10%
    assert inv_tax == Decimal("13.26")  # 108.00 * 14/114

    item = (
        await db_session.execute(
            text(
                "SELECT id, quantity FROM invoice_items WHERE invoice_id = CAST(:i AS uuid)"
            ).bindparams(i=inv["invoice_id"])
        )
    ).first()
    assert item is not None

    ret = await shop["client"].post(
        "/api/v1/returns",
        headers={"X-CSRF-Token": shop["csrf"]},
        json={
            "original_invoice_id": inv["invoice_id"],
            "lines": [{"invoice_item_id": str(item[0]), "quantity": "4", "condition": "sound"}],
            "refund_method": "cash",
            "idempotency_key": f"ret-{uuid.uuid4().hex[:10]}",
        },
    )
    assert ret.status_code == 200, ret.text
    ret_data = ret.json()["data"]
    ret_id = ret_data.get("id") or ret_data.get("return_id")

    note = (
        await db_session.execute(
            text(
                "SELECT subtotal, tax_amount, total FROM returns WHERE id = CAST(:i AS uuid)"
            ).bindparams(i=ret_id)
        )
    ).first()
    assert note is not None
    assert note[1] == inv_tax, (note, inv_tax)
    assert note[2] == inv_total, (note, inv_total)
    assert note[0] == inv_total - inv_tax


async def test_sub_piastre_selling_price_is_refused_at_input(client, db_session) -> None:  # type: ignore[no-untyped-def]
    """A price below one piastre cannot be charged, so it is refused where it is typed."""
    from pharmaos_api.models import Branch

    branch = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(branch)
    await db_session.commit()
    user, pw = await _seed_user(db_session, "super_admin", branch.id)
    csrf = await _login(client, user.username, pw)
    unit = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('قرص') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = (
        await client.post(
            "/api/v1/medications",
            headers={"X-CSRF-Token": csrf},
            json={"trade_name": f"Sub-piastre {uuid.uuid4().hex[:6]}"},
        )
    ).json()["data"]

    body = {
        "levels": [
            {
                "level": 3,
                "unit_id": str(unit),
                "name_ar": "قرص",
                "qty_in_parent": "10",
                "selling_price": "0.3335",
                "is_sellable": True,
                "is_default_sale": True,
            }
        ],
        "price_source": "manual",
    }
    refused = await client.put(
        f"/api/v1/medications/{med['id']}/packaging",
        headers={"X-CSRF-Token": csrf},
        json=body,
    )
    assert refused.status_code == 422, refused.text
    refusal = refused.text.lower()
    # The refusal has to tell the person what to do instead, and it must not echo
    # the value they typed back at them (the API never reflects input).
    assert "piastre" in refusal
    assert "smallest unit" in refusal
    assert "0.3335" not in refused.text

    # A whole-piastre price on the same payload still goes through.
    body["levels"][0]["selling_price"] = "0.33"
    accepted = await client.put(
        f"/api/v1/medications/{med['id']}/packaging",
        headers={"X-CSRF-Token": csrf},
        json=body,
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["data"][0]["selling_price"] == "0.33"
