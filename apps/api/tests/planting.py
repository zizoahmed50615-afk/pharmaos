"""A plant: a checked-in mutation of the product, applied in memory for exactly one run.

WHY THIS EXISTS. TESTING-STANDARD.md section 1 names the hole: "Enforced by, for the API suite:
nothing. There is no plant mechanism for a pytest test." Every red-on-defect run in this tree has
been a person editing an expectation by hand, which means no reader can reproduce it and no gate
can check it. A test nobody has watched fail is a test whose assertions may be unreachable,
inverted, or comparing a value with itself.

WHAT A PLANT IS HERE. One entry in PLANTS: an id, the roadmap row it serves, the defect a person
would name, and a function that mutates the PRODUCT in memory through pytest's MonkeyPatch. It
never touches a file on disk, so there is nothing to leave behind:

  * the mutation lives in one process and is undone in pytest_unconfigure;
  * a crash cannot leave a planted tree, because the tree was never planted - only the imported
    modules of that one process were;
  * the next run starts from the source on disk, whatever the previous run did.

The counterpart is tests/plant_plugin.py (which applies one plant when PHARMAOS_PLANT_ID names it)
and apps/api/scripts/plant-proof.sh (the command a stranger runs: green, plant, red, restore,
green). A plant is only worth having when a named test turns red under it - which is what the
script proves, and what its --self-check proves about the harness itself.

ADDING ONE. Write the function, add the entry, and run:

    apps/api/scripts/plant-proof.sh <plant-id> tests/<file>.py::<test>

If the test does not go red, the plant is either wrong or the test does not cover the defect; the
script says which. Do not "fix" that by weakening the plant.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class Plant:
    """One defect, applied in memory, and the journey it is here to guard."""

    id: str
    journey: str
    defect: str
    apply: Callable[[Any], None]
    #: The test that must go red under this plant. Named here so `plant-proof.sh --all` can walk
    #: the registry without a second list that would drift from this one.
    nodeid: str = ""


def _noop(mp: Any) -> None:
    """The control: a plant that plants nothing. The harness must refuse to call it a success."""
    return None


def _ops01_search_row_without_a_price(mp: Any) -> None:
    """OPS-01: the POS name-search row loses its price - the defect the code's own docstring
    records.

    A row with no price is a cashier who cannot tell the customer what the strip costs, and the
    screen looks correct because the fixture had a price the API never sent.
    """
    from pharmaos_api.services import inventory_service

    original = inventory_service.search_pos_catalog

    async def search_pos_catalog(
        session: Any, *, branch_id: Any, search: str, limit: int = 50
    ) -> list[dict[str, object]]:
        rows = await original(session, branch_id=branch_id, search=search, limit=limit)
        return [{**row, "price": None} for row in rows]

    mp.setattr(inventory_service, "search_pos_catalog", search_pos_catalog)


def _ops02_drawer_takes_the_sale_total(mp: Any) -> None:
    """OPS-02: the drawer's expected cash includes the card portion - the whole invoice total.

    The till then closes short every time somebody pays by card, and the shortage is blamed on the
    cashier. The mixed-payment journey asserts expected_cash moves by the CASH line only.
    """
    from pharmaos_api.services import cashier_service

    original = cashier_service.session_summary

    async def session_summary(session: Any, cash_session: Any) -> dict[str, Any]:
        summary = dict(await original(session, cash_session))
        summary["expected_cash"] = str(
            Decimal(str(summary["expected_cash"])) + Decimal(str(summary["card_total"]))
        )
        return summary

    mp.setattr(cashier_service, "session_summary", session_summary)


def _ops07_a_hold_does_not_remove_stock(mp: Any) -> None:
    """OPS-07: quarantining a lot leaves it sellable - the hold is recorded and changes nothing.

    That is the defect the whole hold exists to prevent: stock the pharmacist took off the shelf
    still being dispensed. The FEFO journey asserts the cache drops to zero and the sale is refused.
    """
    from pharmaos_api.services import inventory_service

    original = inventory_service.set_batch_status

    async def set_batch_status(
        session: Any, *, actor: Any, batch: Any, status: str, reason: str
    ) -> Any:
        return await original(
            session,
            actor=actor,
            batch=batch,
            status="active" if status == "quarantined" else status,
            reason=reason,
        )

    mp.setattr(inventory_service, "set_batch_status", set_batch_status)


def _ops03_a_damaged_return_goes_back_on_the_shelf(mp: Any) -> None:
    """OPS-03: every returned line is treated as sound, so a damaged strip is sellable again.

    This is the exact defect the condition field exists for, and the one a pharmacy would find
    the hard way. The returns journey asserts the shelf rises by exactly the sound unit.
    """
    from pharmaos_api.services import return_service

    original = return_service._merge_lines

    def merge_lines(lines: list[Any]) -> list[Any]:
        forced = [
            type(line)(
                invoice_item_id=line.invoice_item_id, quantity=line.quantity, condition="sound"
            )
            for line in lines
        ]
        return original(forced)

    mp.setattr(return_service, "_merge_lines", merge_lines)


def _ops04_a_closed_drawer_reports_a_live_figure(mp: Any) -> None:
    """OPS-04: the Z report recomputes a closed drawer instead of reporting what it froze.

    The snapshot then disagrees with the count the cashier signed, which is the class of defect
    this project keeps finding. The shift journey compares the Z row field by field with the close.
    """
    from pharmaos_api.services import cashier_service

    def reported_expected(cash_session: Any, summary: Any) -> tuple[Decimal, Decimal]:
        return Decimal(str(summary["expected_cash"])), Decimal("0")

    mp.setattr(cashier_service, "reported_expected", reported_expected)


PLANTS: dict[str, Plant] = {
    plant.id: plant
    for plant in (
        Plant(
            id="noop",
            journey="control",
            defect=(
                "plants nothing, so the harness can prove it notices a plant that does not plant"
            ),
            apply=_noop,
        ),
        Plant(
            id="ops01_search_row_without_a_price",
            journey="OPS-01",
            defect="a POS search row carries no price, so the till cannot say what the strip costs",
            apply=_ops01_search_row_without_a_price,
            nodeid=(
                "tests/test_ops01_three_item_sale.py::"
                "test_a_three_item_sale_by_search_and_barcode"
            ),
        ),
        Plant(
            id="ops02_drawer_takes_the_sale_total",
            journey="OPS-02",
            defect="expected cash counts the card portion, so a card sale closes the till short",
            apply=_ops02_drawer_takes_the_sale_total,
            nodeid=(
                "tests/test_ops02_mixed_payment_drawer.py::"
                "test_a_mixed_sale_moves_only_its_cash_and_survives_a_retry"
            ),
        ),
        Plant(
            id="ops03_a_damaged_return_goes_back_on_the_shelf",
            journey="OPS-03",
            defect="a damaged return is treated as sound, so it is sellable again",
            apply=_ops03_a_damaged_return_goes_back_on_the_shelf,
            nodeid=(
                "tests/test_ops03_returns_cap_and_condition.py::"
                "test_a_partial_return_a_full_return_and_the_cap_between_them"
            ),
        ),
        Plant(
            id="ops04_a_closed_drawer_reports_a_live_figure",
            journey="OPS-04",
            defect="the Z report recomputes a closed drawer instead of reporting the frozen figure",
            apply=_ops04_a_closed_drawer_reports_a_live_figure,
            nodeid=(
                "tests/test_ops04_shift_close_and_z.py::"
                "test_a_shift_opens_sells_pays_out_and_closes_with_a_difference"
            ),
        ),
        Plant(
            id="ops07_a_hold_does_not_remove_stock",
            journey="OPS-07",
            defect="a quarantined lot stays sellable, so held stock is still dispensed",
            apply=_ops07_a_hold_does_not_remove_stock,
            nodeid=(
                "tests/test_ops07_fefo_quarantine_stocktake.py::"
                "test_fefo_a_hold_an_expiry_and_a_count_that_leaves_a_trail"
            ),
        ),
    )
}


def unknown_plant_message(plant_id: str) -> str:
    """What a run says when PHARMAOS_PLANT_ID names something that is not a plant."""
    known = ", ".join(sorted(PLANTS))
    return (
        f"REFUSING TO RUN: PHARMAOS_PLANT_ID={plant_id!r} is not a plant in tests/planting.py. "
        f"Known plants: {known}. A run that asked for a plant and got none would be green and "
        "would be counted as proof, which is the defect this harness exists to prevent."
    )


def provable_plants() -> list[Plant]:
    """The plants that name a test, in registry order - what `plant-proof.sh --all` walks."""
    return [plant for plant in PLANTS.values() if plant.nodeid]


# THE CLAUSES, AND WHAT PROVES EACH ONE. Three states, because two would be a lie:
#   planted   - a plant exists and the script proved the named test goes red under it;
#   asserted  - the journey test asserts it, and no plant exists yet;
#   sql       - the clause lives in the database (a CHECK, a unique key, the permission seed) and
#               this mechanism cannot plant it, because these plants mutate Python in memory.
# A reader can see at a glance which acceptance lines rest on a reproduced red and which rest on
# an assertion nobody has watched fail.
@dataclass(frozen=True)
class Clause:
    journey: str
    clause: str
    state: str  # "planted" | "asserted" | "sql"
    plant_id: str = ""


CLAUSES: tuple[Clause, ...] = (
    Clause("OPS-01", "each item is added once", "asserted"),
    Clause("OPS-01", "the total matches", "asserted"),
    Clause("OPS-01", "stock is not deducted before the sale is committed", "asserted"),
    Clause("OPS-01", "no sale above available stock", "asserted"),
    Clause("OPS-02", "the payment methods sum to the amount due", "asserted"),
    Clause(
        "OPS-02",
        "the cash drawer rises by net cash only",
        "planted",
        "ops02_drawer_takes_the_sale_total",
    ),
    Clause("OPS-02", "a retried request does not double-post", "asserted"),
    Clause("OPS-03", "no return beyond what was sold net", "asserted"),
    Clause("OPS-03", "every effect is tied to the original invoice", "asserted"),
    Clause("OPS-03", "refund methods are correct", "asserted"),
    Clause(
        "OPS-03",
        "returned stock that is not fit for sale does not go back on the shelf",
        "planted",
        "ops03_a_damaged_return_goes_back_on_the_shelf",
    ),
    Clause("OPS-04", "expected, counted and the difference reconcile", "asserted"),
    # Written and not yet proved: ops04_a_closed_drawer_reports_a_live_figure.
    Clause("OPS-04", "the Z report is a snapshot", "asserted"),
    Clause("OPS-04", "the counting and closing permissions are sound", "sql"),
    Clause("OPS-07", "the nearest expiry is dispensed first", "asserted"),
    Clause(
        "OPS-07",
        "no sale of an expired, quarantined or written-off lot",
        "planted",
        "ops07_a_hold_does_not_remove_stock",
    ),
    Clause("OPS-07", "every adjustment carries a movement, a reason and an actor", "asserted"),
    Clause("OPS-08", "the balance never goes negative and is never deducted twice", "asserted"),
    Clause("OPS-08", "every operation has a clear result", "asserted"),
    Clause("OPS-09", "unit cost and the payable match a hand count", "asserted"),
    Clause("OPS-09", "the refused quantity is neither stock nor debt", "asserted"),
    Clause("OPS-09", "idempotency prevents a duplicate receipt", "sql"),
)


def clause_table() -> str:
    """The registry as a table: what is proved by a plant, what is only asserted, what cannot be."""
    marks = {"planted": "PLANTED ", "asserted": "ASSERTED", "sql": "SQL-ONLY"}
    lines = [
        f"{'journey':8} {'clause':72} {'state':9} plant",
        f"{'-' * 8} {'-' * 72} {'-' * 9} {'-' * 40}",
    ]
    for clause in CLAUSES:
        lines.append(
            f"{clause.journey:8} {clause.clause[:72]:72} {marks[clause.state]:9} {clause.plant_id}"
        )
    planted = sum(1 for c in CLAUSES if c.state == "planted")
    lines.append("")
    lines.append(
        f"{len(CLAUSES)} clauses: {planted} proved by a plant, "
        f"{sum(1 for c in CLAUSES if c.state == 'asserted')} asserted without one, "
        f"{sum(1 for c in CLAUSES if c.state == 'sql')} not plantable by this mechanism"
    )
    return "\n".join(lines)
