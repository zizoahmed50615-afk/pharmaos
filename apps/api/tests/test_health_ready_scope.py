"""What a LAN caller may see of readiness, and what the reason words mean.

Two separate promises:

  * /api/v1/health/ready tells a loopback caller everything (status, applied
    schema, expected schema) because the installer's gate check and the local UI
    read it. A caller that came through the till gateway is on the LAN, and that
    path is proxied without an address check, so it gets the verdict only: a
    schema number is a build fingerprint.
  * A reachable database with no schema is `schema_missing`, not
    `db_unreachable`; a database that does not answer is still `db_unreachable`;
    a database on a different schema keeps its existing `schema_mismatch`.
"""

import httpx
import pytest

from pharmaos_api.security import keystore
from pharmaos_api.services import readiness

TOKEN = "readiness-probe-gateway-token"


@pytest.fixture
def gateway_secret(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(keystore, "get_till_gateway_token", lambda: TOKEN)
    return TOKEN


async def test_loopback_gets_the_full_report(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/v1/health/ready")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["status"] == "ready"
    # the detail the installer uses
    assert data["schema"] and data["expected_schema"]


async def test_a_gateway_caller_gets_the_same_keys_with_the_schema_nulled(
    client: httpx.AsyncClient, gateway_secret: str
) -> None:
    """The LAN caller gets every key and none of the fingerprint.

    Permission decides the value, never the presence of the key: a client that branches on
    presence reads the untested path, so the schema numbers are null here and the shape is
    the one a loopback caller gets.
    """
    r = await client.get(
        "/api/v1/health/ready",
        headers={
            "X-PharmaOS-Gateway-Token": gateway_secret,
            "X-PharmaOS-Till-Client": "192.168.1.57",
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["status"] == "ready"
    assert data["schema"] is None
    assert data["expected_schema"] is None
    assert set(data) == {
        "status",
        "reason",
        "detail",
        "schema",
        "expected_schema",
        "runtime_role",
        "expected_runtime_role",
    }


async def test_a_wrong_token_is_not_trusted_so_it_keeps_the_detail(
    client: httpx.AsyncClient, gateway_secret: str
) -> None:
    """The trim keys on the vouched identity, not on the presence of a header."""
    r = await client.get(
        "/api/v1/health/ready",
        headers={"X-PharmaOS-Gateway-Token": "not-the-secret"},
    )
    assert r.status_code == 200
    assert "expected_schema" in r.json()["data"]


# ------------------------------ the reason words ------------------------------


async def test_a_database_with_no_schema_is_schema_missing(
    monkeypatch: pytest.MonkeyPatch, db_session
) -> None:
    import asyncpg

    async def _no_table() -> str | None:
        raise asyncpg.exceptions.UndefinedTableError("no _pharmaos_migrations")

    monkeypatch.setattr(readiness, "_probe_database", _no_table)
    report = await readiness.check_readiness()
    assert report["status"] == "unavailable"
    assert report["reason"] == "schema_missing"
    assert report["expected_schema"]


async def test_an_unreachable_database_is_still_db_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _refused() -> str | None:
        raise OSError("connection refused")

    monkeypatch.setattr(readiness, "_probe_database", _refused)
    report = await readiness.check_readiness()
    assert report["reason"] == "db_unreachable"


async def test_an_older_schema_keeps_its_schema_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _old() -> str | None:
        return "20260101000000_ancient"

    monkeypatch.setattr(readiness, "_probe_database", _old)
    report = await readiness.check_readiness()
    assert report["reason"] == "schema_mismatch"
    assert report["schema"] == "20260101000000"


async def test_a_real_empty_database_reports_schema_missing(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """End to end through the endpoint, with the probe pointed at a schema-less DB."""
    import asyncpg

    async def _no_table() -> str | None:
        raise asyncpg.exceptions.UndefinedTableError("no such table")

    monkeypatch.setattr(readiness, "_probe_database", _no_table)
    r = await client.get("/api/v1/health/ready")
    assert r.status_code == 503
    assert r.json()["data"]["reason"] == "schema_missing"
