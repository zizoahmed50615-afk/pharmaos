"""Which declared cost surfaces actually hand a cost to a caller without the permission.

This is the probe half of the cost-field guard: the schema walk says which operations DECLARE a
cost-shaped field, and this calls each one as a caller without `financial.*` and reads the body.
The response is the acceptance - a route that delegates its redaction to a service passes, and a
route that redacts and then re-adds the field from somewhere else fails, neither of which a read
of the source can decide.

A route this file cannot reach (no fixture, needs a device, needs a licence) is listed in
UNPROBEABLE with the reason, and the count is printed, so a surface nobody can probe says so
rather than passing quietly.
"""

from __future__ import annotations

import datetime as dt
import uuid

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, Role, User
from pharmaos_api.security.passwords import hash_password

FUTURE = (dt.date.today() + dt.timedelta(days=365)).isoformat()
MONEY = ("price", "cost", "margin", "value")

#: Operations from the schema walk this file does not call, with the reason. Every entry is a
#: cost surface nobody has proved - the point of printing them is that the gap is visible.
UNPROBEABLE = {
    "POST /catalog/workbook-imports/{job_id}/reconciliation": "needs a completed import job",
    "GET /catalog/workbook-imports/{job_id}/reconciliation": "needs a completed import job",
    "POST /inventory/batches/{batch_id}/adjust": "covered by test_financial_cost_gate",
    "POST /inventory/batches/{batch_id}/status": "covered by test_financial_cost_gate",
    "POST /inventory/batches/{batch_id}/release-hold": "covered by test_financial_cost_gate",
    "PATCH /inventory/batches/{batch_id}": "covered by test_financial_cost_gate",
    "POST /inventory/receive": "covered by test_financial_cost_gate",
    "POST /purchases/orders": "covered by test_financial_cost_gate",
    "POST /purchases/orders/{po_id}/submit": "covered by test_financial_cost_gate",
    "POST /purchases/orders/{po_id}/approve": "covered by test_financial_cost_gate",
    "POST /purchases/orders/{po_id}/cancel": "covered by test_financial_cost_gate",
    "POST /purchases/orders/{po_id}/receive": "covered by test_financial_cost_gate",
}


def _money(payload: object, path: str = "") -> list[str]:
    out: list[str] = []
    if isinstance(payload, dict):
        for key, value in payload.items():
            here = f"{path}.{key}" if path else key
            if any(part in key for part in MONEY) and not isinstance(value, (dict, list)):
                if value not in (None, "", 0, "0", "0.00"):
                    out.append(f"{here}={value!r}")
            else:
                out.extend(_money(value, here))
    elif isinstance(payload, list):
        for item in payload:
            out.extend(_money(item, f"{path}[]"))
    return out


async def _login(client: httpx.AsyncClient, db_session: AsyncSession, role_code: str) -> None:
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"{role_code}_{uuid.uuid4().hex[:8]}"
    db_session.add(
        User(
            username=username,
            full_name=f"م {role_code}",
            password_hash=hash_password("T3st@user!"),
            role_id=role.id,
        )
    )
    await db_session.commit()
    r = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert r.status_code == 200, r.text


async def test_which_cost_surfaces_leak_to_a_caller_without_the_permission(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    # Seed as the owner: a branch, a medication with a purchase price, and a batch.
    branch = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(branch)
    await db_session.commit()
    med = Medication(trade_name=f"Probe {uuid.uuid4().hex[:6]}", trade_name_ar="دواء فحص")
    db_session.add(med)
    await db_session.commit()

    # The owner session seeds; the probe logs in as a cashier.
    from tests.test_financial_cost_gate import _login as owner_login, _receive  # noqa: PLC0415

    csrf = await owner_login(client, db_session, "super_admin")
    await _receive(client, csrf, branch_id=str(branch.id), medication_id=str(med.id))

    await _login(client, db_session, "cashier")
    from sqlalchemy import text as _text  # noqa: PLC0415

    # A packaging row is what /catalog/packaging/{id}/prices prices, and receiving does not
    # create one - the catalog does. Built here rather than through the import route so the
    # probe stays about the price surface and not about an import.
    packaging_id = uuid.uuid4()
    unit_id = await db_session.scalar(
        _text(
            "INSERT INTO units (name_ar) VALUES ('شريط') ON CONFLICT (name_ar) DO UPDATE "
            "SET name_ar = EXCLUDED.name_ar RETURNING id"
        )
    )
    await db_session.execute(
        _text(
            "INSERT INTO medication_packaging (id, medication_id, level, unit_id, name_ar, "
            "qty_in_parent, selling_price, is_default_sale) "
            "VALUES (:id, :med, 1, :unit, 'شريط', 10, 12.00, true)"
        ),
        {"id": packaging_id, "med": med.id, "unit": unit_id},
    )
    await db_session.commit()

    probes = [
        (
            "GET /catalog/packaging/{id}/prices",
            f"/api/v1/catalog/packaging/{packaging_id}/prices",
            {},
        ),
        (
            "GET /inventory/price-checks",
            "/api/v1/inventory/price-checks",
            {"branch_id": str(branch.id)},
        ),
        ("GET /inventory/batches", "/api/v1/inventory/batches", {"branch_id": str(branch.id)}),
        (
            "GET /inventory/expiry-alerts",
            "/api/v1/inventory/expiry-alerts",
            {"branch_id": str(branch.id)},
        ),
        (
            "GET /reports/inventory/expiry-waste",
            "/api/v1/reports/inventory/expiry-waste",
            {
                "branch_id": str(branch.id),
                "date_from": dt.date.today().isoformat(),
                "date_to": dt.date.today().isoformat(),
            },
        ),
        (
            "GET /reports/profit-loss",
            "/api/v1/reports/profit-loss",
            {
                "branch_id": str(branch.id),
                "date_from": dt.date.today().isoformat(),
                "date_to": dt.date.today().isoformat(),
            },
        ),
        ("GET /purchases/orders", "/api/v1/purchases/orders", {"branch_id": str(branch.id)}),
    ]

    leaks: list[str] = []
    refused: list[str] = []
    ran = 0
    for name, path, params in probes:
        r = await client.get(path, params=params)
        if r.status_code == 403:
            # A refusal is not a leak: the rule here is "no number on a read that is allowed",
            # not "no access". Named in the output so a route that stopped being readable for
            # a different reason is visible rather than silently absent from the count.
            refused.append(name)
            continue
        assert r.status_code == 200, f"{name}: {r.status_code} {r.text[:200]}"
        ran += 1
        found = _money(r.json().get("data"))
        if found:
            leaks.append(f"{name}: {', '.join(found[:6])}")

    print(f"\nprobed {ran} of {len(probes)} surfaces as a cashier; {len(UNPROBEABLE)} unprobeable")
    for name in refused:
        print(f"  refused (403, not this rule): {name}")
    for name, reason in UNPROBEABLE.items():
        print(f"  unprobeable: {name} - {reason}")
    if leaks:
        print("LEAKS:")
        for line in leaks:
            print(f"  {line}")
    assert ran >= 3, (
        f"the probe reached only {ran} surfaces - a floor that drops means the probe broke, "
        "not that the tree got cleaner"
    )
    assert (
        not leaks
    ), "these surfaces hand a cost to a caller without the financial permission:\n" + "\n".join(
        leaks
    )
