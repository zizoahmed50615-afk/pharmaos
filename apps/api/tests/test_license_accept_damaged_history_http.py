"""The accept-damaged-history route, through HTTP: session, CSRF, schema, envelope, audit.

Why this file exists: the two worst defects of the licence work (the confinement payload that
raised AttributeError, the login the licence screen could not use) lived on routes that only
function-level tests touched. The function (recovery.accept_damaged_history) is covered against
a real chain in tests/licensing/test_clear_looks_at_the_cause.py. THIS file covers the wiring.

What it stubs, and why: `recovery._look` is replaced by a fixed answer. The shared scratch DB
holds other tests' chain rows signed with other keys, so a real look cannot be controlled here.
What the route passes to the function, what comes back through the envelope, and what lands in
the audit log are real.
"""

import uuid

import httpx
import pytest
from sqlalchemy import text

from pharmaos_api.db import get_session_factory
from pharmaos_api.licensing import recovery
from pharmaos_api.licensing.chain import ChainVerification

URL = "/api/v1/license/tamper/accept-damaged-history"
RESTORED_URL = "/api/v1/license/tamper/accept-restored-history"


def _verification(*, ok: bool) -> ChainVerification:
    if ok:
        return ChainVerification(True, 9, None, 9, "ab" * 32, None, None, None)
    return ChainVerification(False, 0, 3, 9, "cd" * 32, None, None, None, failure="hash_mismatch")


@pytest.fixture
async def licence_row():
    factory = get_session_factory()
    async with factory() as s, s.begin():
        exists = (await s.execute(text("select count(*) from license_state"))).scalar_one()
        if not exists:
            await s.execute(
                text(
                    "insert into license_state (id, status, payload, signature) "
                    "values (:i, 'active', '{}'::jsonb, '')"
                ),
                {"i": uuid.uuid4()},
            )
        before = (await s.execute(text("select verified_from_seq from license_state"))).scalar_one()
        sync = (
            await s.execute(text("select external_sync_state::text from license_state"))
        ).scalar_one()
    yield
    async with factory() as s, s.begin():
        await s.execute(
            text(
                "update license_state set verified_from_seq = :v, "
                "external_sync_state = CAST(:e AS jsonb)"
            ),
            {"v": before, "e": sync},
        )


async def _login(client: httpx.AsyncClient, user: dict) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": user["username"], "password": user["password"]}
    )
    assert r.status_code == 200
    return r.json()["data"]["csrf_token"]


def _stub(monkeypatch: pytest.MonkeyPatch, *, ok: bool) -> None:
    async def look(*_a: object, **_k: object):  # type: ignore[no-untyped-def]
        return _verification(ok=ok), [], [], []

    monkeypatch.setattr(recovery, "_look", look)


async def test_no_damage_is_refused_over_http(
    client: httpx.AsyncClient, seeded_user: dict, licence_row: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    csrf = await _login(client, seeded_user)
    _stub(monkeypatch, ok=True)
    r = await client.post(
        URL,
        headers={"X-CSRF-Token": csrf},
        json={
            "password": seeded_user["password"],
            "reason": "nothing wrong",
            "confirm_first_bad_seq": 3,
        },
    )
    assert r.status_code == 409, r.text
    assert r.json()["success"] is False


async def test_the_route_needs_a_session_and_csrf_and_a_password(
    client: httpx.AsyncClient, seeded_user: dict, licence_row: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub(monkeypatch, ok=False)
    body = {"password": seeded_user["password"], "reason": "r", "confirm_first_bad_seq": 3}
    assert (await client.post(URL, json=body)).status_code in (401, 403)  # no session
    csrf = await _login(client, seeded_user)
    assert (await client.post(URL, json=body)).status_code == 403  # no CSRF header
    bad = await client.post(
        URL, headers={"X-CSRF-Token": csrf}, json={**body, "password": "wrong-password"}
    )
    assert bad.status_code == 403, bad.text


async def test_the_success_path_returns_the_accepted_range_and_writes_the_audit_row(
    client: httpx.AsyncClient, seeded_user: dict, licence_row: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    csrf = await _login(client, seeded_user)
    _stub(monkeypatch, ok=False)
    reason = f"disk error {uuid.uuid4().hex[:8]}"
    wrong = await client.post(
        URL,
        headers={"X-CSRF-Token": csrf},
        json={"password": seeded_user["password"], "reason": reason, "confirm_first_bad_seq": 8},
    )
    assert wrong.status_code == 409, wrong.text
    ok = await client.post(
        URL,
        headers={"X-CSRF-Token": csrf},
        json={"password": seeded_user["password"], "reason": reason, "confirm_first_bad_seq": 3},
    )
    assert ok.status_code == 200, ok.text
    data = ok.json()["data"]
    assert data["accepted"] is True
    assert (data["accepted_seq_from"], data["accepted_seq_to"]) == (3, 9)
    assert data["failure"] == "hash_mismatch"
    # read back on a second connection, after the request returned
    async with get_session_factory()() as s:
        meta = (
            await s.execute(
                text(
                    "select metadata from audit_logs "
                    "where action='license.damaged_history_accepted' and metadata->>'reason' = :r"
                ),
                {"r": reason},
            )
        ).scalar_one()
        anchor = (await s.execute(text("select verified_from_seq from license_state"))).scalar_one()
    assert anchor == 9
    assert (meta["first_bad_seq"], meta["accepted_seq_to"], meta["accepted_entries"]) == (3, 9, 7)
    assert meta["failure"] == "hash_mismatch"


async def test_accept_restored_history_over_http_reseals_the_store_and_records_both_heads(
    client: httpx.AsyncClient, seeded_user: dict, licence_row: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.licensing.test_license_state import FakeStore

    store = FakeStore()

    async def look(*_a: object, **_k: object):  # type: ignore[no-untyped-def]
        return _verification(ok=True), [], [], [("fake", 12, "ef" * 32)]

    monkeypatch.setattr(recovery, "_look", look)
    monkeypatch.setattr(recovery, "default_providers", lambda: [store])
    monkeypatch.setattr("pharmaos_api.security.keystore.get_clock_hmac_key", lambda: b"k" * 32)
    csrf = await _login(client, seeded_user)
    reason = f"restored backup {uuid.uuid4().hex[:8]}"
    body = {"password": seeded_user["password"], "reason": reason, "confirm_store_head_seq": 12}
    assert (await client.post(RESTORED_URL, json=body)).status_code in (401, 403)  # no session
    no_csrf = await client.post(RESTORED_URL, json=body)
    assert no_csrf.status_code == 403
    wrong = await client.post(
        RESTORED_URL, headers={"X-CSRF-Token": csrf}, json={**body, "confirm_store_head_seq": 11}
    )
    assert wrong.status_code == 409, wrong.text
    assert store._data is None  # nothing was written by a refused request
    ok = await client.post(RESTORED_URL, headers={"X-CSRF-Token": csrf}, json=body)
    assert ok.status_code == 200, ok.text
    data = ok.json()["data"]
    assert (
        data["claimed_head_seq"],
        data["database_head_seq"],
        data["entries_not_in_database"],
    ) == (12, 9, 3)
    assert store._data is not None  # resealed
    async with get_session_factory()() as s:
        meta = (
            await s.execute(
                text(
                    "select metadata from audit_logs "
                    "where action='license.restored_history_accepted' and metadata->>'reason' = :r"
                ),
                {"r": reason},
            )
        ).scalar_one()
    assert meta["stores"][0]["claimed_head_seq"] == 12 and meta["database_head_seq"] == 9


class _StoreThatCannotBeRewritten:
    """A store the acceptance can read past but cannot rewrite: a full disk.

    The acceptance writes the record and the audit row first and reseals the stores
    after. When the reseal fails the route answers 500 - and the act it recorded must
    still be on the record, or the pharmacy is left with a store it cannot read and no
    trace of who accepted it.
    """

    name = "fake"

    def __init__(self) -> None:
        self._data: bytes | None = None
        self.attempts = 0

    def read_raw(self) -> bytes | None:
        return self._data

    def write_raw(self, data: bytes) -> None:
        self.attempts += 1
        raise OSError(28, "No space left on device")


async def test_the_acceptance_and_its_audit_outlive_a_store_that_cannot_be_rewritten(
    client: httpx.AsyncClient, seeded_user: dict, licence_row: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The 500 that reports the failed reseal must not take the acceptance with it.

    The function's own comment says the store is rewritten only "after the record is
    durable". Inside a request it was not: `settle()` flushes a request session, so the
    licence row and the audit entry were both still in the request's transaction when
    the store raised, and the 500 rolled them back. A retry then found the store
    untouched and the database with no record of the first attempt - and the operator
    had a receipt that said "the acceptance is recorded" for an acceptance that was not.
    """
    store = _StoreThatCannotBeRewritten()

    async def look(*_a: object, **_k: object):  # type: ignore[no-untyped-def]
        return _verification(ok=True), [], [], [("fake", 12, "ef" * 32)]

    monkeypatch.setattr(recovery, "_look", look)
    monkeypatch.setattr(recovery, "default_providers", lambda: [store])
    monkeypatch.setattr("pharmaos_api.security.keystore.get_clock_hmac_key", lambda: b"k" * 32)
    csrf = await _login(client, seeded_user)
    reason = f"restored backup, disk full {uuid.uuid4().hex[:8]}"
    body = {"password": seeded_user["password"], "reason": reason, "confirm_store_head_seq": 12}

    r = await client.post(RESTORED_URL, headers={"X-CSRF-Token": csrf}, json=body)
    assert r.status_code == 500, r.text
    assert store.attempts == 1, "the store was never attempted, so this proved nothing"

    # Read on a connection of its own, after the request's session has closed: a refresh
    # inside the request could not tell "committed" from "still in the transaction".
    async with get_session_factory()() as s:
        rows = (
            (
                await s.execute(
                    text(
                        "select metadata from audit_logs "
                        "where action='license.restored_history_accepted' "
                        "and metadata->>'reason' = :r"
                    ),
                    {"r": reason},
                )
            )
            .scalars()
            .all()
        )
        sync = (
            await s.execute(text("select external_sync_state::text from license_state"))
        ).scalar_one()
    assert len(rows) == 1, "the acceptance's audit row did not survive the 500 it recorded"
    assert rows[0]["stores"][0]["claimed_head_seq"] == 12
    assert "fake" in sync, "the accepted store is not on the record, so a retry cannot reseal it"
