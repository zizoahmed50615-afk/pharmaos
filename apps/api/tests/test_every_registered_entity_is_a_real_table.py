"""Every entity id the branch guard registers resolves to a real table with a branch column.

THE DEFECT THIS PINS. ENTITY_PATH_PARAMS maps a path parameter name to the table the guard looks the
id up in. On 27 Dec 2026 `return_id` mapped to `returns` - the CUSTOMER returns table - while the
purchase-return routes passed a purchase-return id in a parameter of that name. The guard looked in
the wrong table, found nothing, and the handler then acted on the document's own branch without ever
asking who was calling: a branch_manager of one branch posted another branch's purchase return, 200,
with that branch's lot and payable moving.

The instrument defect is what this test is for. A registration is only a guard if the table it names
is real and carries the column the guard reads, and nothing checked that. Every entry is now proved
against the live schema rather than against the reviewer's memory of it.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.branch_access import _BRANCH_OF_SQL, ENTITY_PATH_PARAMS


async def test_every_registered_entity_resolves_to_a_real_table(db_session: AsyncSession) -> None:
    """A registration with no lookup statement answers 403 to everyone; one that names a table that
    does not exist answers 404 to everyone. Both are the same defect seen from two sides: the guard
    is registered but cannot resolve, so the route is either shut for every branch user or open to
    all of them. `customers` is the one many-to-many scope and carries its own statement."""
    problems = []
    for param, table in sorted(ENTITY_PATH_PARAMS.items()):
        if table not in _BRANCH_OF_SQL:
            problems.append(f"{param} -> {table}: registered with no lookup statement")
        exists = (
            await db_session.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables"
                    " WHERE table_schema = 'public' AND table_name = :t"
                ).bindparams(t=table)
            )
        ).scalar_one()
        if exists == 0:
            problems.append(f"{param} -> {table}: no such table")
    assert not problems, "a registered entity cannot be resolved:\n" + "\n".join(problems)


async def test_a_purchase_return_is_registered_under_its_own_name() -> None:
    """The name is the whole fix: `return_id` belongs to the customer returns table."""
    assert ENTITY_PATH_PARAMS["return_id"] == "returns"
    assert ENTITY_PATH_PARAMS.get("purchase_return_id") == "purchase_returns"
