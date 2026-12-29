"""Text that reaches a receipt is refused at input when it carries a control byte.

The printer boundary strips those bytes (printing/sanitize.py), so nothing can
become a printer command. This is the other half: the field is refused when it is
stored, with a normal validation error the UI can show, and the stored value is
never edited or blanked behind the owner's back.

Field families covered here: the pharmacy settings block, the branch label, the
product name, and the printed packaging label. Tab and newline are allowed only
where the field legitimately holds several lines (address, thank-you note,
return policy).
"""

import uuid

import httpx
import pytest
from sqlalchemy import text

from pharmaos_api.models import Branch
from tests.test_config import _login, _seed_user  # noqa: F401 - shared helpers

HOSTILE = "صيدلية\x1b@\x1dV"
MULTILINE = "شارع ١٢\nالدور الثاني"


@pytest.fixture
async def admin(client: httpx.AsyncClient, db_session, branch):
    username = await _seed_user(db_session, "super_admin", branch.id)
    csrf = await _login(client, username)
    return client, csrf


@pytest.fixture
async def branch(db_session) -> Branch:
    """The branch the seeded users belong to: a seed cannot create a user without one."""
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def branch_id(db_session) -> str:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return str(b.id)


def _settings_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {"pharmacy_name": "صيدلية الاختبار", "paper_size": "80mm"}
    body.update(overrides)
    return body


# ------------------------------ pharmacy settings ------------------------------


@pytest.mark.parametrize(
    "field",
    ["pharmacy_name", "license_number", "phone", "tax_registration_no"],
)
async def test_a_single_line_printed_setting_refuses_control_bytes(
    admin, branch_id: str, field: str
) -> None:
    client, csrf = admin
    r = await client.put(
        f"/api/v1/branches/{branch_id}/settings",
        headers={"X-CSRF-Token": csrf},
        json=_settings_body(**{field: HOSTILE}),
    )
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "E-VAL-002"
    assert r.json()["error"]["details"][0]["loc"][-1] == field


@pytest.mark.parametrize("field", ["address", "thank_you_message", "return_policy"])
async def test_a_multiline_printed_setting_allows_newlines_but_not_control_bytes(
    admin, branch_id: str, field: str
) -> None:
    client, csrf = admin
    ok = await client.put(
        f"/api/v1/branches/{branch_id}/settings",
        headers={"X-CSRF-Token": csrf},
        json=_settings_body(**{field: MULTILINE}),
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"][field] == MULTILINE

    bad = await client.put(
        f"/api/v1/branches/{branch_id}/settings",
        headers={"X-CSRF-Token": csrf},
        json=_settings_body(**{field: MULTILINE + "\x1b@"}),
    )
    assert bad.status_code == 422, bad.text
    assert bad.json()["error"]["code"] == "E-VAL-002"


async def test_a_refused_setting_leaves_the_stored_value_alone(admin, branch_id: str) -> None:
    """A refusal must not blank or edit the field it refused."""
    client, csrf = admin
    good = await client.put(
        f"/api/v1/branches/{branch_id}/settings",
        headers={"X-CSRF-Token": csrf},
        json=_settings_body(pharmacy_name="صيدلية النور"),
    )
    assert good.status_code == 200, good.text

    bad = await client.put(
        f"/api/v1/branches/{branch_id}/settings",
        headers={"X-CSRF-Token": csrf},
        json=_settings_body(pharmacy_name=HOSTILE),
    )
    assert bad.status_code == 422

    stored = await client.get(f"/api/v1/branches/{branch_id}/settings")
    assert stored.json()["data"]["pharmacy_name"] == "صيدلية النور"


async def test_a_plain_text_setting_still_saves(admin, branch_id: str) -> None:
    """Arabic, digits and punctuation are not touched by the rule."""
    client, csrf = admin
    name = "صيدلية الشفاء — ٥٠٠ ج.م (فرع ٢)"
    r = await client.put(
        f"/api/v1/branches/{branch_id}/settings",
        headers={"X-CSRF-Token": csrf},
        json=_settings_body(pharmacy_name=name),
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["pharmacy_name"] == name


# ------------------------------ branch label ------------------------------


async def test_a_branch_label_refuses_control_bytes(admin) -> None:
    client, csrf = admin
    created = await client.post(
        "/api/v1/branches",
        headers={"X-CSRF-Token": csrf},
        json={"name": HOSTILE, "country_code": "EG", "currency_code": "EGP"},
    )
    assert created.status_code == 422, created.text
    assert created.json()["error"]["code"] == "E-VAL-002"

    ok = await client.post(
        "/api/v1/branches",
        headers={"X-CSRF-Token": csrf},
        json={"name": "فرع المعادي", "country_code": "EG", "currency_code": "EGP"},
    )
    assert ok.status_code == 200, ok.text
    bid = ok.json()["data"]["id"]

    patched = await client.patch(
        f"/api/v1/branches/{bid}",
        headers={"X-CSRF-Token": csrf},
        json={"name": HOSTILE},
    )
    assert patched.status_code == 422, patched.text
    assert patched.json()["error"]["code"] == "E-VAL-002"


# ------------------------------ product and pack names ------------------------------


async def test_a_product_name_refuses_control_bytes(admin, db_session) -> None:
    client, csrf = admin
    r = await client.post(
        "/api/v1/medications",
        headers={"X-CSRF-Token": csrf},
        json={"trade_name": HOSTILE, "is_medicine": False},
    )
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "E-VAL-002"

    ok = await client.post(
        "/api/v1/medications",
        headers={"X-CSRF-Token": csrf},
        json={"trade_name": f"صنف {uuid.uuid4().hex[:6]}", "is_medicine": False},
    )
    assert ok.status_code == 200, ok.text
    med_id = ok.json()["data"]["id"]

    patched = await client.patch(
        f"/api/v1/medications/{med_id}",
        headers={"X-CSRF-Token": csrf},
        json={"trade_name_ar": HOSTILE},
    )
    assert patched.status_code == 422, patched.text
    assert patched.json()["error"]["code"] == "E-VAL-002"


async def test_the_printed_pack_label_refuses_control_bytes(admin, db_session) -> None:
    """The unit label prints beside the quantity ("2 × علبة")."""
    client, csrf = admin
    med = await client.post(
        "/api/v1/medications",
        headers={"X-CSRF-Token": csrf},
        json={"trade_name": f"صنف {uuid.uuid4().hex[:6]}", "is_medicine": False},
    )
    assert med.status_code == 200, med.text
    med_id = med.json()["data"]["id"]
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES (:n) "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar = EXCLUDED.name_ar RETURNING id"
            ).bindparams(n=f"وحدة {uuid.uuid4().hex[:6]}")
        )
    ).scalar_one()
    await db_session.commit()

    body = {
        "levels": [
            {
                "level": 1,
                "unit_id": str(unit_id),
                "name_ar": "علبة\x1b@",
                "selling_price": "10.00",
            }
        ]
    }
    r = await client.put(
        f"/api/v1/medications/{med_id}/packaging", headers={"X-CSRF-Token": csrf}, json=body
    )
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "E-VAL-002"

    body["levels"][0]["name_ar"] = "علبة"
    ok = await client.put(
        f"/api/v1/medications/{med_id}/packaging", headers={"X-CSRF-Token": csrf}, json=body
    )
    assert ok.status_code == 200, ok.text
