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
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, Role, User
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.timeutil import pharmacy_today

FUTURE = (pharmacy_today() + dt.timedelta(days=365)).isoformat()
MONEY = ("price", "cost", "margin", "value")

#: Operations from the schema walk this file does not call, with the reason. Every entry is a
#: cost surface nobody has proved - the point of printing them is that the gap is visible.
UNPROBEABLE = {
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


#: Routes this probe cannot reach AS A CASHIER, with the reason. A 403 here must be the PERMISSION
#: layer (E-AUTH-002) and it must be named in this map; a refusal that is not in the map fails the
#: test, so a route that quietly stops being reachable cannot be read as "no leak".
EXPECTED_REFUSED = {
    "GET /reports/inventory/expiry-waste": "cashier lacks reports.inventory",
    "GET /reports/profit-loss": "cashier lacks reports.profit",
    "GET /purchases/orders": "cashier lacks purchases.view",
    "GET /catalog/price-below-cost": "cashier lacks reports.financial: what a price cost is margin",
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


async def _login(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    role_code: str,
    branch_id: uuid.UUID | None = None,
) -> None:
    """Log in as `role_code`, a REAL member of `branch_id` when one is given.

    The membership is what makes this a probe of REDACTION rather than of refusal. A cashier with
    no branch is refused by the branch guard on every branch-scoped route, and a refusal tells the
    probe nothing about whether the route would have handed over a cost - which is exactly how this
    file used to be green while reaching nothing.
    """
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"{role_code}_{uuid.uuid4().hex[:8]}"
    user = User(
        username=username,
        full_name=f"م {role_code}",
        password_hash=hash_password("T3st@user!"),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.flush()
    if branch_id is not None:
        # ON CONFLICT, because under the compatibility shim a trigger has already granted this
        # membership and an ORM insert would collide with it. The membership is the same either way.
        from sqlalchemy import text as _text  # noqa: PLC0415

        await db_session.execute(
            _text(
                "INSERT INTO user_branches (user_id, branch_id) "
                "SELECT id, :b FROM users WHERE username = :u "
                "ON CONFLICT (user_id, branch_id) DO NOTHING"
            ),
            {"b": branch_id, "u": username},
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
    from tests.test_financial_cost_gate import _login as owner_login  # noqa: PLC0415
    from tests.test_financial_cost_gate import _receive

    # the imported helper requires the branch: a seed without one measures E-AUTH-006, not redaction
    csrf = await owner_login(client, db_session, "super_admin", branch.id)
    await _receive(client, csrf, branch_id=str(branch.id), medication_id=str(med.id))

    await _login(client, db_session, "cashier", branch.id)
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

    # A price SET below cost, so the listing below answers a row rather than an empty page: a probe
    # of an empty list proves nothing about redaction, and the route had no test at all until the
    # gate named it (chunk 54, run 52005196949).
    await db_session.execute(
        _text(
            "INSERT INTO price_below_cost_acknowledgements "
            "(branch_id, packaging_id, medication_id, selling_price, cost, difference, "
            " price_source, approved_kind) "
            "VALUES (:b, :p, :m, 12.00, 15.00, -3.00, 'manual', 'user')"
        ),
        {"b": branch.id, "p": packaging_id, "m": med.id},
    )
    await db_session.commit()

    probes = [
        (
            "GET /catalog/price-below-cost",
            "/api/v1/catalog/price-below-cost",
            {},
        ),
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
                "date_from": pharmacy_today().isoformat(),
                "date_to": pharmacy_today().isoformat(),
            },
        ),
        (
            "GET /reports/profit-loss",
            "/api/v1/reports/profit-loss",
            {
                "branch_id": str(branch.id),
                "date_from": pharmacy_today().isoformat(),
                "date_to": pharmacy_today().isoformat(),
            },
        ),
        ("GET /purchases/orders", "/api/v1/purchases/orders", {"branch_id": str(branch.id)}),
    ]

    leaks: list[str] = []
    refused: list[str] = []
    wrong_reason: list[str] = []
    ran = 0
    for name, path, params in probes:
        r = await client.get(path, params=params)
        if r.status_code == 403:
            # A refusal is not a leak, but it is only informative when it is the PERMISSION layer
            # answering. A branch-guard refusal (E-AUTH-006) or a CSRF refusal means this probe
            # never asked the question it thinks it asked, so it is a broken probe, not a clean
            # route - that is the distinction the old floor-of-three could not make.
            code = (r.json().get("error") or {}).get("code")
            refused.append(f"{name} [{code}]")
            if code != "E-AUTH-002":
                wrong_reason.append(f"{name} refused with {code}")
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
    # REACHABILITY IS ASSERTED, NOT COUNTED. A floor of three let this file stay green while half
    # its routes answered 403: a refusal is not evidence that a route redacts, and a probe that
    # reports "no cost keys leaked" when it reached nothing cannot tell a clean API from a closed
    # door. Every surface listed above must answer 200 for a caller who is a member of the branch,
    # and one that does not is a broken probe, not a clean tree.
    assert not wrong_reason, (
        "these surfaces refused the probe for a reason that is NOT the permission layer, so the "
        "probe never asked its question: " + "; ".join(wrong_reason)
    )
    assert set(EXPECTED_REFUSED) == {r.split(" [")[0] for r in refused}, (
        "the set of routes refused for permission reasons changed. Refused: "
        f"{sorted(r.split(' [')[0] for r in refused)}; expected: {sorted(EXPECTED_REFUSED)}. "
        "A route that newly refuses is a probe gap to state, and one that newly answers is a "
        "surface that was never probed before."
    )
    assert ran == len(probes) - len(EXPECTED_REFUSED), (
        f"the probe reached {ran} of {len(probes) - len(EXPECTED_REFUSED)} surfaces it should "
        "reach. Fewer means it is measuring refusal instead of redaction."
    )
    # THE SEEDED ROW LEAVES WITH THE TEST. This probe commits so the API can see the row, and a
    # committed row outlives the test: the price-below-cost suite counted two rows where it had
    # made one (test_price_below_cost_price_end.py:263, chunk 137 of run 52021846182) because
    # this probe's row was still there.
    await db_session.execute(
        _text("DELETE FROM price_below_cost_acknowledgements WHERE branch_id = :b"),
        {"b": branch.id},
    )
    await db_session.commit()

    assert (
        not leaks
    ), "these surfaces hand a cost to a caller without the financial permission:\n" + "\n".join(
        leaks
    )
