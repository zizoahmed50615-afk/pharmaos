"""A settings field can be cleared, and a key the request never carried is not a clear.

Two different requests, two different answers, and only both together pin the semantics: a PUT with an
explicit null clears the field, and a PUT that omits the key leaves it alone. If the first breaks, a
manager cannot clear a field; if the second breaks, a partial save wipes every field the form did not
send, which is the worse of the two.
"""

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch, Settings
from pharmaos_api.services import config_service


async def _branch(db_session) -> Branch:
    branch = Branch(name="صيدلية النور", country_code="EG", currency_code="EGP", is_active=True)
    db_session.add(branch)
    await db_session.flush()
    return branch


async def _row(db_session, branch_id) -> Settings:
    return (
        (await db_session.execute(select(Settings).where(Settings.branch_id == branch_id)))
        .scalars()
        .one()
    )


# created_by is a foreign key to users, so the actor has to be a real row: the seeded_user fixture is
# the cheapest honest one, and it keeps the test from inventing a user id the database will refuse.


async def test_an_explicit_null_clears_the_field(db_session, seeded_user) -> None:  # type: ignore[no-untyped-def]
    branch = await _branch(db_session)
    await config_service.upsert_settings(
        db_session,
        actor=SimpleNamespace(id=seeded_user["id"], username=seeded_user.get("username", "admin")),
        branch_id=branch.id,
        values={"pharmacy_name": "نور", "return_policy": "المرتجع خلال 14 يومًا"},
    )
    await config_service.upsert_settings(
        db_session,
        actor=SimpleNamespace(id=seeded_user["id"], username=seeded_user.get("username", "admin")),
        branch_id=branch.id,
        values={"return_policy": None},
    )
    assert (await _row(db_session, branch.id)).return_policy is None


async def test_an_absent_key_leaves_the_field_alone(db_session, seeded_user) -> None:  # type: ignore[no-untyped-def]
    branch = await _branch(db_session)
    await config_service.upsert_settings(
        db_session,
        actor=SimpleNamespace(id=seeded_user["id"], username=seeded_user.get("username", "admin")),
        branch_id=branch.id,
        values={"pharmacy_name": "نور", "return_policy": "المرتجع خلال 14 يومًا"},
    )
    await config_service.upsert_settings(
        db_session,
        actor=SimpleNamespace(id=seeded_user["id"], username=seeded_user.get("username", "admin")),
        branch_id=branch.id,
        values={"thank_you_message": "شكرًا"},
    )
    row = await _row(db_session, branch.id)
    assert row.return_policy == "المرتجع خلال 14 يومًا"
    assert row.thank_you_message == "شكرًا"


async def test_null_on_a_column_that_cannot_hold_one_is_refused_by_name(db_session, seeded_user) -> None:  # type: ignore[no-untyped-def]
    branch = await _branch(db_session)
    await config_service.upsert_settings(
        db_session,
        actor=SimpleNamespace(id=seeded_user["id"], username=seeded_user.get("username", "admin")),
        branch_id=branch.id,
        values={"pharmacy_name": "نور"},
    )
    with pytest.raises(ApiError) as raised:
        await config_service.upsert_settings(
            db_session,
            actor=SimpleNamespace(
                id=seeded_user["id"], username=seeded_user.get("username", "admin")
            ),
            branch_id=branch.id,
            values={"pharmacy_name": None},
        )
    assert "pharmacy_name" in str(raised.value)
