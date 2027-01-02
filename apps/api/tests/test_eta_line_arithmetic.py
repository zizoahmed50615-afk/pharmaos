"""The VAT line: net + tax is the price the customer paid, exactly, for taxable and exempt alike.

Patch 20. The document used to treat the tax-inclusive retail price as the net, so a taxable line
reached the authority saying net 50.00, tax 6.14, total 50.00 - a VAT declaration that does not add
up. It stayed invisible because the enrollment gate refused every sale before a document existed,
and because medicines are VAT-exempt in Egypt: on an exempt line net == retail and the arithmetic
passes by coincidence. A taxable item is the only thing that exposes it, so every case here is a
taxable one except where the test is about the exempt case.

Two things these tests hold that the identity alone does not: * the tax is the REMAINDER of the
split, not a second rounding - 99.99 at 14% must be 87.71 + 12.28, where rounding 14% of 87.71
independently gives 12.28 only by luck; * a line whose net does not add up still fails. If the
adapter ever starts deriving the net itself, the guard becomes a tautology and the last test here is
the one that would stop noticing.

ETA's schema (sdk.invoicing.eta.gov.eg/documents/receipt-v1-2/, ItemData): unitPrice is the "cost
per quantity of the product", netSale is the line "after applying discount", total is the line
"after adding all pricing items, taxes, removing discounts".
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from pharmaos_api.services.compliance import ereceipt_service, eta_adapter

SUBTYPE = "V003"


def _document(**line: object) -> dict:
    built = ereceipt_service._line(
        item_code=("6221000000001", "GS1"),
        description="صنف",
        unit="علبة",
        unit_level=1,
        quantity=line.pop("quantity", "1"),
        unit_price=line.pop("unit_price", "50.00"),
        tax_rate=line.pop("tax_rate", "14"),
        tax_amount=line.pop("tax_amount", "6.14"),
        line_total=line.pop("line_total", "50.00"),
        **line,
    )
    return eta_adapter._line_document(1, built, SUBTYPE, True)


def test_a_taxable_line_splits_the_retail_price_into_net_and_tax() -> None:
    doc = _document()
    net, tax, total = doc["netSale"], doc["taxableItems"][0]["amount"], doc["total"]
    assert (net, tax, total) == (Decimal("43.86"), Decimal("6.14"), Decimal("50.00"))
    assert net + tax == total
    assert doc["unitPrice"] == Decimal("43.86")
    assert doc["totalSale"] == net
    assert doc["taxableItems"][0]["rate"] == Decimal("14")


def test_the_tax_is_the_remainder_so_awkward_amounts_still_add_up() -> None:
    """50.00 splits cleanly at 14%; 99.99 does not, and that is the case a separate rounding breaks."""  # noqa: E501 - string or docstring content that must stay character-for-character; wrapping it would change the value
    doc = _document(unit_price="99.99", line_total="99.99", tax_amount="12.28")
    net, tax, total = doc["netSale"], doc["taxableItems"][0]["amount"], doc["total"]
    assert (net, tax) == (Decimal("87.71"), Decimal("12.28"))
    assert net + tax == total == Decimal("99.99")


def test_a_multi_unit_line_keeps_its_money_exact_and_its_unit_price_rounded() -> None:
    """Three units at 300.00: no finite unitPrice multiplies back to the cent, so the money fields
    are the truth and unitPrice is the per-unit figure at four decimals."""
    doc = _document(quantity="3", unit_price="100.00", line_total="300.00", tax_amount="36.84")
    net, tax, total = doc["netSale"], doc["taxableItems"][0]["amount"], doc["total"]
    assert (net, tax, total) == (Decimal("263.16"), Decimal("36.84"), Decimal("300.00"))
    assert net + tax == total
    assert doc["unitPrice"] == Decimal("87.7200")
    assert doc["quantity"] * doc["unitPrice"] == Decimal("263.1600")
    assert doc["totalSale"] == net


def test_an_exempt_line_is_a_no_op_split() -> None:
    """Medicines are the pharmacy's main business: net is the retail price and the tax is zero."""
    doc = _document(tax_rate="0", tax_amount="0.00")
    assert doc["netSale"] == Decimal("50.00")
    assert doc["total"] == Decimal("50.00")
    assert doc["unitPrice"] == Decimal("50.00")
    assert doc["taxableItems"][0]["amount"] == Decimal("0.00")


def test_a_caller_that_hands_over_a_net_that_does_not_add_up_is_still_refused() -> None:
    """The guard has teeth because the net is the caller's. This is the test that fails if anyone
    'simplifies' the adapter into deriving the net from the total it is about to check."""
    broken = {
        "description": "صنف",
        "item_code": "6221000000001",
        "code_type": "GS1",
        "unit_type": "EA",
        "quantity": "1",
        "unit_price": "50.00",
        "unit_price_net": "50.00",
        "net_total": "50.00",
        "tax_rate": "14",
        "tax_amount": "6.14",
        "line_total": "50.00",
    }
    with pytest.raises(eta_adapter.EtaAdapterError) as caught:
        eta_adapter._line_document(1, broken, SUBTYPE, True)
    assert "does not add up" in str(caught.value)


# ------------------- half a piastre: the rule, not the tolerance -------------------


def test_a_net_computed_here_rounds_half_up_like_every_other_money_amount() -> None:
    """The fallback net (`quantity * unit_price` when the caller sends no net_total) is a
    money amount, so it follows docs/money-rounding.md: half-up. 1.5 at 3.35 is 5.025
    exactly, and the line below only adds up when that becomes 5.03.

    It relied on the interpreter default, half-even, which makes the net 5.02 and the
    line 5.72 against a total of 5.73 - so the adapter refused a receipt that was
    arithmetically right, and named the wrong number in the refusal.
    """
    line = {
        "description": "صنف",
        "item_code": "6221000000001",
        "code_type": "GS1",
        "unit_type": "EA",
        "quantity": "1.5",
        "unit_price": "3.35",
        "tax_rate": "14",
        "tax_amount": "0.70",
        "line_total": "5.73",
    }
    doc = eta_adapter._line_document(1, line, SUBTYPE, True)
    assert doc["netSale"] == Decimal("5.03")


def test_the_refused_tax_expectation_names_the_half_up_figure() -> None:
    """10% of 5.05 is 0.505, and the half-up answer is 0.51.

    The 0.01 tolerance means half-even versus half-up can never decide pass or fail on
    its own - they differ by exactly one piastre - so the only place the difference shows
    is the number the refusal reports. It reported the half-even one, which is a number
    the till would never print.
    """
    line = {
        "description": "صنف",
        "item_code": "6221000000001",
        "code_type": "GS1",
        "unit_type": "EA",
        "quantity": "1",
        "unit_price": "5.05",
        "unit_price_net": "5.05",
        "net_total": "5.05",
        "tax_rate": "10",
        "tax_amount": "0.53",
        "line_total": "5.58",
    }
    with pytest.raises(eta_adapter.EtaAdapterError) as caught:
        eta_adapter._line_document(1, line, SUBTYPE, True)
    message = str(caught.value)
    assert "0.51" in message
    assert "0.50" not in message
