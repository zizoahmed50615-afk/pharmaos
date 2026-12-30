"""The API refuses every route but health while a restore holds the device.

The restore route cannot refuse the request it is serving, so the guarantee it needs is different from
the CLI's: while the swap runs, the API must refuse everything else rather than let a request open a
connection and write into a database that is being replaced under it. That is MaintenanceGateMiddleware
reading maintenance_state: the restore enters `maintenance_operation("backup.restore")` before it
touches the cluster, and from that moment every path but health answers 503 with Retry-After.

These tests hold the two halves that are ours to hold. The third - a request already past the gate
when the flag flips - is not something this process can serialise: its connection dies when the
postmaster stops, or its write lands in the cluster the swap then moves aside. That is stated here
rather than pretended to be covered.
"""

import pytest

from pharmaos_api.errors import ErrorCode
from pharmaos_api.maintenance_state import maintenance_operation


async def test_a_normal_request_is_refused_while_a_restore_is_active(client) -> None:
    with maintenance_operation("backup.restore"):
        response = await client.post("/api/v1/system/backup/create")

    assert response.status_code == 503
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == ErrorCode.MAINTENANCE_ACTIVE.value
    assert response.headers["retry-after"] == "5"


async def test_health_still_answers_while_a_restore_is_active(client) -> None:
    """The probe the CLI's own refusal uses has to keep working during the swap."""
    with maintenance_operation("backup.restore"):
        response = await client.get("/api/v1/health")

    assert response.status_code == 200


async def test_the_gate_lifts_when_the_operation_ends(client) -> None:
    with maintenance_operation("backup.restore"):
        inside = await client.post("/api/v1/system/backup/create")
    after = await client.post("/api/v1/system/backup/create")

    assert inside.status_code == 503
    # Unauthenticated afterwards, not refused for maintenance: the gate is what changed.
    assert after.status_code != 503


async def test_two_maintenance_operations_cannot_run_at_once() -> None:
    """The exclusive half: a second operation is refused rather than queued."""
    with maintenance_operation("backup.restore"):
        with pytest.raises(RuntimeError, match="already running"):
            with maintenance_operation("backup.create"):
                pass
