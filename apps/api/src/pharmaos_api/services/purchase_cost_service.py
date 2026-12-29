"""What a purchase line cost, and what the pharmacy owes for it.

THE ONE PLACE THIS ARITHMETIC LIVES. Every figure below is computed here and nowhere else, so a
report, a receiving screen and the batch price cannot disagree about what a delivery cost.

THE TWO FIGURES, which is the whole point of this module. A distributor's invoice and the cost of
the stock that arrived are not the same number once a line carries a bonus, a discount or freight,
and the product needs both:

    payable                = unit_cost x quantity - discount_amount + freight_amount
    sellable_quantity      = quantity + bonus_quantity            (at the line's packaging level)
    cost per smallest unit = payable / (sellable_quantity x pack_factor)

`payable` is money owed. It must equal what the distributor will invoice, so bonus units add
nothing to it (they are free) and a discount comes off it while freight is added to it.

`cost per smallest unit` is the cost basis: the same money divided by the units that money bought,
bonus included. A "10 + 2" therefore leaves the payable at ten units' price and drops the cost of
each of the twelve units that are now on the shelf.

WHY BOTH ARE RIGHT AND NEITHER IS DERIVED FROM THE OTHER. The payable is the debt and the batch
price is the cost of goods sold; deriving one from the other would let a rounding decision in the
price column move the money owed. The only link between them is that the batch written at receipt
carries `sellable_quantity x pack_factor` units at the cost per smallest unit, so the stock value
written equals the payable. That identity is asserted in the tests, not assumed here: the price is
quantized to the column's four decimals, so a batch's value can differ from its payable by less
than a piastre per sellable unit, and the payable is the authoritative figure.

WHAT IS NOT INCLUDED. Per-line tax is not in this arithmetic: purchase tax is not modelled on a line
yet (purchase_orders.tax_amount exists and is wired in the VAT milestone), and inventing a term here
would make the payable disagree with an invoice that carries VAT on its own total. When that lands,
it joins `payable` as one more addition and this docstring is where a reader finds out.

WHAT THIS IS NOT. It is not an offer comparison. A quote per supplier per item, comparable before
ordering, is a different table; this reads one delivery that has already happened.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from pharmaos_api import money

#: Cost per smallest unit keeps the four decimals of medication_batches.purchase_price
#: (20261202000100), so the price written at receipt needs no second rounding rule.
COST_QUANT = Decimal("0.0001")
_ZERO = Decimal("0")


@dataclass(frozen=True)
class LineCost:
    """One receipt line's money, before anything is written.

    Frozen because every field is a decision already made: the caller either uses these figures or
    computes them again from the same inputs, and a mutable one invites a "just nudge the payable".
    """

    gross: Decimal
    discount: Decimal
    freight: Decimal
    payable: Decimal
    paid_quantity: Decimal
    bonus_quantity: Decimal
    cost_per_smallest_unit: Decimal

    @property
    def sellable_quantity(self) -> Decimal:
        """Paid plus free units at the line's packaging level: what goes on the shelf."""
        return self.paid_quantity + self.bonus_quantity


def discount_from_percent(gross: Decimal, percent: Decimal) -> Decimal:
    """The money a quoted percentage takes off a gross amount, half-up to the piastre.

    The percent is how a supplier states a term ("5% on this line"); the money is what the payable
    and the cost basis use, and docs/money-rounding.md is the rounding rule for money.
    """
    if percent < _ZERO or percent > Decimal("100"):
        raise ValueError("a discount percent must be between 0 and 100")
    return money.to_piastre(Decimal(gross) * Decimal(percent) / Decimal("100"))


def assess_line(
    *,
    unit_cost: Decimal,
    quantity: Decimal,
    pack_factor: Decimal,
    bonus_quantity: Decimal = _ZERO,
    discount_amount: Decimal = _ZERO,
    freight_amount: Decimal = _ZERO,
) -> LineCost:
    """Everything one receipt line costs, from the figures the operator recorded.

    `unit_cost` is the line's own price at its ordered packaging level, `quantity` the PAID units at
    that level, `bonus_quantity` the free ones, and `pack_factor` the smallest units inside one unit
    of that level (catalog_service.smallest_unit_factor). Raises ValueError on a combination that
    cannot be true rather than producing a figure somebody would later read as a fact: the service
    turns each of these into a 422 naming the line before anything is written.
    """
    unit_cost = Decimal(unit_cost)
    quantity = Decimal(quantity)
    bonus_quantity = Decimal(bonus_quantity)
    discount = Decimal(discount_amount)
    freight = Decimal(freight_amount)
    pack_factor = Decimal(pack_factor)

    if unit_cost < _ZERO:
        raise ValueError("a unit cost cannot be negative")
    if quantity <= _ZERO:
        raise ValueError("a receipt line must receive at least one paid unit")
    if bonus_quantity < _ZERO:
        raise ValueError("bonus units cannot be negative")
    if discount < _ZERO:
        raise ValueError("a discount cannot be negative")
    if freight < _ZERO:
        raise ValueError("freight cannot be negative")
    if pack_factor <= _ZERO:
        raise ValueError("the packaging factor must be positive")

    gross = money.to_piastre(unit_cost * quantity)
    if discount > gross:
        raise ValueError(
            "a discount cannot be larger than the line it discounts: "
            f"{discount} off {gross} of goods would make the supplier owe the pharmacy for them"
        )

    payable = money.to_piastre(gross - discount + freight)
    sellable_quantity = quantity + bonus_quantity
    cost = (payable / (sellable_quantity * pack_factor)).quantize(
        COST_QUANT, rounding=ROUND_HALF_UP
    )
    return LineCost(
        gross=gross,
        discount=discount,
        freight=freight,
        payable=payable,
        paid_quantity=quantity,
        bonus_quantity=bonus_quantity,
        cost_per_smallest_unit=cost,
    )
