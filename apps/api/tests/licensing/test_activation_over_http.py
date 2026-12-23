"""A signed licence posted to the route activates the device.

THE JOIN THAT WAS UNTESTED. The route-level tests (test_license_gate_m2) post junk bytes and assert the
gate lets the request reach the handler; the fourteen activation tests exercise activate_license in the
service. Nothing posted a REAL signed container to POST /api/v1/license/activate and asserted the device
came back active - which is the only path a new customer takes on a fresh install, because the CLI path
asks for a passphrase on stdin.

The vendor ring is patched because the route resolves keys through vendor_key_ring(), and the baked set
carries the business's vendor key - whose private half is not here and never will be. A test keypair patched
into the ring is what makes the route testable without a vendor signature.
"""

from __future__ import annotations

import httpx
import pytest
from cryptography.hazmat.primitives import serialization

from pharmaos_api.licensing.keyring import LicenseKeyRing
from pharmaos_api.main import create_app
from pharmaos_api.routers import license as license_router
from tests.licensing.helpers import TEST_HWID, TEST_KID, make_license, make_vendor_key

pytestmark = pytest.mark.asyncio


async def test_a_signed_licence_posted_to_the_route_activates_the_device(
    licensing_fresh: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The body is read once, verified against the ring, and the device reports active."""
    vendor = make_vendor_key()
    ring = LicenseKeyRing({TEST_KID: vendor.public_key()})
    monkeypatch.setattr(license_router, "vendor_key_ring", lambda: ring)
    monkeypatch.setattr(license_router, "compute_hwid", lambda: TEST_HWID)

    container = make_license(vendor, license_id="LIC-2026-000123")
    app = create_app(license_scheduler=False)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.post(
            "/api/v1/license/activate",
            content=container,
            headers={"Content-Type": "application/octet-stream"},
        )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "active"
    assert data["hwid"] == TEST_HWID
    assert data["needs_activation"] is False
