"""Two audit appends that commit at the same moment must not take the same chain position.

The position is assigned by a deferred trigger at COMMIT, so it is the one moment two
requests can be inside the append together. The lock that serialises them used to be
released inside the function and before the commit landed, so the second append read
MAX(chain_seq) without the first row, chose the same number, and the commit died on
uq_audit_logs_chain_seq. Measured through the real login route: six simultaneous wrong
passwords produced

    UniqueViolationError: duplicate key value violates unique constraint
    "uq_audit_logs_chain_seq"  DETAIL: Key (chain_seq)=(557) already exists.

A request that was counting a failed login answered 500 instead of 401, and one of the
two rows never reached the ledger - on the event the chain exists to record.
"""

import asyncio

from sqlalchemy import text

from pharmaos_api.audit import AuditAction
from pharmaos_api.services import audit_service

BURST = 6


async def test_concurrent_appends_take_distinct_positions(db_session) -> None:
    await asyncio.gather(
        *[
            audit_service.record_independent(
                AuditAction.AUTH_LOGIN_FAILED,
                actor_username=f"chain_{i}",
                metadata={"result": "bad_password"},
            )
            for i in range(BURST)
        ]
    )
    rows = (
        (
            await db_session.execute(
                text(
                    "SELECT chain_seq FROM audit_logs ORDER BY chain_seq DESC LIMIT :n"
                ).bindparams(n=BURST)
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == BURST, f"expected {BURST} rows, found {len(rows)}"
    assert len(set(rows)) == BURST, f"positions repeat: {sorted(rows)}"
