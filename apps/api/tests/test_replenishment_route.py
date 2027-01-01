"""The live plan over HTTP: the payload the buying screen now reads, which no test had executed.

THE GAP THIS CLOSES, MEASURED ON 2026-12-24. Grepping the tests for `purchases/replenishment`
returned nothing: the endpoint the plan tab was just switched to had never been called by a test. A
screen reading an unproven payload is the same defect as a field the response model drops - nobody
would find out until a pharmacist opened it.

WHAT IS ASSERTED, AND WHY EACH ONE MATTERS:
  - `meta.population` and `meta.total` are the two numbers the screen prints as "12 of 840". A count
    without its population reads as a count of the pharmacy, and an empty plan that does not say
    which kind of empty it is reads as a good morning when it is a broken catalogue.
  - `meta.rule_name` and `meta.rule_version` travel with the page, because a saved plan must name
    the rule that produced it or the decision trail cannot compare it with a later run.
  - the row names the pack it is bought in and says WHERE THAT ANSWER CAME FROM:
    `assumed_largest` today, because medication_packaging has no `default_purchase` flag.
"""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from pharmaos_api.services import purchasing_engine as eng
from pharmaos_api.timeutil import pharmacy_today
from tests.test_financial_cost_gate import _login
from tests.test_purchasing_engine import _batch, _cache_row, _medication, _packaging
from tests.test_receivables_w2 import branch  # noqa: F401


async def test_the_live_plan_answers_its_population_and_the_rule_that_computed_it(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """One product below its reorder point, and the page says how many it considered."""
    csrf = await _login(client, db_session, "branch_manager", branch.id)
    assert csrf

    med = await _medication(db_session, "أموكسيسيلين")
    box = await _packaging(db_session, med, content_in_base_units="10")
    await _batch(db_session, branch, med, days_to_expiry=200, quantity="1")
    await _cache_row(db_session, branch, med, cached="1", reorder_point="20")

    response = await client.get(f"/api/v1/purchases/replenishment?branch_id={branch.id}")
    assert response.status_code == 200, response.text
    body = response.json()
    meta = body["meta"]

    # The denominator behind the count, and the day the answer belongs to.
    assert meta["population"] >= 1, meta
    assert meta["total"] >= 1, meta
    assert meta["as_of_day"] == pharmacy_today().isoformat()
    assert meta["page"] == 1

    # The rule that produced it, so a saved plan can say where it came from.
    assert meta["rule_name"] == eng.RULE_NAME
    assert meta["rule_version"] == eng.RULE_VERSION

    row = next(r for r in body["data"] if r["medication_id"] == str(med.id))
    assert row["reasons"], row
    # The pack it is bought in, with its provenance rather than as a bare number.
    assert row["purchase_packaging_id"] == str(box)
    assert row["purchase_pack_name"] == "علبة"
    assert row["pack_factor"] == "10"
    assert row["purchase_pack_source"] == "assumed_largest"
