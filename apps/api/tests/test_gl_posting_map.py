"""The golden entries: what a sale, an expense and a write-off post, stated before anything posts.

Plan row FIN-B06. Its acceptance is that every document family has its debit and credit named BEFORE
the code, and that a golden entry fixes each one. These tests are that record: the figures below are
the ones an accountant checks by hand, and a change to the map that moves a figure fails here rather
than in a month-end reconciliation three weeks later.

THE FOUR THINGS THEY PIN, each one a way a pharmacy ledger goes wrong:

  * VAT is not revenue - the tax is owed, not earned;
  * the cost of the units sold is its own entry, at the cost frozen on the movement;
  * a discount is a debit to its own account, so gross sales stay gross;
  * the payment method decides the debit, and an unmapped method is refused rather than posted to
    cash.
"""

from decimal import Decimal

import pytest

from pharmaos_api.services.gl_postings import (
    BANK,
    CASH,
    COGS,
    INVENTORY,
    RECEIVABLE,
    SALES,
    SALES_DISCOUNT,
    VAT_OUTPUT,
    SaleFigures,
    families_without_a_rule,
    lines_for_expense,
    lines_for_sale,
    lines_for_stock_loss,
)
from pharmaos_api.services.gl_service import check_lines


def _sides(lines) -> dict[str, Decimal]:
    """account -> signed amount (debit positive), which is what a person reads off an entry."""
    out: dict[str, Decimal] = {}
    for line in lines:
        out[line.account_code] = out.get(line.account_code, Decimal(0)) + line.debit - line.credit
    return out


def test_a_cash_sale_posts_vat_and_cost_separately():
    """THE GOLDEN ENTRY. 125.50 taken, 15.50 of it tax, 110.00 of revenue, 100.00 of cost."""
    figures = SaleFigures(
        total=Decimal("125.50"),
        tax=Decimal("15.50"),
        subtotal=Decimal("110.00"),
        cost_of_goods=Decimal("100.00"),
        payments={"cash": Decimal("125.50")},
    )
    lines = lines_for_sale(figures)

    check_lines(lines)  # the ledger's own balance rule, on the map's output
    sides = _sides(lines)
    assert sides[CASH] == Decimal("125.5000"), sides
    assert sides[SALES] == Decimal("-110.0000"), sides
    assert sides[VAT_OUTPUT] == Decimal("-15.5000"), sides
    assert sides[COGS] == Decimal("100.0000"), sides
    assert sides[INVENTORY] == Decimal("-100.0000"), sides
    # AND THE TAX IS NOT IN THE REVENUE: the two lines are separate claims.
    assert sides[SALES] + sides[VAT_OUTPUT] == Decimal("-125.5000")


def test_a_split_payment_debits_each_method_and_a_remainder_goes_to_the_customer():
    """A card and cash sale with an unpaid balance: three debits, not one "cash" line."""
    figures = SaleFigures(
        total=Decimal("300.00"),
        tax=Decimal("0.00"),
        subtotal=Decimal("300.00"),
        payments={"cash": Decimal("100.00"), "card": Decimal("150.00")},
    )
    sides = _sides(lines_for_sale(figures))
    assert sides[CASH] == Decimal("100.0000"), sides
    assert sides[BANK] == Decimal("150.0000"), sides
    assert sides[RECEIVABLE] == Decimal("50.0000"), sides
    assert sides[SALES] == Decimal("-300.0000"), sides


def test_a_discount_is_its_own_account_and_gross_sales_stay_gross():
    """A 20.00 discount on 120.00 of goods: sales is 120.00, the discount is 20.00 of its own."""
    figures = SaleFigures(
        total=Decimal("100.00"),
        tax=Decimal("0.00"),
        subtotal=Decimal("120.00"),
        discount=Decimal("20.00"),
        payments={"cash": Decimal("100.00")},
    )
    sides = _sides(lines_for_sale(figures))
    assert sides[SALES] == Decimal("-120.0000"), sides
    assert sides[SALES_DISCOUNT] == Decimal("20.0000"), sides
    assert sides[CASH] == Decimal("100.0000"), sides
    check_lines(lines_for_sale(figures))


def test_an_unmapped_payment_method_is_refused_rather_than_posted_to_cash():
    """A method nobody mapped is a refusal, not a guess about where the money went."""
    figures = SaleFigures(
        total=Decimal("10.00"),
        tax=Decimal("0.00"),
        subtotal=Decimal("10.00"),
        payments={"crypto": Decimal("10.00")},
    )
    with pytest.raises(ValueError) as refusal:
        lines_for_sale(figures)
    assert "no posting account for payment method 'crypto'" in str(refusal.value)


def test_a_sale_with_no_cost_line_is_not_given_one():
    """No frozen cost means no cost entry - the map does not invent a figure for it."""
    figures = SaleFigures(
        total=Decimal("50.00"),
        tax=Decimal("0.00"),
        subtotal=Decimal("50.00"),
        cost_of_goods=Decimal("0"),
        payments={"cash": Decimal("50.00")},
    )
    sides = _sides(lines_for_sale(figures))
    assert COGS not in sides and INVENTORY not in sides, sides


def test_an_expense_and_a_write_off_post_to_their_own_accounts():
    """The two simpler families, so the map is not only tested where it is interesting."""
    expense = lines_for_expense(
        amount=Decimal("250.00"), method="bank_transfer", category_account="6201"
    )
    check_lines(expense)
    assert _sides(expense) == {"6201": Decimal("250.0000"), BANK: Decimal("-250.0000")}

    loss = lines_for_stock_loss(cost=Decimal("37.25"), batch_note="batch B-77 expired")
    check_lines(loss)
    assert _sides(loss) == {
        "5301": Decimal("37.2500"),
        INVENTORY: Decimal("-37.2500"),
    }


def test_every_family_the_plan_names_has_a_rule():
    """FIN-B06's acceptance: a family with no rule is a document that cannot post."""
    missing = families_without_a_rule()
    assert missing == [], f"these document families have no posting rule: {missing}"
