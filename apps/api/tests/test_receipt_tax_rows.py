"""What the paper prints for tax: one row for a taxable sale, two for a mixed basket.

Medicines are EXEMPT from VAT in Egypt rather than zero-rated, so a basket with a taxable
line and an exempt line is the ordinary case at a pharmacy counter, not the exotic one. The
customer's receipt has to show both rows or it misstates the tax: a single "معفى" row over a
basket that included VAT is a false statement on a document a customer keeps.

This is asserted on the rendered line stream rather than on raw bytes - the same instrument
the printer matrix uses - so it fails on what the paper says, not on how it is encoded.
"""

from __future__ import annotations

from decimal import Decimal

from pharmaos_api.printing import escpos


def _render(rates: list[tuple[Decimal, Decimal]]) -> list[str]:
    data = escpos.ReceiptData(
        pharmacy_name="صيدلية الاختبار",
        branch_name="فرع",
        invoice_number="INV-TAX-1",
        created_at_display="2026-12-18 10:00",
        lines=[
            escpos.ReceiptLine(
                line_no=1,
                name="دواء",
                quantity=Decimal(1),
                unit_name="شريط",
                line_total=Decimal("10.00"),
            )
        ],
        subtotal=Decimal("10.00"),
        discount=Decimal("0.00"),
        total=Decimal("10.00"),
        currency_symbol="ج.م",
        thank_you_message="شكراً",
        tax=Decimal("0.00"),
        tax_breakdown=rates,
    )
    rendered = escpos.render_receipt(data)
    return [line.text for line in rendered.lines if "ض.ق.م" in line.text or "معفى" in line.text]


def test_a_taxable_only_sale_prints_one_tax_row() -> None:
    rows = _render([(Decimal("14"), Decimal("1.40"))])
    assert len(rows) == 1, rows
    assert "14%" in rows[0]


def test_a_mixed_basket_prints_the_taxable_row_and_the_exempt_one() -> None:
    """The ordinary pharmacy basket: a taxable line beside an exempt medicine."""
    rows = _render([(Decimal("14"), Decimal("1.40")), (Decimal("0"), Decimal("0.00"))])
    assert len(rows) == 2, rows
    assert "14%" in rows[0]
    assert "معفى" in rows[1]


def test_an_exempt_only_sale_prints_one_exempt_row() -> None:
    rows = _render([(Decimal("0"), Decimal("0.00"))])
    assert len(rows) == 1, rows
    assert "معفى" in rows[0]
