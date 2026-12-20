"""The product's money rule: every amount is a whole number of piastres.

Egypt's pound has no unit below the piastre (1/100 EGP), so every amount this
system stores, prints or sends to the ETA is a multiple of 0.01, and the one
rounding rule for producing that amount is HALF-UP. docs/money-rounding.md is
the written rule; this module is the only implementation of it.

Why HALF-UP and not the interpreter default: Python's `Decimal.quantize` uses
the context rounding, which is ROUND_HALF_EVEN. A bare `.quantize(Decimal("0.01"))`
therefore rounds 5.025 to 5.02 while a VAT split in the same request rounds
5.025 to 5.03 — the same sale, two answers. Half-even is a banker's rule for
summing many numbers, not the rule an Egyptian till receipt follows; half-up is
what a cashier, an accountant and the printed total all expect. Every money
quantize in the codebase names ROUND_HALF_UP explicitly for that reason.

Quantities are NOT money: a quantity may carry three decimals (a third of a
pack), and quantity rounding keeps its own explicit precision. Cost per smallest
unit may carry four decimals because it is derived by dividing a pack price.
"""

from decimal import ROUND_HALF_UP, Decimal

PIATRE = Decimal("0.01")

__all__ = ["PIATRE", "is_whole_piastre", "require_whole_piastre", "to_piastre"]


def to_piastre(amount: Decimal) -> Decimal:
    """Round a computed amount to the piastre, half-up.

    Use for every amount that will be stored, printed or totalled. Do not use it
    on a quantity or on a per-smallest-unit cost.
    """
    return amount.quantize(PIATRE, rounding=ROUND_HALF_UP)


def is_whole_piastre(amount: Decimal) -> bool:
    """True when the amount is exactly representable in piastres."""
    return amount == to_piastre(amount)


def require_whole_piastre(value: Decimal | None, *, field: str) -> Decimal | None:
    """Validate a price a human entered: it must be a whole number of piastres.

    Refusing at input is the only place this can be refused safely. The price
    columns are NUMERIC(12,2), so Postgres would round a sub-piastre price on
    insert without telling anyone: 0.3335 would be stored as 0.33 and every
    later sale, valuation and report would be built on a price nobody entered.

    Raises ValueError (a pydantic validator turns it into a 422) naming the
    field and what to do instead.
    """
    if value is None:
        return None
    if not is_whole_piastre(value):
        raise ValueError(
            f"{field} must be a whole number of piastres (at most 2 decimal places). "
            "A price below one piastre cannot be charged or printed: price the "
            "smallest unit you actually sell (for example the tablet, not one tenth "
            "of a strip), or round the pack price so that dividing it gives whole "
            "piastres."
        )
    return to_piastre(value)
