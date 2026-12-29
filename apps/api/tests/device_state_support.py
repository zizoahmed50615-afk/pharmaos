"""Reset the device-configuration tables the till tests own.

`tills` is device configuration on a SHARED test database, so each till test
clears it around itself. Clearing it means dealing with the drawer rows that
point at those tills, and that is where three guards meet:

* F-06 gave a cash session a till (`cash_sessions.till_id`), so the foreign key
  blocks deleting a till that a session still points at;
* F-06b made a CLOSED session's counter immutable (a trigger on UPDATE), because
  the Z report it produced was filed against that counter — so the old "unlink
  the sessions first" reset is exactly the update the guard now refuses;
* the money ledgers (invoices, payments, ledger entries) are append-only, so a
  session that a sale or a drawer movement references cannot be deleted either.

So the reset removes what can be removed and retires what cannot: sessions
nothing references are deleted, unreferenced tills are deleted, and a till still
pinned by a closed session that carries money history is soft-deleted and given
a parked address. Nothing here relaxes a guard — the guards are the point.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_REFERENCED_BY: tuple[str, ...] = (
    "invoices",
    "payments",
    "returns",
    "expenses",
    "customer_ledger_entries",
    "cash_movements",
    "exchanges",
    "parked_sales",
    "audit_chain_anchors",
)

_NOT_REFERENCED = " AND ".join(
    f"NOT EXISTS (SELECT 1 FROM {table} r WHERE r.cash_session_id = s.id)"  # noqa: S608
    for table in _REFERENCED_BY
)

_CLEAR_STATEMENTS: tuple[str, ...] = (
    # 1. drawer rows whose history is nothing but the session itself
    f"DELETE FROM cash_sessions s WHERE s.till_id IS NOT NULL AND {_NOT_REFERENCED}",  # noqa: S608
    # 2. tills nothing points at any more
    "DELETE FROM tills t WHERE NOT EXISTS "
    "(SELECT 1 FROM cash_sessions s WHERE s.till_id = t.id)",
    # 3. what is left is pinned by money history: retire it and move it out of
    #    the way, so the next test can name its own counter on the same address.
    "UPDATE tills SET is_deleted = TRUE, is_active = FALSE, "
    "code = LEFT('parked-' || replace(id::text, '-', ''), 20), "
    "client_address = LEFT('parked-' || replace(id::text, '-', ''), 64) "
    "WHERE id IN (SELECT till_id FROM cash_sessions WHERE till_id IS NOT NULL)",
)


async def clear_tills(session: AsyncSession) -> None:
    """Reset the till registry, keeping every guard in force.

    Run in the caller's transaction: the till tests call it from an autouse
    fixture, before and after each test.
    """
    for statement in _CLEAR_STATEMENTS:
        await session.execute(text(statement))


async def clear_lan_access(session: AsyncSession) -> None:
    """Reset the device's LAN admission switch - the authority, not the mirror.

    The switch is one row in `installation_state` (till_gateway_service: the
    database is the authority and the file is derived). A test that left it off
    would leave the next test's gateway serving nobody, and one that left it on
    would hide the seeding path.
    """
    await session.execute(text("DELETE FROM installation_state WHERE key = 'till_lan_access'"))
