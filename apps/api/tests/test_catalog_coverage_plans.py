"""The coverage queries must stay joinable, not per-row subplans.

The provenance EXISTS was written as `p.entity_id IN (SELECT ... WHERE ... = c.medication_id)`.
PostgreSQL cannot turn that into a join, so it left a SubPlan that scanned the pack
identities table for every (product, provenance) pair: 41.8 seconds on a 40,802-product
catalogue with 1,307 provenance rows, on the number at the top of the screen a pharmacy
opens to ask how much of its catalogue is sourced.

A wall-clock assertion would be flaky on a busy runner, so these assert the SHAPE of the
plan instead: no SubPlan, and no semi-join that carries one. Rewriting the query back
into the IN form fails here on any machine, however fast the machine is.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.services import catalog_coverage_service


async def _plan(session: AsyncSession, sql: str) -> str:
    rows = (await session.execute(text(f"EXPLAIN {sql}"))).all()
    return "\n".join(str(row[0]) for row in rows)


async def test_the_recorded_count_has_no_per_row_subplan(db_session: AsyncSession) -> None:
    plan = await _plan(db_session, catalog_coverage_service._RECORDED_COUNT_SQL)
    for line in plan.splitlines():
        if "SubPlan" in line and "hashed SubPlan" not in line:
            raise AssertionError(f"the recorded count evaluates a subplan per row:\n{plan}")


async def test_the_recorded_filter_has_no_per_row_subplan(db_session: AsyncSession) -> None:
    # Composed from two module constants - no input of any kind reaches this string,
    # which is why the injection lint is silenced here and only here.
    probe = catalog_coverage_service._RECORDED_SQL
    sql = f"SELECT 1 FROM catalog_item_coverage c WHERE {probe}"  # noqa: S608
    plan = await _plan(db_session, sql)
    # A hashed subplan is built once and probed; anything else is per row.
    for line in plan.splitlines():
        if "SubPlan" in line and "hashed SubPlan" not in line:
            raise AssertionError(f"the recorded filter evaluates a subplan per row:\n{plan}")
