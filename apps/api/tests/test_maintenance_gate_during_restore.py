"""The API refuses every route but health while a restore holds the device.

The restore route cannot refuse the request it is serving, so the guarantee it needs is different
from the CLI's: while the swap runs, the API must refuse everything else rather than let a request
open a connection and write into a database that is being replaced under it. That is
MaintenanceGateMiddleware reading maintenance_state: the restore enters
`maintenance_operation("backup.restore")` before it touches the cluster, and from that moment every
path but health answers 503 with Retry-After.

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
    # ErrorCode is a plain class of string constants, not an enum: MAINTENANCE_ACTIVE is
    # already "E-BKP-005" and a ".value" on it raises AttributeError before the comparison
    # runs. That is how this line failed on 59830d7 - the 503 and success:false above it had
    # already passed, so the gate refused and the assertion that names the code never ran.
    # The same trap is written down in tests/licensing/test_login_confinement_payload.py,
    # which pins the identical mistake in the product.
    assert body["error"]["code"] == ErrorCode.MAINTENANCE_ACTIVE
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
    with (
        maintenance_operation("backup.restore"),
        pytest.raises(RuntimeError, match="already running"),
        maintenance_operation("backup.create"),
    ):
        pass


async def test_the_flag_is_set_before_the_cluster_is_touched(monkeypatch, tmp_path) -> None:
    """The ordering is the guarantee: nothing may reach the cluster before the gate is up.

    A swap cannot be straddled by a request that was already inside, because every connection such
    a request holds points at the cluster being moved aside, and the process rebuilds its pool
    against the new one afterwards. What the code has to get right is the order, and this test reads
    it at the moment the swap starts rather than trusting the reading order of a function.
    """
    from pharmaos_api import maintenance_state
    from pharmaos_api.routers import backup as backup_router
    from pharmaos_api.services import backup_service

    seen: dict[str, object] = {}

    def _record(backup_file, **kwargs):
        seen["active"] = maintenance_state.is_active()
        seen["operation"] = maintenance_state.operation_name()
        seen["api_is_caller"] = kwargs.get("api_is_caller")
        return {"file_name": "probe.pbak"}

    monkeypatch.setattr(backup_service, "restore_to_cluster", _record)

    backup_file = tmp_path / "probe.pbak"
    backup_file.write_bytes(b"probe")

    assert backup_router._run_restore(backup_file) == {"file_name": "probe.pbak"}
    assert seen == {"active": True, "operation": "backup.restore", "api_is_caller": True}
    # And it is released: a device that stays gated after a failed restore serves nobody.
    assert maintenance_state.is_active() is False


def test_the_gate_keeps_open_the_endpoint_the_cli_refusal_probes() -> None:
    """One property, not two facts that happen to agree today.

    The CLI's refusal asks the API "are you serving?" by GETting backup_service.API_HEALTH_PATH.
    The gate has to keep exactly that path answering, or a restore started from a terminal would be
    told the API is down while the API is up, and a restore started from the screen would be told it
    is up while it is refusing. Both arms then ask the same question in the same words.
    """
    from pharmaos_api.middleware import _MAINTENANCE_EXEMPT_PATHS
    from pharmaos_api.services import backup_service

    assert backup_service.API_HEALTH_PATH in _MAINTENANCE_EXEMPT_PATHS
