"""Every route is either gated or named as an exemption, and the count adds up.

The gate refuses every route while the device is unlicensed, so the routes that still
answer are a decision - and a decision written as an `or` chain inside the middleware is
one nobody can check. This test reads the real app, drives every route once with an
unlicensed runtime, and holds the two lists to each other:

  * a route that answers without a licence must be in LICENCE_GATE_EXEMPTIONS,
  * an exemption must name a route that exists (a stale one is a licence nobody checks),
  * gated + exempt must equal the routes that were driven, so a third route cannot
    quietly join the first group.

It is the licence gate's version of the allowlist test: the population is the app's own
route table, not a list this file keeps.
"""

from __future__ import annotations

import re
import uuid

import httpx
import pytest

from pharmaos_api.licensing import runtime
from pharmaos_api.main import create_app
from pharmaos_api.middleware import LICENCE_GATE_EXEMPTIONS

pytestmark = pytest.mark.asyncio

_ALWAYS_ALLOWED_METHODS = frozenset({"HEAD", "OPTIONS"})


def _routes() -> list[tuple[str, str]]:
    """Every (method, path) the app serves, flattened through the included routers."""
    app = create_app(license_scheduler=False)
    flat: list[object] = []

    def walk(routes: object) -> None:
        for route in routes:  # type: ignore[union-attr]
            if type(route).__name__ == "_IncludedRouter":
                walk(route.original_router.routes)  # type: ignore[attr-defined]
            else:
                flat.append(route)

    walk(app.routes)
    out: list[tuple[str, str]] = []
    for route in flat:
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None) or []
        if not path:
            continue
        for method in sorted(methods):
            if method in _ALWAYS_ALLOWED_METHODS:
                continue
            out.append((method, path))
    return sorted(set(out))


async def test_every_route_is_gated_or_named_and_the_count_adds_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        runtime,
        "get_state",
        lambda: runtime.LicenseRuntimeState(
            status=runtime.STATUS_UNLICENSED, hwid="PHAR-TEST-0000-0000-0000"
        ),
    )
    routes = _routes()
    assert routes, "the route table came back empty - this test would pass on nothing"

    # An exemption that names no route is a decision about nothing.
    real = set(routes)
    stale = sorted(set(LICENCE_GATE_EXEMPTIONS) - real)
    assert stale == [], f"exemptions naming routes that do not exist: {stale}"

    app = create_app(license_scheduler=False)
    gated: list[tuple[str, str]] = []
    exempt: list[tuple[str, str]] = []
    wrong: list[str] = []

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t"
    ) as client:
        for method, path in routes:
            url = re.sub(r"\{\w+\}", str(uuid.uuid4()), path)
            body = {} if method in ("POST", "PUT", "PATCH") else None
            response = await client.request(method, url, json=body)
            refused_by_the_gate = response.status_code == 403 and "E-LIC" in response.text
            if (method, path) in LICENCE_GATE_EXEMPTIONS:
                exempt.append((method, path))
                if refused_by_the_gate:
                    wrong.append(f"{method} {path} is exempt but the gate refused it")
            elif refused_by_the_gate:
                gated.append((method, path))
            else:
                wrong.append(
                    f"{method} {path} answered {response.status_code} without a licence "
                    "and is not in LICENCE_GATE_EXEMPTIONS"
                )

    assert wrong == [], "routes outside the licence gate that nobody named:\n" + "\n".join(wrong)
    assert len(gated) + len(exempt) == len(routes), (
        f"{len(routes)} routes driven, {len(gated)} gated + {len(exempt)} exempt "
        f"= {len(gated) + len(exempt)}"
    )
    assert len(exempt) == len(LICENCE_GATE_EXEMPTIONS), (
        "every exemption must be a route this test drove: "
        f"{len(LICENCE_GATE_EXEMPTIONS)} declared, {len(exempt)} driven"
    )
