"""The first-run readiness screen: ready means verified, not "we got here".

The gap: the only "is it done?" answer on a device was ``setup-status`` — a CLI
JSON blob that counts users and branches. It said nothing about a licence, a
till, a printer that actually prints, or a catalog to sell from, and it could
report success on an install nobody could sell on.

These tests pin the rule that makes the screen trustworthy: every check reports
``verified`` only from evidence the device holds, and the finish gate refuses
while anything blocking is open. The last test walks the whole first run and
proves the green state is reachable only after all of it.

Windows/physical limits are not simulated here: no test claims a real printer
printed paper — that is the owner's confirmation, recorded as such.
"""

from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.config import get_settings
from pharmaos_api.db import get_session_factory
from pharmaos_api.models import Branch, Settings
from pharmaos_api.security import keystore
from pharmaos_api.services import installation_state, printer_test_service
from tests.device_state_support import clear_tills
from tests.test_printer_test import RASTER_PREFIX  # noqa: F401  (documented above)
from tests.test_printing_m9 import _full_settings, branch
from tests.test_till_printers import FakePrinter, _admin_login
from tests.workbook_fixtures import workbook_bytes as _workbook_bytes

# pytest resolves fixtures by name, so a test signature may take `branch` as a
# parameter; naming it here keeps that from reading as a redefinition.
REEXPORTED_FIXTURES = (branch,)


@pytest.fixture(autouse=True)
async def _settings_are_device_state(db_session: AsyncSession):
    """Settings is device state on a shared database: start every test here with none.

    Two reasons, both measured. The check is device-wide ("would every branch print its own name"),
    so a settings row another file left behind is a true statement about another branch and this
    file fails for a reason that is not in the code it tests - tests/test_printing_m9.py:330 leaves
    an incomplete row on purpose, to prove the receipt degrades gracefully. And within this file the
    whole first run ends with a settings row of its own, so `test_a_bare_device_is_not_ready...`
    ("a branch and no settings row") failed on the second run against the same database. This is
    the fixture tests/test_readiness_pharmacy_identity.py already uses, for the same reason.
    """
    await db_session.execute(text("DELETE FROM settings"))
    await db_session.commit()


TILL_ONE = "127.0.0.1"


@pytest.fixture(autouse=True)
async def _clean_device_state() -> AsyncIterator[None]:
    """First-run state is device state on a shared database: reset it around each test."""

    async def _clear() -> None:
        async with get_session_factory()() as session:
            await session.execute(text("UPDATE till_printers SET till_id = NULL"))
            await session.execute(text("DELETE FROM till_printers"))
            # F-06/F-06b: a drawer row left by another test blocks the till
            # delete, and its till can no longer be unlinked once the session is
            # closed — the row goes instead (tests/device_state_support.py).
            await clear_tills(session)
            await session.execute(text("DELETE FROM catalog_import_jobs"))
            await installation_state.set_values(
                session,
                {
                    "setup_complete": "0",
                    "last_completed_step": "none",
                    **{
                        printer_test_service.KEY_SENT: "",
                        printer_test_service.KEY_TARGET: "",
                        printer_test_service.KEY_BYTES: "0",
                        printer_test_service.KEY_MODES: "",
                        printer_test_service.KEY_UNSUPPORTED: "0",
                        printer_test_service.KEY_CONFIRMED: "",
                        printer_test_service.KEY_CONFIRMED_AT: "",
                        printer_test_service.KEY_ERROR: "",
                    },
                },
            )
            await session.commit()

    await _clear()
    yield
    await _clear()


@pytest.fixture(autouse=True)
def _settings_cache() -> AsyncIterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _check(report: dict, key: str) -> dict:
    return next(c for c in report["checks"] if c["key"] == key)


async def test_a_bare_device_is_not_ready_and_says_what_is_missing(
    client: httpx.AsyncClient, seeded_user: dict[str, str]
) -> None:
    await _admin_login(client, seeded_user)
    r = await client.get("/api/v1/setup/readiness")
    assert r.status_code == 200, r.text
    report = r.json()["data"]

    assert report["overall"] == "not_ready"
    assert report["ready"] is False
    # The schema and the licence are the two things this test device does have.
    assert _check(report, "database")["status"] == "verified"
    assert _check(report, "license")["status"] == "verified"
    # Everything a person still has to do, with ONE next action offered.
    assert _check(report, "till")["status"] == "pending"
    assert _check(report, "printer")["status"] == "pending"
    assert _check(report, "printer_test")["status"] == "pending"
    # The catalog may already hold products on this shared database; either way
    # the check must be one of the two honest answers, never a guess.
    assert _check(report, "catalog")["status"] in ("verified", "pending")
    # THE PHARMACY'S OWN NAME COMES BEFORE THE COUNTER'S. The first sale prints a receipt that
    # must carry the seller's name, address and tax registration number, so the wizard asks for
    # them before it asks which till is printing (2.9, 2026-12-29). This device has a branch and
    # no settings row, which is exactly that state.
    assert _check(report, "pharmacy_identity")["status"] == "pending"
    assert report["next_action"] == "set_pharmacy_identity"
    assert "till" in report["open_blocking"]


async def test_finishing_is_refused_while_something_blocking_is_open(
    client: httpx.AsyncClient, seeded_user: dict[str, str]
) -> None:
    csrf = await _admin_login(client, seeded_user)
    r = await client.post("/api/v1/setup/finish", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 409
    body = r.json()["error"]
    assert body["code"] == "E-SET-002"
    assert "till" in body["details"]["open"]

    async with get_session_factory()() as session:
        assert await installation_state.is_setup_complete(session) is False


async def test_a_sent_but_unconfirmed_print_keeps_the_install_amber(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch,
    seeded_user: dict[str, str],
) -> None:
    """Bytes accepted is not paper verified: the owner's answer is required."""
    db_session.add(_full_settings(branch.id))
    await db_session.commit()
    printer = await FakePrinter().start()
    try:
        csrf = await _admin_login(client, seeded_user)
        await client.post(
            "/api/v1/printer/configure",
            headers={"X-CSRF-Token": csrf},
            json={"printer_host": "127.0.0.1", "printer_port": printer.port},
        )
        await client.post("/api/v1/printer/test", headers={"X-CSRF-Token": csrf})

        report = (await client.get("/api/v1/setup/readiness")).json()["data"]
        assert _check(report, "printer")["status"] == "verified"
        test_check = _check(report, "printer_test")
        assert test_check["status"] == "pending"
        assert test_check["facts"]["reason"] == "not_confirmed"

        await client.post(
            "/api/v1/printer/test/confirm",
            headers={"X-CSRF-Token": csrf},
            json={"printed_ok": True},
        )
        report = (await client.get("/api/v1/setup/readiness")).json()["data"]
        assert _check(report, "printer_test")["status"] == "verified"
    finally:
        await printer.stop()


async def test_the_whole_first_run_ends_on_a_verified_ready_state(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch,
    seeded_user: dict[str, str],
) -> None:
    """Activate → name the counter → printer + confirmed print → catalog → finish."""
    db_session.add(_full_settings(branch.id))
    await db_session.commit()
    printer = await FakePrinter().start()
    try:
        csrf = await _admin_login(client, seeded_user)

        # 1. the counter
        created = await client.post(
            "/api/v1/tills",
            headers={"X-CSRF-Token": csrf},
            json={"label": "كاشير 1", "branch_id": str(branch.id)},
        )
        assert created.status_code == 200, created.text

        # 2. its printer, and a test the owner confirms
        configured = await client.post(
            "/api/v1/printer/configure",
            headers={"X-CSRF-Token": csrf},
            json={"printer_host": "127.0.0.1", "printer_port": printer.port},
        )
        assert configured.status_code == 200, configured.text
        printed = await client.post("/api/v1/printer/test", headers={"X-CSRF-Token": csrf})
        assert printed.status_code == 200, printed.text
        confirmed = await client.post(
            "/api/v1/printer/test/confirm",
            headers={"X-CSRF-Token": csrf},
            json={"printed_ok": True},
        )
        assert confirmed.status_code == 200, confirmed.text

        # 3. the catalog, imported the way the screen imports it.
        #
        # RE-POINTED, NOT DELETED. This used to POST the workbook-import job route and poll it;
        # that route is retired (the pharmacy imports through POST /catalog/import now) and the
        # wizard's step 4 calls this instead. The assertion is unchanged in what it proves: the
        # catalogue arrived, so readiness has stock to see. 2.8 is the task that makes readiness
        # stop saying "ready" before it can see stock, and this is the instrument it will use.
        imported = await client.post(
            "/api/v1/catalog/import",
            headers={"X-CSRF-Token": csrf},
            data={"branch_id": str(branch.id), "dry_run": "false"},
            # THE BRANCH THE FILE NAMES IS THE BRANCH IT IMPORTS INTO. The staged pipeline ignored
            # this column and used the device's branch; POST /catalog/import refuses a row that
            # names a different one (branch_mismatch), so the file has to say where it is going -
            # which is the behaviour a pharmacy wants and the preview shows.
            files={
                "file": (
                    "أصناف.xlsx",
                    _workbook_bytes(branch_name=branch.name, unique_barcodes=True),
                    "application/octet-stream",
                )
            },
        )
        assert imported.status_code == 200, imported.text
        imported_body = imported.json()["data"]
        assert imported_body["outcome"] == "applied", imported_body["rejected"]
        assert imported_body["created"], imported_body

        # 4. the offline backup key, stored away from the device
        keystore.ensure_backup_key()
        keystore.mark_backup_key_exported()

        # 5. THE DAY-ONE SCENARIO THE IDENTITY CHECK USED TO REFUSE: a second counter opened,
        # never named, and deleted again. Deleting a branch soft-deletes it and leaves its settings
        # row behind, and the identity check demanded an identity for that row while the screen it
        # offers lists live branches only - so this device, otherwise ready, could never finish.
        # tests/test_readiness_identity_ignores_a_deleted_branch.py holds the unit-level halves.
        discarded = Branch(name="فرع تجريبي", country_code="EG", currency_code="EGP")
        db_session.add(discarded)
        await db_session.flush()
        db_session.add(Settings(branch_id=discarded.id, pharmacy_name="صيدلية النور"))
        await db_session.execute(
            text("UPDATE branches SET is_deleted = TRUE WHERE id = :b"), {"b": discarded.id}
        )
        await db_session.commit()

        report = (await client.get("/api/v1/setup/readiness")).json()["data"]
        assert report["open_blocking"] == [], report
        assert report["overall"] in ("ready", "ready_with_warnings")

        finished = await client.post("/api/v1/setup/finish", headers={"X-CSRF-Token": csrf})
        assert finished.status_code == 200, finished.text
        assert finished.json()["data"]["status"] == "complete"

        async with get_session_factory()() as session:
            assert await installation_state.is_setup_complete(session) is True
    finally:
        await printer.stop()


async def test_a_client_id_with_no_secrets_is_not_ready_on_either_surface(
    client: httpx.AsyncClient,
    seeded_user: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The state between installing and finishing ETA setup: a client id, no secrets behind it.

    Two surfaces answer the same question about the same device, so they are asserted together.
    The readiness report must not call the tax credentials verified, and the system-health screen
    must not call the adapter configured. A green tick on the first screen is what tells a
    pharmacy it may file receipts it cannot file, and the second is the screen support reads.
    """
    settings = get_settings()
    monkeypatch.setattr(settings, "eta_client_id", "client-id")
    monkeypatch.setattr(settings, "compliance_simulator_enabled", False)
    real_get_secret = keystore.get_secret

    def no_eta_secrets(entry: str) -> str | None:
        # The JWT keys live in the same keystore; a blanket None would log the request out
        # instead of describing a device that has not finished its ETA setup.
        if entry in ("ETA_CLIENT_SECRET", "ETA_PRESHARED_KEY"):
            return None
        return real_get_secret(entry)

    monkeypatch.setattr(keystore, "get_secret", no_eta_secrets)

    await _admin_login(client, seeded_user)

    readiness = (await client.get("/api/v1/setup/readiness")).json()["data"]
    tax = _check(readiness, "tax_credentials")
    assert tax["status"] == "warning"
    assert tax["facts"]["eta"] == "unconfigured"
    assert "ETA_CLIENT_SECRET" in tax["facts"]["eta_detail"]

    health = (await client.get("/api/v1/system/operational-health")).json()["data"]
    eta = health["services"]["eta"]
    assert eta["mode"] == "unconfigured"
    assert eta["state"] != "ready"
    assert "ETA_CLIENT_SECRET" in eta["detail"]
