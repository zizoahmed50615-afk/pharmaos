"""Setup shared by the five scenario tests added on 22 December 2026.

The inventory of 22 Dec named five scenarios that nothing asserted: a catalogue row
with no Arabic name (T4), a product with no sellable packaging (T5), what the till
does after a failed print (F8), every built-in role against the whole route table
(P6), and two cashiers selling the last unit (C7). Each scenario has its own file,
because a file that fails names the scenario; this module holds only the setup they
would otherwise each write a second time.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationBarcode,
    MedicationBatch,
    MedicationPackaging,
    Role,
    Settings,
    User,
    UserBranch,
)
from pharmaos_api.security.passwords import hash_password

PW = "T3st@user!"


async def new_branch(db_session: AsyncSession) -> Branch:
    branch = Branch(
        name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP"
    )
    db_session.add(branch)
    await db_session.commit()
    return branch


async def user_with_role(
    db_session: AsyncSession, role_code: str, branch_id: uuid.UUID
) -> User:
    """A real user holding one built-in role, a member of exactly one branch."""
    role = (
        await db_session.execute(select(Role).where(Role.code == role_code))
    ).scalar_one()
    user = User(
        username=f"{role_code}_{uuid.uuid4().hex[:8]}",
        full_name="مستخدم اختبار",
        password_hash=hash_password(PW),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.flush()
    # The QA shim's trigger may already have granted every branch (it fires on the user
    # INSERT); under `strict_branches` it has not, so the membership is added here. One
    # row either way, and the sweep's population does not depend on which mode is on.
    member = (
        await db_session.execute(
            select(UserBranch).where(
                UserBranch.user_id == user.id, UserBranch.branch_id == branch_id
            )
        )
    ).scalar_one_or_none()
    if member is None:
        db_session.add(UserBranch(user_id=user.id, branch_id=branch_id))
    await db_session.commit()
    return user


async def login(client: httpx.AsyncClient, username: str) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": PW}
    )
    assert response.status_code == 200, response.text
    return {"X-CSRF-Token": response.json()["data"]["csrf_token"]}


async def make_med(
    db_session: AsyncSession, *, sellable_levels: bool = True
) -> dict[str, str]:
    """A medication with box/strip/tablet levels; strip is the default sale level.

    `sellable_levels=False` builds the product a catalogue import can leave behind:
    packaging rows exist, none of them is marked sellable, so there is nothing to
    price a sale from.
    """
    unit_ids: dict[str, uuid.UUID] = {}
    for name_ar in ("علبة", "شريط", "قرص"):
        unit_ids[name_ar] = (
            await db_session.execute(
                text(
                    "INSERT INTO units (name_ar) VALUES (:n) "
                    "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
                ).bindparams(n=name_ar)
            )
        ).scalar_one()
    await db_session.commit()  # release the upsert locks before cross-session FK checks

    med = Medication(
        trade_name=f"Scen {uuid.uuid4().hex[:6]}", trade_name_ar="دواء سيناريو"
    )
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_ids["علبة"],
        name_ar="علبة",
        qty_in_parent=None,
        selling_price=Decimal("90.00"),
        is_sellable=sellable_levels,
    )
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=unit_ids["شريط"],
        name_ar="شريط",
        qty_in_parent=Decimal(3),
        selling_price=Decimal("30.00"),
        is_default_sale=sellable_levels,
        is_sellable=sellable_levels,
    )
    tablet = MedicationPackaging(
        medication_id=med.id,
        level=3,
        unit_id=unit_ids["قرص"],
        name_ar="قرص",
        qty_in_parent=Decimal(10),
        selling_price=Decimal("3.50"),
        is_sellable=sellable_levels,
    )
    db_session.add_all([box, strip, tablet])
    await db_session.flush()
    barcode = f"622{uuid.uuid4().int % 10**10:010d}"
    db_session.add(
        MedicationBarcode(medication_id=med.id, packaging_id=strip.id, barcode=barcode)
    )
    await db_session.commit()
    return {
        "med_id": str(med.id),
        "box_id": str(box.id),
        "strip_id": str(strip.id),
        "tablet_id": str(tablet.id),
        "barcode": barcode,
    }


async def stock(
    db_session: AsyncSession, branch_id: uuid.UUID, med_id: str, tablets: int
) -> None:
    db_session.add(
        MedicationBatch(
            branch_id=branch_id,
            medication_id=uuid.UUID(med_id),
            batch_number=f"SCN-{uuid.uuid4().hex[:8]}",
            expiry_date=dt.date.today() + dt.timedelta(days=365),
            quantity=Decimal(tablets),
            purchase_price=Decimal("2.00"),
        )
    )
    await db_session.commit()


def thermal_settings(branch_id: uuid.UUID) -> Settings:
    """The branch prints to 80mm paper, which is what makes the thermal path available."""
    return Settings(
        branch_id=branch_id,
        pharmacy_name="صيدلية السيناريو",
        address="١٢ شارع الجمهورية",
        phone="0101111111",
        license_number="LIC-2026-22",
        tax_registration_no="123456789",
        thank_you_message="نتمنى لكم دوام الصحة",
        paper_size="80mm",
        show_qr_code=False,
        show_pharmacist_signature=False,
    )


async def sell(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    branch_id: uuid.UUID,
    lines: list[dict[str, Any]],
    **extra: Any,
) -> httpx.Response:
    body: dict[str, Any] = {"branch_id": str(branch_id), "lines": lines}
    body.update(extra)
    # Every sale carries its own retry key: the route refuses a sale without one, and a
    # test that reused a key would be asking for the first invoice back instead of selling.
    headers = {**headers, "Idempotency-Key": f"scenario-{uuid.uuid4().hex}"}
    return await client.post("/api/v1/pos/sale", headers=headers, json=body)
