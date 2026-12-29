"""The audit chain's lock must not outlive the statement that needs it.

20261212000500 assigns each audit row a dense chain position under
`pg_advisory_xact_lock(hashtext('pharmaos.audit_chain'))`. A transaction-scoped lock
is held until the transaction ends, and since 17 Dec a request holds its transaction
for its whole life — so a request that has written one audit row holds the chain lock
until it commits.

`audit_service.record_independent` opens its OWN connection (a failure row must
survive the failure it records), and a lock is per connection: it cannot inherit the
lock its sibling holds. So the independent write waits for a lock that the request
holding it will only release when the request finishes — which is after the call it
is waiting for. Deadlock, with no timeout, which on a device is a till freezing on a
failed login. It was found by the suite's own manifest runner: test_admin_totp hangs
in the manifest's order and passes in isolation.

This test is the reproduction, and it is written to FAIL rather than hang. The
independent write is bounded by asyncio.wait_for, so today it fails in a few seconds
naming the lock; when the chain position is assigned by a DEFERRABLE constraint
trigger at COMMIT (the structural fix), the lock is held only for the commit and this
passes unchanged.
"""

import asyncio

import pytest

from pharmaos_api import db as db_module
from pharmaos_api.audit import AuditAction
from pharmaos_api.services import audit_service


async def test_an_independent_audit_write_finishes_while_a_request_holds_the_chain_lock() -> None:
    generator = db_module.get_session()
    session = await generator.__anext__()
    try:
        # A request's first audit row: this is what takes the chain lock.
        await audit_service.record(
            session, AuditAction.SETTINGS_CHANGED, metadata={"probe": "chain-lock"}
        )
        await session.flush()

        # A failure row written from the same process while that request is open.
        # Today this waits on the lock the request above is holding, and the request
        # cannot finish until this returns.
        await asyncio.wait_for(
            audit_service.record_independent(
                AuditAction.SETTINGS_CHANGED, metadata={"probe": "independent"}
            ),
            timeout=6,
        )
    finally:
        with pytest.raises(StopAsyncIteration):
            await generator.__anext__()
