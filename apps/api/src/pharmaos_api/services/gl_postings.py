"""Where every document family posts, decided before the code that posts it.

Plan row FIN-B06. The acceptance is in the plan's own words: every source has its debit and its
credit (or several) NAMED BEFORE THE CODE, and a golden-entry test fixes each one. That order is the
point: a posting rule written while wiring a service is a rule shaped by whatever the service
happened to hold, and the second document family then copies it with one account wrong.

WHAT THIS FILE IS. A declarative map from a document family to the accounts its entry touches, and
the functions that turn a document's figures into lines. Nothing here writes to the database, and
nothing here is called by a sale yet: this is the map and its golden entries, which is what the row
asks for first. Wiring a family is the row after it, and it will change the service, not this file.

THE FOUR RULES THE MAP OBEYS, each one a way a pharmacy ledger usually goes wrong:

  * VAT IS NOT REVENUE. A sale of 125.50 with 15.50 of VAT is 110.00 of revenue and 15.50 owed to
    the tax authority. A map that credits the gross to sales overstates income by the tax and makes
    the tax report a subtraction nobody reconciles.
  * THE COST IS AN ENTRY, NOT A REPORT. A sale moves stock at its frozen unit cost: debit cost of
    sales, credit inventory. Without that pair the gross profit on the P&L is the selling price.
  * A DISCOUNT IS NOT A NEGATIVE SALE. It reduces revenue on its own account (4401), so the sales
    figure a manager reads is gross sales and the discount is visible as a decision.
  * A PAYMENT METHOD DECIDES THE DEBIT, NOT THE TILL. Cash lands in the drawer's account, a card in
    the bank, a wallet in the wallet account, and credit on the customer. One "cash" account for all
    four is how a bank reconciliation becomes impossible.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from pharmaos_api.services.gl_service import GlLine

# ---------------------------------------------------------------------------
# The account codes. One place, so a renumbering is one edit and the tests name what they expect.
# ---------------------------------------------------------------------------
CASH = "1101"
BANK = "1102"
WALLET = "1103"
INVENTORY = "1201"
RECEIVABLE = "1301"
VAT_INPUT = "1501"
PAYABLE = "2101"
VAT_OUTPUT = "2201"
SALARIES_PAYABLE = "2301"
CAPITAL = "3101"
SALES = "4101"
SALES_DISCOUNT = "4401"
SALES_RETURNS = "4402"
COGS = "5101"
STOCK_COUNT = "5201"
DAMAGE_LOSS = "5301"
EXPENSES = "6701"
PAYMENT_FEES = "6801"
DEPRECIATION = "6901"

#: Which account a payment method debits. A method that is not here is refused rather than posted to
#: cash: "we do not know where the money went" is not an entry.
PAYMENT_ACCOUNTS: Mapping[str, str] = {
    "cash": CASH,
    "card": BANK,
    "bank_transfer": BANK,
    "wallet": WALLET,
    "credit": RECEIVABLE,
}


@dataclass(frozen=True)
class PostingRule:
    """One document family's accounts, named as roles so a reader can check the shape."""

    family: str
    debit_roles: tuple[str, ...]
    credit_roles: tuple[str, ...]
    note: str = ""


#: THE MAP. Every family the plan names in FIN-B06, with the sides it touches. A family missing from
#: here is a family that cannot post, which is a gap a reader can see rather than one that posts to
#: the wrong account quietly.
POSTING_RULES: Mapping[str, PostingRule] = {
    "sale": PostingRule(
        "sale",
        ("payment account by method", "cost of sales"),
        ("sales revenue", "VAT output", "sales discount (if any)", "inventory"),
        "One entry for the money and one for the stock movement; both in the sale's transaction.",
    ),
    "sale_return": PostingRule(
        "sale_return",
        ("sales returns", "VAT output (reversed)", "inventory"),
        ("payment account by method", "cost of sales (reversed)"),
        "The mirror of a sale: revenue and VAT come back, stock returns at the cost it left at.",
    ),
    "purchase": PostingRule(
        "purchase",
        ("inventory", "VAT input"),
        ("supplier payable",),
        "Input VAT is an asset until it is netted against output VAT on the return.",
    ),
    "supplier_payment": PostingRule(
        "supplier_payment",
        ("supplier payable",),
        ("cash or bank by method",),
    ),
    "customer_collection": PostingRule(
        "customer_collection",
        ("cash or bank by method",),
        ("customer receivable",),
    ),
    "expense": PostingRule(
        "expense", ("expense account by category",), ("cash or bank by method",)
    ),
    "stock_loss": PostingRule(
        "stock_loss",
        ("damage and expiry losses",),
        ("inventory",),
        "At the batch's own unit cost, which is why the cost has to be frozen on the movement.",
    ),
    "stock_count_difference": PostingRule(
        "stock_count_difference", ("stock count differences",), ("inventory",)
    ),
    "drawer_variance": PostingRule(
        "drawer_variance",
        ("cash over and short",),
        ("cash",),
        "A shortage debits the loss account and credits the drawer, never edits the day's takings.",
    ),
    "branch_transfer": PostingRule(
        "branch_transfer",
        ("inventory (receiving branch)",),
        ("inventory (sending branch)",),
        "Same account, two branches: the dimension is what separates them, not a second account.",
    ),
    "payroll": PostingRule(
        "payroll", ("salaries and wages",), ("salaries payable", "cash or bank on payment")
    ),
    "fixed_asset": PostingRule("fixed_asset", ("equipment or furniture",), ("cash or bank",)),
    "depreciation": PostingRule(
        "depreciation", ("depreciation expense",), ("accumulated depreciation",)
    ),
}


@dataclass
class SaleFigures:
    """What a sale's posting needs, taken from the invoice rather than re-derived from the cart.

    The caller passes the invoice's own frozen figures - subtotal, discount, tax, total, and the
    cost of the units sold - so the entry cannot disagree with the document a customer is holding.
    """

    total: Decimal
    tax: Decimal
    subtotal: Decimal
    discount: Decimal = Decimal(0)
    cost_of_goods: Decimal = Decimal(0)
    payments: Mapping[str, Decimal] = field(default_factory=dict)
    invoice_id: uuid.UUID | None = None


def _d(value: Decimal | int | str) -> Decimal:
    return Decimal(value).quantize(Decimal("0.0001"))


def lines_for_sale(figures: SaleFigures) -> list[GlLine]:
    """The two entries a sale makes, as one list of lines that balances.

    A CASH SALE OF 125.50 WITH 15.50 VAT AND 100.00 OF COST:

        debit  1101 cash            125.50
        credit 4101 sales           110.00
        credit 2201 VAT output       15.50
        debit  5101 cost of sales   100.00
        credit 1201 inventory       100.00

    The two entries are returned together because they belong to one transaction: a sale that books
    the money and not the stock is a sale whose gross profit is the selling price.
    """
    lines: list[GlLine] = []
    collected = sum(figures.payments.values(), Decimal(0))
    if figures.payments:
        for method, amount in figures.payments.items():
            if amount <= 0:
                continue
            account = PAYMENT_ACCOUNTS.get(method)
            if account is None:
                raise ValueError(
                    f"no posting account for payment method {method!r}; known methods are "
                    f"{', '.join(sorted(PAYMENT_ACCOUNTS))}. A method that is not mapped is not "
                    "posted to cash: 'we do not know where the money went' is not an entry"
                )
            lines.append(GlLine(account, debit=_d(amount), description=f"sale paid by {method}"))
        shortfall = _d(figures.total) - _d(collected)
        if shortfall > 0:
            # THE REMAINDER IS CREDIT, and it goes to the customer rather than to a payment method
            # that was never used.
            lines.append(
                GlLine(RECEIVABLE, debit=shortfall, description="sale on credit (unpaid balance)")
            )
    else:
        lines.append(GlLine(RECEIVABLE, debit=_d(figures.total), description="sale on credit"))

    net_sales = _d(figures.subtotal) - _d(figures.discount)
    if _d(figures.discount) > 0:
        lines.append(
            GlLine(SALES_DISCOUNT, debit=_d(figures.discount), description="discount given")
        )
        lines.append(GlLine(SALES, credit=_d(figures.subtotal), description="gross sales"))
    else:
        lines.append(GlLine(SALES, credit=net_sales, description="sales"))
    if _d(figures.tax) > 0:
        lines.append(GlLine(VAT_OUTPUT, credit=_d(figures.tax), description="output VAT"))

    if _d(figures.cost_of_goods) > 0:
        lines.append(
            GlLine(COGS, debit=_d(figures.cost_of_goods), description="cost of the units sold")
        )
        lines.append(
            GlLine(INVENTORY, credit=_d(figures.cost_of_goods), description="stock left the shelf")
        )
    return lines


def lines_for_expense(*, amount: Decimal, method: str, category_account: str) -> list[GlLine]:
    """An expense: the category it belongs to, and where the money came from."""
    account = PAYMENT_ACCOUNTS.get(method)
    if account is None:
        raise ValueError(f"no posting account for payment method {method!r}")
    return [
        GlLine(category_account, debit=_d(amount), description="expense"),
        GlLine(account, credit=_d(amount), description=f"paid by {method}"),
    ]


def lines_for_stock_loss(*, cost: Decimal, batch_note: str = "") -> list[GlLine]:
    """Damage or expiry, at the batch's own cost - the reason the movement freezes a unit cost."""
    return [
        GlLine(DAMAGE_LOSS, debit=_d(cost), description=batch_note or "damaged or expired stock"),
        GlLine(INVENTORY, credit=_d(cost), description="stock written off"),
    ]


def families_without_a_rule() -> Sequence[str]:
    """The families the plan names that this map does not cover, as a list a test can assert.

    Empty today, and it stays empty or a test fails: a family with no rule is a document that cannot
    post, and the plan's acceptance is that every one of them has its sides named.
    """
    planned = {
        "sale",
        "sale_return",
        "purchase",
        "supplier_payment",
        "customer_collection",
        "expense",
        "stock_loss",
        "drawer_variance",
        "branch_transfer",
        "payroll",
        "fixed_asset",
    }
    return sorted(planned - set(POSTING_RULES))
